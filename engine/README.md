# 有据可评 · 检索与伦理核查引擎

`engine.create_engine().run_audit(request, on_progress)` 实现冻结的 `EvidenceEngineProtocol`。后端可以在工作线程中同步调用。一次成功调用返回 `AuditResult`，并依次发出六组 `running` 和 `completed` 事件。身份推断和整段评分指令会得到 `blocked_by_ethics`，进度事件会说明跳过的阶段。

## 从仓库根目录运行

使用 Python 3.10 或更高版本。

```sh
python -m pip install -r engine/requirements.txt
python -m pytest engine/tests -q
python -m contracts.export_schema --check
```

```python
from contracts.schemas import AuditRequest
from engine import create_engine

request = AuditRequest(case_id="case_01_dreamdistribution_overclaim")
result = create_engine().run_audit(request, lambda e: print(e.step_index, e.stage, e.status))
for claim in result.verdicts:
    print(claim.original_statement, claim.verdict, claim.recommendation)
```

上传材料通过 `AuditRequest(paper_title=..., paper_text=..., review_text=...)` 传入。调用者显式指定的文本和截稿日优先。演示文件名与 `case_id` 相同。每次调用独立持有材料、锚点与复核报告。

## DeepSeek 与数据缓存

在仓库根目录的本机 `.env` 填入团队配置。使用根目录模板时，同时填写 API 地址和模型名。

```dotenv
LLM_API_KEY=<本机密钥>
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-v4-pro
```

也可以单独配置 `DEEPSEEK_API_KEY`，此时使用 DeepSeek 官方地址，`DEEPSEEK_MODEL` 可覆盖默认模型。通用密钥和专用密钥同时存在时，通用配置优先。客户端通过 Chat Completions JSON 模式提取主张、比对陌生文献并生成评议，对超时、限流及无效 JSON 做有限重试。[DeepSeek JSON 输出文档](https://api-docs.deepseek.com/guides/json_mode/)

| 设置 | 用途 |
| --- | --- |
| `ENGINE_OFFLINE=1` | 仅运行本地规则、文献种子和已有查询缓存。缺少密钥和常规 pytest 运行自动使用此模式。 |
| `ENGINE_TIMEOUT_SECONDS` / `ENGINE_RETRIES` | 学术检索网络超时与模型重试次数，默认 15 秒和 1 次。 |
| `LLM_THINKING_MODE` | 显式选择 `enabled` / `disabled`；未显式覆盖时采用分级思考策略（Stage 2 `low`、Stage 4 `disabled`、Stage 6 `medium` 且异常重试自动降档为 `low`），兼顾核查质量与响应耗时。 |
| `LLM_MAX_TOKENS` | 单次模型输出预算，包含思考过程与最终 JSON；DeepSeek 端点默认 32768（其他 OpenAI 兼容端点默认 16384）。 |
| `LLM_TIMEOUT_SECONDS` | 单次模型请求超时，默认 240 秒；独立于学术检索超时。 |
| `ENGINE_CACHE_DIR` | 公开文献的查询缓存，默认 `~/.cache/youjukeping`。每条查询使用摘要作为文件名，并原子写入公开元数据。 |
| `S2_API_KEY` | Semantic Scholar 可选检索密钥。arXiv Atom API 与 OpenAlex Works API（限定计算机科学概念并重建倒排摘要）无需密钥即可并行联检。 |

`cache/literature_cache.json` 收录 16 篇公开学术文献的 `arXiv v1` 首版快照。实验摘录链接到 arXiv 首版的对应章节或表格。预置引用量取自 2026-12-08 的 OpenAlex 记录，每篇保留来源链接。引用量用来演示默认排序的流行度偏差。截稿前可得性的依据是最早可核实的公开日期。在线检索遇到某个来源限流时，同一次核查会继续使用其他来源和缓存。

## 六阶段与伦理开关

| 阶段 | 实现与行为 |
| --- | --- |
| 解析材料 | `audit_engine.py` 只选取推理所需的正文、审稿文字、标题和截稿日。`privacy_sanitizer.py` 遮盖隐私标识。`prompt_injection_shield.py` 在任何模型或检索调用前隔离文档指令。等长遮盖保留原始偏移。 |
| 提取主张 | `claim_extractor.py` 对长篇 PDF 执行页眉/行号清洗、全文主体与实验章节结构化浓缩及实验表格块（`Table 1..N`）切分，分别抽取高争议论文主张、规范审稿质疑、指定文献和实验条件，并规划带领域约束的学术检索式。 |
| 检索公开文献 | `neutrality_guard.py` 分别搜索可能遗漏的竞争工作与已用基线、协议差异。`retriever.py` 并行联检 arXiv、Semantic Scholar 与 OpenAlex（计算机学科过滤），合并重复文献并防止年份占位符回溯篡改精确公开日。 |
| 核对实验条件 | `comparability.py` 分项记录公开日期、任务、数据与指标、算力与协议，结合 Fail-Closed 领域门控剔除跨学科噪声。模型提出的跨语言语义对应需要双方原文摘录。`fairness_reranker.py` 按内容计算公平名次。 |
| 伦理核验 | `ethics/evidence_locator.py` 支持跨 PDF 软换行、连字符断词与边栏行号的无损原文偏移解析（严格保护正负号、小数点与词边界），采用会话级索引避免全局内存残留。所需原文无法定位时，判断降为低置信度的“缺少依据”。 |
| 汇总评议 | `synthesis.py` 核对候选文献（支持文内引用缩写别名自动绑定）与适用范围。`deliberation.py` 注入独立实验表格块与外部文献证据，对论文自查主张与审稿争议分别执行防自证循环的三选一核验。 |

默认截稿日是 2024-10-01。按本项目的筛选口径，截稿前四个自然月到截稿日当天属于同期窗口，之后公开的工作排除出强制对比。仅知年份时保留未知。arXiv 已知在截稿后更新的摘要不能作为截稿前版本的实验依据。

每条 `original_statement` 使用 `supported`（支持）、`partially_supported`（部分支持）、`unsubstantiated`（缺少依据）之一。有可核验反证时，`opposing_anchor_ids` 列出反向摘录。如果所给材料无法证实任何实质部分，结论注明缺口、置信度最高为 0.35，默认进入人工复核。空反证栏表示没有已核实的反向摘录。服务的 `model_name` 会标出实际使用的模型、本地规则或调用失败后的回退。

论文和审稿意见的 `char_span` 对应传入文本。外部文献的区间对应同一来源 URL 下按顺序拼接的已采集段落，以两个换行符分隔。外部锚点同时提供章节链接、具体引文和公开日期。PDF 元数据清理、文件销毁和复核日志写入由后端处理。

主题检索使用截稿日期过滤，点名文献单独检索以核验实际公开时间。遇到稿后更新的 arXiv 摘要会尝试读取首版，并核对返回的版本号和段落时间。[arXiv API 手册](https://info.arxiv.org/help/api/user-manual.html) · [Semantic Scholar 接口文档](https://api.semanticscholar.org/api-docs/graphs)

30 条 ICLR 争议在三选一模式下的覆盖率、AC 一致率及逐条结果见[三选一实测](benchmarks/2026-12-08-three-choice.md)。此前允许弃答时的表现见[上轮诊断](benchmarks/2026-12-08-abstentions.md)。
