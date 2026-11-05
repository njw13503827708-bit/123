---
name: ozon-data-driven-listing
description: Research, screen, create, and optimize Ozon product listings using traceable seller, advertising, public-market, and 1688 supply evidence. Use for Ozon market scanning, product selection, Russian listing content, product-image planning or generation, and post-launch link diagnosis; do not use to bypass access controls or make unapproved account changes.
---

# Ozon 数据驱动精铺

Use this skill to turn traceable market, seller, advertising, public-market, and 1688 supply evidence into compliant Ozon listing decisions. Keep evidence, assumptions, calculations, and recommendations distinguishable so the user can audit the reasoning.

## Shared invariants

- **Truthfulness:** Never invent prices, sales, reviews, rankings, advertising metrics, supplier facts, citations, screenshots, or test results. Label estimates, proxies, stale data, and missing evidence explicitly; preserve source URLs and observation times where available.
- **Credentials and access:** Never request, store, expose, infer, or reproduce API keys, passwords, cookies, session tokens, or other credentials. Use only user-authorized access and permitted browser/app workflows; do not bypass CAPTCHAs, paywalls, rate limits, robots controls, login restrictions, or other access controls.
- **Compliance:** Treat Ozon rules, Russian consumer/product requirements, category restrictions, trademarks, copyright, privacy, advertising rules, and supplier/marketplace terms as hard constraints. Flag uncertainty and recommend human/legal review when the applicable rule is unclear.
- **Browser use:** Prefer rendered, authorized browser interaction for live pages and record what was actually observable. Do not claim that a page, account, dashboard, or metric was checked when it was not accessible or observed.
- **Image originality:** Create or plan original, licensable product imagery. Do not copy competitor images, logos, watermarks, protected characters, or misleading before/after claims; disclose generated or materially edited imagery when relevant.
- **Mutation approval:** Reading and analysis may proceed within authorization, but publishing, editing, deleting, ordering, bidding, messaging, uploading, or changing account/catalog data requires explicit user approval immediately before the mutation. Prepare drafts and previews without implying that they were applied.

## Modes

### 市场扫描

Load only [data-and-access.md](references/data-and-access.md), [compliance.md](references/compliance.md), and the market-scan and evidence sections of [output-templates.md](references/output-templates.md). Confirm market, category, time window, and authorized sources before bounded collection; capture each source, link, collection time, and market. Apply the compliance filter before recommending. Separate observations, calculations, and `推测`; label every inference visibly as `推测`, and report missing data rather than inventing it. Pause for user action on CAPTCHA or login failure.

Run [scripts/scan_market.py](scripts/scan_market.py) on the imported rows (`rows`, `market`, optional `brands_to_avoid`). It de-duplicates by `candidate_id` (falling back to `source`), keeps the newest `collected_at`, and flags restricted keywords and competitor brands. Report its counts and caveats verbatim; a flag means human review is required and is not a legal determination.

### 深度选品

Load [data-and-access.md](references/data-and-access.md), [compliance.md](references/compliance.md), [selection-model.md](references/selection-model.md), and the evidence, profit, opportunity, and decision sections of [output-templates.md](references/output-templates.md). Work only from prepared JSON inputs and run, in order:

1. [scripts/validate_evidence.py](scripts/validate_evidence.py) on one evidence document with `candidate_id`, `market`, ISO `collected_at`, `evidence`, and `conclusions`.
2. [scripts/calculate_profit.py](scripts/calculate_profit.py) on the eight required cost fields: `sale_price`, `procurement`, `first_mile`, `last_mile`, `commission_rate`, `ad_rate`, `return_loss_rate`, and `currency_buffer_rate`; retain its unrounded `decision_margin_rate` for gating.
3. [scripts/score_opportunity.py](scripts/score_opportunity.py) on `dimensions` (exactly its eight defined keys), the calculator's `decision_margin_rate`, `flags`, and `confidence`; pass optional validated `weights` or `margin_threshold` only when the user requests overrides.

Apply compliance flags before profit and scoring. A hard exclusion or missing core cost data prevents a recommendation. Seller and Performance evidence is seller-side only; never treat an inferred competitor metric as direct competitor sales.

### 打造链接

