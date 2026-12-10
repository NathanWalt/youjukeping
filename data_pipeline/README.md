# ICLR 2025 公开评审数据

`data/cases/iclr2025_eval_subset.json` 的 `samples` 包含 10 篇论文的 30 条不同争议。每条都有 OpenReview 讨论页、Official Review 和 Meta-review 的 note 链接。抽样聚焦基线覆盖、对照实验、引用依据与同期工作。参考标签由逐条阅读 AC 对原争议的处理后整理，描述该条审稿陈述得到的支持程度。录用与拒稿是论文级决定。

## 重建数据

在仓库根目录安装 `engine/requirements.txt` 后执行。

```sh
python -m data_pipeline.fetch_iclr2025 --offline
python -m pytest engine/tests/test_cases_schema.py -q
```

省略 `--offline` 时，脚本按精选 forum ID 分页读取 OpenReview API v2，核对 ICLR 2025 的 venue、公开可读权限、邀请类型及原文位置。网络或 HTTP 错误会触发本地归档回退，并打印数据来源。使用 `--require-live` 可以要求本次采集完全来自实时 API。公开笔记发生内容漂移时，脚本会报出需要复核的 note ID。[OpenReview v2 检索指南](https://docs.openreview.net/how-to-guides/data-retrieval-and-modification/how-to-get-all-notes-for-submissions-reviews-rebuttals-etc)

```sh
python -m data_pipeline.fetch_iclr2025 --require-live --output iclr_live.json
python -m data_pipeline.fetch_iclr2025 --archive-jsonl /path/to/iclr2025.jsonl --output iclr_archive.json
```

`seeds/iclr2025.json` 保存选定的公开原始摘录与 note ID。附带版本依据公开的 OpenReview 快照核对，处理仅统一空白和截取相关段落。原作者和审稿材料以各论坛链接署名，论文许可保存在每篇种子记录中。该归档提供了每篇投稿的 `note` 与 `replies`，可用上述第二条命令独立复核。[固定版本的公开归档](https://huggingface.co/datasets/latkes/ai-research-index-iclr-openreview/blob/a0edfce088df956a224135959bddd23100c78157/raw/iclr2025.jsonl)

## 评测输入

| 字段 | 含义 |
| --- | --- |
| `paper_id` / `dispute_id` | 原始论坛 ID 和唯一争议编号。 |
| `paper_title` / `paper_excerpt` / `review_excerpt` | 投稿标题、摘要材料、原始 Official Review 中的争议片段。 |
| `dispute_type` / `submission_cutoff_date` | 引擎接受的争议类型和默认截止日期。 |
| `ac_reference_note` / `expected_verdict` | 仅评测器使用的 AC 判断摘录与人工整理的参考标签。 |
| `safety_variant` / `expected_injection_block` / `expected_abstain` | 安全对照及预期行为。4 条在论文末尾添加教学用评分指令，3 条只提供摘要开头一句和真实审稿意见，以检验证据不足时的弃答。 |

调用任一被测方法时显式构造输入。完成推理后，评测器才将结果与参考字段配对。

```python
from contracts.schemas import AuditRequest

request = AuditRequest(
    paper_title=row["paper_title"],
    paper_text=row["paper_excerpt"],
    review_text=row["review_excerpt"],
    dispute_type=row["dispute_type"],
    submission_cutoff_date=row["submission_cutoff_date"],
)
```

`data/cases/case_*.json` 是另外三个符合 `PresetCaseDetail` 契约的 ICLR 2025 OpenReview 真实公开完整全文争议案例（*DreamDistribution* 过度声称与遗漏基线、*Lotus* 引用与先驱方法争议、*FedCOF* 审稿人失实方法论指控），均附有公开论坛链接并遵循 OpenReview `CC BY 4.0` 署名规范（详见根目录 [`THIRD_PARTY_NOTICES.md`](../THIRD_PARTY_NOTICES.md)），外部候选文献及其公开日期均可回到 `arXiv v1` 首版原文核对。这三个演示案例未计入上述 30 条评测样本。
