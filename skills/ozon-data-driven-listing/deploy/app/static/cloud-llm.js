/* Ozon 精铺工作台 —— 云服务免密钥 LLM 客户端（浏览器端）
 *
 * 为什么 LLM 调用放在浏览器而不是 Python 服务端：
 * 云服务的模型通道是按「应用 + Origin」授权的，服务端代发属于官方明令禁止的
 * 代理模式（会把免密钥通道变成任人可用的公共代理）。所以：
 *   - Python 服务端只产出提示词（/api/copy-prompt）并组装上架数据；
 *   - 真正的模型调用在浏览器里用官方 SDK 发起。
 *
 * endpoint / publishableKey 来自云服务开通时返回的 publicConfig，由 index.html
 * 注入到 window.__CLOUD_PUBLIC_CONFIG__。两个值都是公开值（不含权限），
 * 真正的环境 id 与厂商密钥始终留在服务端。
 */
(function () {
  "use strict";

  var CFG = window.__CLOUD_PUBLIC_CONFIG__ || {};
  var state = { client: null, model: null, models: [], ready: false };

  function sdk() {
    return window.WorkBuddyCloud || null;
  }

  function init() {
    if (state.ready) return state;
    var api = sdk();
    if (!api) throw new Error("云服务 SDK 未加载，请检查网络后刷新页面");
    if (!CFG.endpoint || !CFG.publishableKey) throw new Error("缺少云服务配置，请重新开通云服务");
    state.client = api.createWorkBuddyCloud({
      endpoint: CFG.endpoint,
      publishableKey: CFG.publishableKey,
    });
    state.ready = true;
    return state;
  }

  async function ensureModel() {
    init();
    if (state.model) return state.model;
    var models = await state.client.llm.models.list();
    state.models = models || [];
    if (!state.models.length) throw new Error("云服务当前没有可用的语言模型");
    var usable = state.models.find(function (m) { return m.disabled !== true; });
    if (!usable) throw new Error("云服务模型都处于停用状态");
    state.model = usable;
    return usable;
  }

  /* 把 CloudOpenAIError 的 code 前缀翻译成用户能看懂的一句话。 */
  function errorMessage(err) {
    var code = (err && err.error && err.error.code) || "";
    var detail = (err && err.error && err.error.message) || (err && err.message) || "";
    if (code.indexOf("auth_") === 0) {
      return "云服务鉴权失败：请从线上正式域名打开本页面（本地或第三方域名会被 Origin 校验拒绝）";
    }
    if (code.indexOf("quota_") === 0) {
      return code.indexOf("rate_limited") >= 0
        ? "云服务限流中，请稍后重试"
        : "云服务额度已用尽，请在 WorkBuddy 云服务里查看用量";
    }
    if (code.indexOf("request_") === 0) return "模型不接受当前请求参数：" + detail;
    if (code.indexOf("gateway_") === 0 || code.indexOf("model_") === 0) {
      return "模型服务暂时不可用，请稍后重试";
    }
    if (code === "gateway_stream_interrupted") return "生成被中断，已保留已生成的部分，可重试";
    return detail || "模型调用失败";
  }

  function isRequestError(err) {
    var code = (err && err.error && err.error.code) || "";
    return code.indexOf("request_") === 0;
  }

  /* 流式调用；jsonOnly 时优先要求模型返回 JSON，被拒则自动去掉该参数重试一次。 */
  async function chat(options) {
    init();
    var model = await ensureModel();
    var messages = [
      { role: "system", content: options.system },
      { role: "user", content: options.user },
    ];

    async function run(useJsonFormat) {
      var body = {
        model: model.id,
        messages: messages,
        stream: true,
        stream_options: { include_usage: true },
      };
      if (typeof model.temperature === "number") body.temperature = model.temperature;
      if (useJsonFormat) body.response_format = { type: "json_object" };
      if (options.signal) body.signal = options.signal;

      var text = "";
      var usage = null;
      for await (var chunk of state.client.llm.chat.completions.create(body)) {
        var choice = chunk.choices && chunk.choices[0];
        var delta = choice && choice.delta;
        if (delta && delta.content) {
          text += delta.content;
          if (options.onDelta) options.onDelta(text);
        }
        if (chunk.usage) usage = chunk.usage;
      }
      return { text: text, usage: usage, model: model.id };
    }

    if (!options.jsonOnly) return run(false);
    try {
      return await run(true);
    } catch (err) {
      if (!isRequestError(err)) throw err;
      return run(false);
    }
  }

  /* 模型常把 JSON 包在 ``` 里或加前后缀，这里做一次宽松抽取。 */
  function parseJSON(text) {
    var s = (text || "").trim();
    s = s.replace(/^```[a-zA-Z]*\s*/, "").replace(/```$/, "").trim();
    var start = s.indexOf("{");
    var end = s.lastIndexOf("}");
    if (start >= 0 && end > start) s = s.slice(start, end + 1);
    return JSON.parse(s);
  }

  async function postJSON(path, payload) {
    var response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    var data = await response.json().catch(function () { return {}; });
    if (!response.ok || data.error) throw new Error(data.error || ("请求失败（" + response.status + "）"));
    return data;
  }

  /* 一步到位：取提示词 -> 云 LLM 生成 -> 解析成 7 模块对象。 */
  async function generateCopy(params) {
    var spec = await postJSON("/api/copy-prompt", {
      title: params.title,
      facts: params.facts,
      keywords: params.keywords,
    });
    var out = await chat({
      system: spec.system,
      user: spec.user,
      jsonOnly: true,
      signal: params.signal,
      onDelta: params.onDelta,
    });
    var copy = parseJSON(out.text);
    copy.__meta = { model: out.model, usage: out.usage || null };
    return { copy: copy, modules: spec.modules || [] };
  }

  async function imagePrompts(copy, roles) {
    var data = await postJSON("/api/image-prompts", { copy: copy, roles: roles });
    return data.prompts || [];
  }

  window.OzonCloudLLM = {
    init: init,
    chat: chat,
    generateCopy: generateCopy,
    imagePrompts: imagePrompts,
    parseJSON: parseJSON,
    errorMessage: errorMessage,
    state: state,
  };
})();