Load [image-workflow.md](references/image-workflow.md), [listing-workflow.md](references/listing-workflow.md), and the relevant listing, image, Russian-QA, and compliance sections of [output-templates.md](references/output-templates.md). Enter only after selection passes or the user explicitly chooses the product. Build a sourced factual product sheet and stop final production at the missing-facts gate. Analyze reference images for visual logic only; do not copy assets. Present `稳健转化版` and `视觉冲击版`, then obtain the user's selection before bulk image generation. Route actual image work to the image-generation capability.

Before delivery, run [scripts/build_listing_package.py](scripts/build_listing_package.py) on the confirmed draft, the product fields (`article`, `name`, `price_rub`, `brand`) and the image list. It returns the import-row preview plus a `findings` list; every `high` item blocks review. Its column mapping follows the common Ozon import fields and must be checked against the current official template before any upload.

Also verify product fidelity, check current official Ozon image rules for the applicable market/category, and complete Russian buyer-copy QA (the package builder covers Chinese leftovers, unsubstantiated claims, keyword stuffing, competitor brands, image resolution and watermarks deterministically). Provide drafts and exact change previews only; upload or live edits require explicit approval immediately before the mutation.

### 链接诊断

Load [data-and-access.md](references/data-and-access.md), [diagnostics.md](references/diagnostics.md), and the diagnostic and experiment sections of [output-templates.md](references/output-templates.md). Use like-for-like market, channel, activity/inventory context, and date windows. Attribute Seller/Performance metrics only to the seller's own listing and advertising; include sample-size caveats and distinguish correlation from causality. Run [scripts/diagnose_listing.py](scripts/diagnose_listing.py) on the seller's own metrics (`impressions`, `clicks`, `cart_adds`, `orders`, `returns`, `ad_spend`, `ad_revenue`, plus `market` and `window`). It derives funnel rates, marks samples below the floors (1000 impressions / 100 clicks / 30 orders) as insufficient, and returns ranked experiments with rollback conditions. Report its caveats; never promote a correlation into a cause. Return ranked, reversible experiments with success metrics, observation windows, and rollback conditions. Account or listing mutations require an exact preview and explicit approval.

## Ozon 直传硬约束（`/v3/product/import`）

这些结论来自对真实店铺（606 个商品）的实测与 Ozon 返回的错误码，不是文档转述。改导入逻辑前必读。

**1. 必填字段（缺一个就 `imported` 成功但商品上不了架）**

除 `offer_id` / `name` / `price` / `currency_code` / `vat` / `description_category_id` / `type_id` / `images` 之外，还必须给：

- `attributes`：至少覆盖该类目的全部必填项。典型必填——`85` 品牌、`9048` 型号名、`8229` 类型。缺 9048 会报 `error_attribute_values_empty`。
- `weight` / `weight_unit`（`"g"`）与 `width` / `height` / `depth` / `dimension_unit`（`"mm"`）。缺任一项报 `missing_dimension`。

**2. `images` 必须是公网 http(s) 直链。** Ozon 服务器自己去下载；本地路径无效。链接超时或非图片会报 `pics_http_error`。建议先 `GET` 一次确认 200 + `image/jpeg`。

**3. 类目错误是硬驳回。** 商品挂到不匹配的类目会得到 `DESCRIPTION_DECLINE`「所选类目与商品不符」，不是警告。类目必须由标题匹配得到，**不能**随便沿用账号里第一个商品的类目当模板。

**4. 同一商品不要提交两次。** 若两个 `offer_id` 的品牌 + 型号(`9048`) + 类目相同，Ozon 会判定为同一 SPU 并合并，后提交的那个变成「未在售」并报 `SPU_ALREADY_EXISTS_IN_ANOTHER_ACCOUNT`。型号值要能区分不同商品。

**5. 富内容（属性 `11254`）用 widget 格式，字段直接挂在 widget 上，没有 `params` 包装层。**

```json
{
  "content": [
    {"widgetName": "raTextBlock",
     "text": {"size": "size2", "color": "color1", "content": ["字符串", "字符串数组"]}},
    {"widgetName": "raShowcase", "type": "billboard",
     "blocks": [{"img": {"src": "https://…", "srcMobile": "https://…",
                         "width": 1200, "height": 1200,
                         "widthMobile": 600, "heightMobile": 600},
                 "title": "标题", "text": {"content": ["说明"]}}]}
  ],
  "version": 0.3
}
```

