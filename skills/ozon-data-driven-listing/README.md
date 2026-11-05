# Ozon 精铺工作台

从「商品名称 + 参考图」到「可在 Ozon 卖家后台导入的上架包」的本地工作台。
所有分析在本机完成，任何创建、修改或上传动作都只生成草案与预览，不会自动执行。

## 启动

双击 `run_app.bat`，或在此目录运行：

```powershell
.\run_app.bat
```

浏览器会打开 `http://127.0.0.1:8765`。应用只监听本机回环地址。

启动脚本会逐个验证候选解释器，自动跳过 `WindowsApps` 下的 Microsoft Store 存根
（该存根执行 `python --version` 返回退出码 9009 且无输出，会导致误判为已安装 Python）。

自检解释器：

```powershell
.\run_app.bat --check
```

## 模型通道

分析功能（扫描、选品、诊断、上架包校验）**不需要任何密钥**，全部为本地确定性计算。

生成类功能需要配置至少一个模型提供方。凭证只从环境变量读取，不写入项目、不回显到浏览器、不进入日志。

| 任务 | 默认提供方 | 说明 |
|---|---|---|
| 简单任务（关键词提取、类目建议、属性规整、翻译校验、合规预检） | 免费模型优先 | 硅基流动 → 智谱 → Groq → 百炼 |
| 俄语文案生成 | OpenAI | 可切到国内可达模型 |
| 商品图生成 | OpenAI | 目前仅 OpenAI 提供图片生成 |

常用环境变量：

```text
OPENAI_API_KEY            OpenAI 密钥
OPENAI_BASE_URL           可选，替换为可访问的网关（默认 https://api.openai.com/v1）
OPENAI_TEXT_MODEL         可选，默认 gpt-5
OPENAI_IMAGE_HOST_MODEL   可选，默认 gpt-5
OPENAI_PROXY              可选，形如 http://127.0.0.1:7890

SILICONFLOW_API_KEY       硅基流动（有免费额度）
ZHIPU_API_KEY             智谱 GLM（glm-4-flash 免费）
DASHSCOPE_API_KEY         阿里云百炼
GROQ_API_KEY              Groq（有免费额度）
OLLAMA_BASE_URL           本地 Ollama，默认 http://127.0.0.1:11434/v1
```

用环境变量覆盖任务路由：

```text
PROVIDER_SIMPLE        例如 siliconflow / zhipu / groq / ollama
PROVIDER_COPYWRITING   例如 openai / dashscope
PROVIDER_IMAGE         例如 openai
```

本地 Ollama 无需密钥，因此**不会被自动选中**，必须显式设置 `PROVIDER_SIMPLE=ollama` 才会使用，
否则会误判为可用而导致请求发往未启动的本地服务。

设置方法：Windows「编辑系统环境变量」→ 新增用户变量 → 重新打开终端或重启应用。
点击右上齿轮可查看当前已配置的提供方与路由。

## 四个模式

| 模式 | 后端 | 说明 |
|---|---|---|
| 市场扫描 | `/api/scan` | 去重（保留最新观测）、受限词与竞品品牌标记、缺失字段统计 |
| 深度选品 | `/api/analyze` | 证据校验 → 三情景利润 → 机会评分，硬闸门未过不得进入下一步 |
| 打造链接 | `/api/generate-listing`、`/api/generate-image`、`/api/package` | 俄语文案、批量原创图、上架包导出 |
| 链接诊断 | `/api/diagnose` | 漏斗指标、样本量提示、排序实验（含回滚条件），不输出因果结论 |

## 一键上架包流程

1. **打造链接**页填写「已确认产品事实」JSON，上传 1688 / 拼多多 采集的参考图。
2. 选择创意方向与**多个图片角色**，批量生成原创商品图。
3. 点击「生成俄语链接草案」，得到标题、卖点、描述、Rich 内容与关键词。
4. 填写 Артикул、价格、品牌，点击「生成上架包」。
5. 页面展示导入行预览与**待确认清单**（中文残留、绝对化用语、医疗宣称、堆词、竞品品牌、图片分辨率、水印）。
6. 下载 `ozon-import-package.json`；列名需与卖家后台当前官方模板核对后再导入。

上架包也可从命令行生成：

```powershell
python scripts/build_listing_package.py payload.json --out-dir output
```

## 命令行工具

```powershell
python scripts/diagnose_listing.py metrics.json     # 链接诊断
python scripts/scan_market.py scan.json --market RU  # 扫描筛查（支持 CSV / JSON）
python scripts/smoke_check.py                        # 接口冒烟自检
```

## 测试

```powershell
python run_tests.py
```

## 数据格式

### 市场扫描（批量候选清单）

导入位置：页面左侧「市场扫描」→ 右上角「导入 CSV / JSON」。可导入 CSV 或 JSON，**JSON 推荐先用**（解析更稳）。

JSON 顶层必须是**数组**（也兼容 `{"rows": [...]}`）：

```json
[
  {
    "candidate_id": "600001",
    "candidate": "加厚不锈钢收纳箱 30L",
    "source": "https://www.ozon.ru/product/example-1/",
    "collected_at": "2026-09-15",
    "market": "RU",
    "kind": "observed",
    "confidence": 0.9
  }
]
```

CSV 表头写法（第一行）：

```csv
candidate_id,candidate,source,collected_at,market,kind,confidence
600001,加厚不锈钢收纳箱 30L,https://www.ozon.ru/product/example-1/,2026-09-15,RU,observed,0.9
```

字段说明：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `candidate_id` | 否 | 去重主键，优先使用 |
| `candidate` | 是 | 候选商品名 |
| `source` | 建议 | 来源链接；无 id 时用链接去重 |
| `collected_at` | 建议 | `YYYY-MM-DD` 或 `YYYY-MM-DDTHH:MM`；缺失会记为数据缺口 |
| `market` | 否 | `RU` / `KZ` / `BY` / `KG`，默认取页面选中的市场 |
| `kind` | 否 | `observed`（事实）/ `calculated`（计算）/ `inferred`（推测），默认 `observed` |
| `confidence` | 否 | 0–1 数字；缺失会记为数据缺口 |
| `brand`、`category` | 否 | 参与受限关键词与竞品品牌筛查 |

导入后点「运行筛查」执行去重、合规标记和缺失字段统计；点「生成候选模板」可导出深度选品所需的 JSON 骨架。

现成样例：`imports/市场扫描模板.json`、`imports/市场扫描模板.csv`（2 条最小示例）；
`imports/ozon_market_scan_from_china.json`、`imports/ozon_market_scan_from_china.csv`（100 条真实导出）。

### 深度选品（单个候选的完整证据）

导入位置：页面左侧「深度选品」→ 右上角「导入数据」。需要三大段 `evidence` / `profit` / `score`，
可直接参考 `tests/fixtures/valid_candidate.json`。真实决策必须替换全部示例数据。

### 打造链接 / 图片直传

- 图形化入口：「直接上传产品图 + 标题」，上传图片后点「生成 Ozon 文案」。
- 产品事实为 JSON 对象，关键词为 JSON 数组，参考图支持 PNG、JPEG、WebP。

### 链接诊断

导入卖家自有指标 JSON；输出是待验证实验，不是因果结论。

## 边界

本应用默认只生成分析和草案。提交到 Ozon 需要你在界面上二次确认：
「发布预览」只返回精确载荷，「确认发布」才会调用 `/v3/product/import`。
Ozon 页面在本机返回 403，属正常反爬，扫描数据需由用户自行导出后导入。
Ozon 服务器只能下载公网 http(s) 图片，本地上传的图片仅用于预览。
