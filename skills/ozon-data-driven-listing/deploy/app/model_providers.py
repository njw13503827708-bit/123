"""Provider registry and task routing for text and image generation.

Every provider speaks an OpenAI-compatible HTTP contract, but two request
styles exist: the newer ``responses`` API and the widely supported
``chat/completions`` API. Credentials are read from the environment only and
are never logged, returned, or written to disk.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener


class ConfigurationError(RuntimeError):
    pass


@dataclass(frozen=True)
class Provider:
    key: str
    label: str
    default_base_url: str
    style: str
    text_model: str
    key_env: str = ""
    base_url_env: str = ""
    model_env: str = ""
    supports_image: bool = False
    image_model: str = ""
    image_model_env: str = ""
    tier: str = "free"
    notes: str = ""
    extra_headers: tuple[tuple[str, str], ...] = field(default=())

    def base_url(self) -> str:
        override = os.getenv(self.base_url_env, "").strip() if self.base_url_env else ""
        return (override or self.default_base_url).rstrip("/")

    def api_key(self) -> str:
        if not self.key_env:
            return ""
        return os.getenv(self.key_env, "").strip()

    def model(self) -> str:
        override = os.getenv(self.model_env, "").strip() if self.model_env else ""
        return override or self.text_model

    def image_model_name(self) -> str:
        override = os.getenv(self.image_model_env, "").strip() if self.image_model_env else ""
        return override or self.image_model or self.model()

    def is_configured(self) -> bool:
        if not self.key_env:
            return True
        return bool(self.api_key())

    def host(self) -> str:
        return self.base_url().split("//", 1)[-1].split("/", 1)[0]


PROVIDERS: dict[str, Provider] = {
    "openai": Provider(
        key="openai",
        label="OpenAI",
        default_base_url="https://api.openai.com/v1",
        style="responses",
        text_model="gpt-5",
        key_env="OPENAI_API_KEY",
        base_url_env="OPENAI_BASE_URL",
        model_env="OPENAI_TEXT_MODEL",
        supports_image=True,
        image_model="gpt-5",
        image_model_env="OPENAI_IMAGE_HOST_MODEL",
        tier="paid",
        notes="文案与图片生成能力最完整；本机直连可能不通",
    ),
    "siliconflow": Provider(
        key="siliconflow",
        label="硅基流动 SiliconFlow",
        default_base_url="https://api.siliconflow.cn/v1",
        style="chat",
        text_model="Qwen/Qwen2.5-7B-Instruct",
        key_env="SILICONFLOW_API_KEY",
        base_url_env="SILICONFLOW_BASE_URL",
        model_env="SILICONFLOW_MODEL",
        tier="free",
        notes="有免费额度，适合关键词提取、分类、格式规整等简单任务",
    ),
    "zhipu": Provider(
        key="zhipu",
        label="智谱 GLM",
        default_base_url="https://open.bigmodel.cn/api/paas/v4",
        style="chat",
        text_model="glm-4-flash",
        key_env="ZHIPU_API_KEY",
        base_url_env="ZHIPU_BASE_URL",
        model_env="ZHIPU_MODEL",
        tier="free",
        notes="glm-4-flash 免费，中文处理较好",
    ),
    "dashscope": Provider(
        key="dashscope",
        label="阿里云百炼 DashScope",
        default_base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
        style="chat",
        text_model="qwen-plus",
        key_env="DASHSCOPE_API_KEY",
        base_url_env="DASHSCOPE_BASE_URL",
        model_env="DASHSCOPE_MODEL",
        tier="paid",
        notes="通义千问系列，国内可达性好",
    ),
    "groq": Provider(
        key="groq",
        label="Groq",
        default_base_url="https://api.groq.com/openai/v1",
        style="chat",
        text_model="llama-3.3-70b-versatile",
        key_env="GROQ_API_KEY",
        base_url_env="GROQ_BASE_URL",
        model_env="GROQ_MODEL",
        tier="free",
        notes="免费额度，响应快，适合批量简单任务",
    ),
    "ollama": Provider(
        key="ollama",
        label="本地 Ollama",
        default_base_url="http://127.0.0.1:11434/v1",
        style="chat",
        text_model="qwen2.5:7b",
        base_url_env="OLLAMA_BASE_URL",
        model_env="OLLAMA_MODEL",
        tier="local",
        notes="完全本地、零成本、无数据外传；需先安装并拉取模型",
    ),
}

# Simple, high-volume, low-risk work should default to a free provider.
SIMPLE_TASK_PREFERENCE = ("siliconflow", "zhipu", "groq", "dashscope", "ollama", "openai")

TASK_DEFAULTS = {
    "simple": "auto",
    "copywriting": "openai",
    "image": "openai",
}

TASK_ENV = {
    "simple": "PROVIDER_SIMPLE",
    "copywriting": "PROVIDER_COPYWRITING",
    "image": "PROVIDER_IMAGE",
}

SIMPLE_TASKS = (
    "keyword-extraction",
    "category-suggestion",
    "attribute-normalization",
    "translation-qa",
    "compliance-precheck",
)


def resolve_provider(task: str) -> Provider:
    """Pick the provider for a task: explicit override first, then free-first auto."""
    if task not in TASK_DEFAULTS:
        raise ConfigurationError(f"unknown task: {task}")

    override = os.getenv(TASK_ENV[task], "").strip()
    if override:
        provider = PROVIDERS.get(override)
        if provider is None:
            raise ConfigurationError(f"unknown provider: {override}")
        return provider

    preference = SIMPLE_TASK_PREFERENCE if task == "simple" else ("openai",)
    if task == "copywriting":
        preference = ("openai", "dashscope", "zhipu", "siliconflow", "groq", "ollama")
    for name in preference:
        provider = PROVIDERS[name]
        if not provider.key_env:
            # Keyless local runtimes must be chosen explicitly, never auto-selected.
            continue
        if provider.is_configured():
            return provider
    fallback = PROVIDERS[preference[0]]
    hint = fallback.key_env or fallback.label
    raise ConfigurationError(f"没有已配置的模型提供方，请先设置 {hint}（{fallback.label}）")


def provider_status() -> list[dict[str, Any]]:
    rows = []
    for provider in PROVIDERS.values():
        rows.append({
            "key": provider.key,
            "label": provider.label,
            "configured": provider.is_configured(),
            "host": provider.host(),
            "model": provider.model(),
            "tier": provider.tier,
            "supports_image": provider.supports_image,
            "style": provider.style,
            "notes": provider.notes,
        })
    return rows


def task_routing() -> dict[str, Any]:
    routing = {}
    for task in TASK_DEFAULTS:
        try:
            provider = resolve_provider(task)
            routing[task] = {"provider": provider.key, "model": provider.model(), "host": provider.host()}
        except ConfigurationError as exc:
            routing[task] = {"provider": None, "error": str(exc)}
    return routing


def _proxy_opener():
    proxy = os.getenv("OPENAI_PROXY", "").strip() or os.getenv("HTTPS_PROXY", "").strip()
    if proxy:
        return build_opener(ProxyHandler({"http": proxy, "https": proxy}))
    return build_opener()


def build_text_request(
    provider: Provider,
    prompt: str,
    *,
    images: list[str] | None = None,
    json_mode: bool = True,
) -> tuple[str, dict[str, Any]]:
    """Build the endpoint and body for a text call. Visions inputs become content parts."""
    if provider.style == "responses":
        url = provider.base_url() + "/responses"
        if images:
            content: list[dict[str, Any]] = [{"type": "input_text", "text": prompt}]
            content.extend({"type": "input_image", "image_url": image, "detail": "high"} for image in images)
            body = {"model": provider.model(), "input": [{"role": "user", "content": content}]}
        else:
            body = {"model": provider.model(), "input": prompt}
        return url, body

    url = provider.base_url() + "/chat/completions"
    if images:
        content = [{"type": "text", "text": prompt}]
        content.extend({"type": "image_url", "image_url": {"url": image}} for image in images)
    else:
        content = prompt
    body: dict[str, Any] = {
        "model": provider.model(),
        "messages": [{"role": "user", "content": content}],
        "temperature": 0.2,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    return url, body


def build_image_request(provider: Provider, prompt: str, images: list[str]) -> tuple[str, dict[str, Any]]:
    if not provider.supports_image:
        raise ConfigurationError(f"{provider.label} 不支持图片生成，请把 PROVIDER_IMAGE 指向 OpenAI")
    if provider.style == "responses":
        content: list[dict[str, Any]] = [{"type": "input_text", "text": prompt}]
        content.extend({"type": "input_image", "image_url": image, "detail": "high"} for image in images)
        body = {
            "model": provider.image_model_name(),
            "input": [{"role": "user", "content": content}],
            "tools": [{"type": "image_generation", "quality": "high", "size": "1024x1024"}],
        }
        return provider.base_url() + "/responses", body
    raise ConfigurationError(f"{provider.label} 使用 chat 协议，不支持图片生成")


def _headers(provider: Provider) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    if provider.api_key():
        headers["Authorization"] = f"Bearer {provider.api_key()}"
    for name, value in provider.extra_headers:
        headers[name] = value
    return headers


def post_json(url: str, body: dict[str, Any], provider: Provider, transport=None) -> dict[str, Any]:
    request = Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers=_headers(provider),
        method="POST",
    )
    send = transport if transport is not None else _proxy_opener().open
    try:
        with send(request, timeout=180) as response:
            return json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f"{provider.label} 请求失败（HTTP {exc.code}）") from None
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"{provider.label} 请求失败：{type(exc).__name__}") from None


def extract_text(provider: Provider, response: dict[str, Any]) -> str:
    if provider.style == "responses":
        for item in response.get("output", []):
            if item.get("type") == "message":
                for content in item.get("content", []):
                    if content.get("type") == "output_text" and content.get("text"):
                        return content["text"]
    choices = response.get("choices") or []
    if choices:
        message = choices[0].get("message") or {}
        if message.get("content"):
            return message["content"]
    raise RuntimeError(f"{provider.label} 未返回文案")


def extract_image(response: dict[str, Any]) -> str:
    for item in response.get("output", []):
        if item.get("type") == "image_generation_call" and item.get("result"):
            return "data:image/png;base64," + item["result"]
    raise RuntimeError("未返回图片")


def generate_text(
    task: str,
    prompt: str,
    *,
    images: list[str] | None = None,
    json_mode: bool = True,
    transport=None,
) -> dict[str, Any]:
    """Run a text generation call and report which provider answered."""
    provider = resolve_provider(task)
    if not provider.is_configured():
        raise ConfigurationError(f"{provider.label} 尚未配置密钥（{provider.key_env}）")
    url, body = build_text_request(provider, prompt, images=images, json_mode=json_mode)
    response = post_json(url, body, provider, transport)
    return {"text": extract_text(provider, response), "provider": provider.key, "model": provider.model()}