三个易错点：**不要 `params` 包装**、widget 名是 **`raTextBlock`** 不是 `raText`、`text.content` 必须是**字符串数组**。写错会得到 `erased_attribute_value`「Rich-контент JSON не соответствует шаблону」，整段富内容被静默丢弃。
官方校验器：`https://rich-content.ozon.ru/sandbox`。

**6. 排查商品真实状态用只读接口**，不要靠猜：`/v3/product/list`（分页取全量，`result.total` 给总数）→ `/v3/product/info/list`（按 `offer_id` 批量，返回 `statuses.moderate_status` 与 `errors[]`）。`status_name` 为「Не продается」时看 `errors`。

**7. 图片硬约束，主图不能用生图。** 主图必须是**纯白背景 RGB(255,255,255)**、1:1、长宽边 ≥1000px、商品主体占比 ≥60%，且**不能出现任何文字**——包括俄语标题、促销标签、水印、logo、二维码。所以带俄语标题的信息图只能做**附加图**（一个商品最多 29 张附加图）。

因此主图必须从供应商原图处理：`scripts/make_ozon_main_image.py 原图.jpg 输出.jpg --crop-bottom <比例> --threshold <亮度>`——裁掉原图的中文横幅，再把近白背景推到纯白。带文字的图用 `scripts/finalize_ozon_images.py` 处理成附加图。**生图模型会在右下角加自己的水印，必须裁掉**（提示词里要求底部留 14% 空白，再按该比例裁）。

## 俄语文案与图片硬规范（用户给定，优先于一切默认写法）

来源：用户提供的《OZON 俄语跨境商品文案专家提示词》与《生成图专家提示词》（2026-09-16）。
**产出文案和图片前必须先读本节；与本文档其他地方的默认写法冲突时，以本节为准。**

### 文案

**固定 7 模块，顺序不可调换、不可合并缺项：**

1. `Товарный заголовок` — 俄语标题，**必须附字符数校验，总长 ≤130 字符**
2. `Теги` — 标签列表，**必须 `#` 开头、单词间用下划线 `_`、禁止空格顿号斜杠，单条 ≤25 字符**
3. `Краткое описание` — 俄语简介
4. `Полное описание` — 俄语完整详情，通顺长文
5. `Заголовки для инфографики` — 适配主图制图的俄语短句标题
6. `Ключевые преимущества` — 短句化俄语核心卖点，适配图文排版
7. `Таблица технических параметров` — 两列 `Параметр / Значение`；**未知的重量/尺寸/容量一律写「Не указан」，禁止编造**

**硬性禁令（全品类永久禁止写入文案）：** 发货地、发货时效、揽收速度、物流运费、包邮、
定制、贴牌、来图定做、工厂、货源、批发市场、1688、拿货、批发、起订量、阶梯价格、
任何标价、优惠券、满减、首单优惠、分期、银行优惠、库存数量、清仓倒计时、促销活动、
复购率、销量、好评率、回头率、店铺年限、售后（7 天无理由、退货包运费、晚发赔付）、
代发、分销铺货、比价。**文案只保留商品本身的物理属性。**

**IP 侵权禁令：** 迪士尼、漫威、三丽鸥等卡通 IP 名称全部删除，统一替换为
`мультяшный принт`（动漫印花）。

**其他：** 禁止在正文堆砌品牌（品牌只进参数栏）；禁止夹带中文进俄语正文；
拒绝生硬机翻长句，拆成短句；只保留材质、尺寸、重量、颜色、结构、功能、适配年龄、
使用场景、版型工艺。面料/背负/户外/年龄/单位的固定俄语译法见用户提示词原文。

### 图片

- **比例 3:4 竖图**（不是 1:1）。商品主体**绝对不能改变**：外形、结构、比例、尺寸、
  颜色、材质、角度、纹理、图案、图内文字全部保持与原图一致；不得变形拉伸压缩旋转。
- **每次只出 1 张成品图**，不做多方案。
- 画面文字分两层：**大标题在画面上方**（商品完整名称，俄语自然表达）；
  **副标题 2–4 个爆款卖点，排布在四周靠边位置**，可用图标+文字，**不遮挡商品主体**。
- 原图若有尺寸/规格/容量/颜色参数，以标签、尺寸线、参数卡片形式标在显眼位置。
- 风格：写实商业摄影、柔光、2K 高清、背景与商品自然融合、主体边缘清晰、
  色调干净明亮有质感、符合俄罗斯电商展示习惯。不要过度炫技和艺术化。
