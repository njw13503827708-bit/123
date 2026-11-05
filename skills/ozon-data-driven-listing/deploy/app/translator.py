"""中 -> 俄 翻译模块（纯标准库，零付费密钥）。

使用 MyMemory 免费翻译接口（https://mymemory.translated.net），无需任何
API 密钥即可匿名调用，因此 :func:`is_configured` 恒为 ``True``。本模块不依赖
``requests``、``openai`` 等第三方库，仅使用 ``json`` / ``urllib`` / ``re`` /
``functools`` 等标准库，可在离线安装环境中直接 import。

设计要点：
- 空文本、纯空白、已是俄语/拉丁文本时直接原样返回，不发任何请求（省额度）。
- 任何失败（超时、HTTP 错误、JSON 异常、接口返回占位/失败文本）都返回原文，
  绝不抛出异常，保证调用方上架链路不被打断。
- 单次请求建议不超过约 500 字符；超长文本按标点/空格切到每块 <= 450 字符，
  逐块翻译后按原顺序拼接。
- ``transport`` 参数用于测试注入，签名 ``transport(request, timeout)``，返回
  具备 ``.read()`` 的响应对象；为 ``None`` 时使用 ``urllib.request.urlopen``。
"""

from __future__ import annotations

import functools
import json
import re
import urllib.parse
import urllib.request

# MyMemory 免费接口地址（GET，无需密钥）。
API_URL = "https://api.mymemory.translated.net/get"
# 语言对：简体中文 -> 俄语。
LANG_PAIR = "zh-CN|ru"
# 单块翻译的最大字符数（MyMemory 建议单次 <= ~500）。
CHUNK_LIMIT = 450

# 命中缓存 / 失败回退时，结果里仍可能出现与原文相同的内容，此时需判断原文是否含中文。
_CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
_CYRILLIC = re.compile(r"[Ѐ-ӿ]")

# 按空白或常见标点切分，保留分隔符以便无损还原语序。
_SPLIT = re.compile(
    r"(\s+|[，,。.、；;：!?…—\-|｜()（）\[\]【】\"\"'''/\\])"
)


def detect_language(text: str) -> str:
    """粗略判断文本语言。

    返回 ``"zh"``（含中日韩汉字）/ ``"ru"``（含西里尔字母）/ ``"latin"``（其他）。
    """
    if not text or not text.strip():
        return "latin"
    if _CJK.search(text):
        return "zh"
    if _CYRILLIC.search(text):
        return "ru"
    return "latin"


def is_configured() -> bool:
    """该接口无需密钥，恒为 True。

    MyMemory 的公开翻译端点允许匿名调用，不存在 ``OPENAI_API_KEY`` 这类密钥
    依赖，因此只要本机能访问外网即可使用，无需任何配置。
    """
    return True


def _contains_cjk(text: str) -> bool:
    return bool(_CJK.search(text))


def _is_placeholder(translated: str, original: str) -> bool:
    """判断接口返回是否应被视为「失败占位文本」。"""
    if not translated:
        return True
    # MyMemory 在超过免费额度时会返回 MYMEMORY WARNING 之类的提示文本。
    if translated.strip().upper().startswith("MYMEMORY"):
        return True
    # 翻译结果与原文完全相同，且原文含中文 -> 视为未真正翻译。
    if translated == original and _contains_cjk(original):
        return True
    return False


def _split_chunks(text: str, limit: int = CHUNK_LIMIT) -> list[str]:
    """把文本切成若干 <= limit 的块，优先在标点/空格处断开，保留原顺序。"""
    if not text:
        return []
    chunks: list[str] = []
    current = ""
    for tok in re.split(_SPLIT, text):
        if not tok:
            continue
        # 单个 token 超过上限时，先硬切它，再继续组装。
        while len(tok) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(tok[:limit])
            tok = tok[limit:]
        if not current:
            current = tok
        elif len(current) + len(tok) <= limit:
            current += tok
        else:
            chunks.append(current)
            current = tok
    if current:
        chunks.append(current)
    return chunks


def _default_send(request, timeout):
    # 注意：urllib.request.urlopen 的签名是 (url, data, timeout)，timeout 必须
    # 以关键字传入，否则会被当作 data 参数。transport 契约是 (request, timeout)。
    return urllib.request.urlopen(request, timeout=timeout)


def _translate_one(chunk: str, timeout: int, transport) -> str:
    """翻译单个块；任何失败都返回原文（chunk 本身）。"""
    url = f"{API_URL}?q={urllib.parse.quote(chunk, safe='')}&langpair={LANG_PAIR}"
    request = urllib.request.Request(
        url, headers={"User-Agent": "ozon-data-driven-listing/1.0"}
    )
    send = transport if transport is not None else _default_send
    resp = None
    try:
        resp = send(request, timeout)
        raw = resp.read()
    except Exception:
        # 超时 / HTTP 错误 / URL 错误 / 读取异常 -> 返回原文。
        return chunk
    finally:
        if resp is not None:
            try:
                resp.close()
            except Exception:
                pass

    try:
        payload = json.loads(raw)
    except Exception:
        return chunk

    status = payload.get("responseStatus")
    translated = (payload.get("responseData") or {}).get("translatedText")
    translated = translated if isinstance(translated, str) else ""
    translated = translated.strip()

    if status is None or str(status) != "200":
        return chunk
    if _is_placeholder(translated, chunk):
        return chunk
    return translated


@functools.lru_cache(maxsize=2048)
def _cached_translate(text: str, timeout: int, transport) -> str:
    """带缓存的真实翻译（按 text/timeout/transport 命中，避免同一标题重复请求）。"""
    chunks = _split_chunks(text, CHUNK_LIMIT)
    if not chunks:
        return text
    parts = [_translate_one(chunk, timeout, transport) for chunk in chunks]
    return "".join(parts)


def translate_zh_to_ru(text: str, *, timeout: int = 20, transport=None) -> str:
    """把中文商品标题翻译成俄文。

    - 空 / 纯空白：原样返回，不发请求。
    - 已是俄语 / 拉丁文本（detect_language 返回 ru/latin）：原样返回，不翻译。
    - 中文：调用 MyMemory 翻译；失败（超时、HTTP 错误、JSON 异常、占位文本）
      一律返回原文，绝不抛异常。
    - 超长文本自动分块翻译后拼接。
    """
    if text is None:
        return ""
    if not text.strip():
        return text
    if detect_language(text) in ("ru", "latin"):
        # 已是目标语言或拉丁文本，直接复用，省额度。
        return text
    return _cached_translate(text, timeout, transport)


def translate_many(texts: list[str], *, timeout: int = 20, transport=None) -> list[str]:
    """批量翻译，保持输入顺序与长度一致。"""
    return [translate_zh_to_ru(t, timeout=timeout, transport=transport) for t in texts]