- **禁止：** 改变商品主体、变形、生成多余物品、背景杂乱、文字模糊、俄语错误、乱码、
  **水印**、二维码、无关品牌标识、**人物手部或身体遮挡商品**、场景压过主体、过度装饰、低清晰度。

### 落地到脚本

- 生图后必须过 `scripts/finalize_ozon_images.py --crop-bottom 0.045 --aspect 3:4 --size 1600`：
  裁掉模型自带水印，再按 3:4 补边（边缘像素复制，不裁不拉伸商品），产出 1200×1600。
- 白底主图另走 `scripts/make_ozon_main_image.py`（裁中文横幅 + 近白背景推纯白）。
- **主图不能有任何文字**（见上节第 7 条）；带俄语标题的图只能当附加图。

## 云服务免密钥 LLM（线上文案的模型通道）

线上工作台通过 WorkBuddy 云服务调用大模型，**调用点在浏览器，不在 Python 服务端**：

- 云服务的模型通道按「应用 + Origin」授权。服务端代发属于官方明令禁止的代理模式
  （等于把免密钥通道变成任人可用的公共代理）。因此职责这样切：
  - 后端只做两件事 —— `POST /api/copy-prompt` 产出 system/user 提示词，
    `POST /api/generate-from-title` 接收 `copy` 并组装上架数据（同时**再过一遍** `app/copy_guard` 红线）；
  - 真正的 `chat.completions.create` 由 `app/static/cloud-llm.js` 在浏览器里发起。
- 初始化只能传 `publicConfig.endpoint` + `publicConfig.publishableKey`（开通云服务时返回），
  两个值写在 `app/static/index.html` 的 `window.__CLOUD_PUBLIC_CONFIG__` 里。
  厂商密钥与环境 id 始终留在服务端，不进前端、不进日志。
- 硬约束：只能 `stream: true`（没有非流式接口）；第一条消息必须是 `system`，否则直接报错；
  流结束后自己把 content 拼起来再 `JSON.parse`（模型常包 ```，要剥）。
- 应用 id `wbapp_TA7GI1seSmrXlmgc33EsPl`（Ozon精铺工作台）在**云服务和发布之间共用**。
  重新发布必须传 `appId` 复用它；用 `createNewApp` 会换域名，Origin 对不上，模型调用直接 401。
- 本地或第三方域名打开页面时模型调用必然失败（Origin 不匹配），这是预期行为，不是 bug ——
  只能在线上域名验证。
- `app/` 与 `deploy/` 是同一份代码的两个副本，**线上跑的是 `deploy/`**：改完必须两边同步。

### 人工出图衔接

云 LLM 出的是文案；图片按卖家决定人工出图。链路：

1. 文案 JSON 拿到后调 `POST /api/image-prompts`（或离线跑
   `scripts/build_image_prompts.py copy.json -o 生图提示词.md --role "安装 4 步=УСТАНОВКА В 4 ШАГА"`）
   生成每张图的 3:4 提示词。
2. **第 1 张永远是纯白底、禁止任何文字**（Ozon 主图硬规），带俄语大标题的图只能当附加图。
3. 图上只标已知参数，`Не указан` 不要画到图上。
4. 出图回传后走 `scripts/finalize_ozon_images.py --crop-bottom 0.045 --aspect 3:4` 裁水印补边框。

## Generation routing

Scanning, selection, diagnostics and package QA are local deterministic computation and need no credentials. Generation calls go through the provider layer: simple, high-volume tasks (keyword extraction, category suggestion, attribute normalization, translation QA, compliance pre-check) default to free providers, while Russian copy and image generation default to OpenAI. Override per task with `PROVIDER_SIMPLE`, `PROVIDER_COPYWRITING` and `PROVIDER_IMAGE`. Keyless local runtimes such as Ollama are never auto-selected. Never request, log, echo or write a provider key; report only whether one is configured.

## Response contract

Every analytical result states its mode, data window, markets, sources/links, and a `事实`/`计算`/`推测` label for each conclusion or metric. It also states freshness, missing fields, confidence, hard exclusions, unresolved review items, a precise next action, and any required approval. Each inferred metric must visibly say `推测` and cite its derivation evidence. Never present a competitor estimate as directly observed sales unless the cited source explicitly exposes that value.
