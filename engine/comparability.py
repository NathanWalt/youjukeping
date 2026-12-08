"""Content comparisons. Unknown experimental details remain visible in the matrix."""

from calendar import monthrange
from datetime import date
import re
from typing import Literal

from pydantic import BaseModel, Field

from contracts.schemas import CandidatePaperComparison, ComparabilityDimension
from .claim_extractor import StudyProfile
from .retriever import Literature, normalize_date, words


class SemanticMatch(BaseModel):
    dimension: Literal["task_alignment", "dataset_and_metric", "compute_and_protocol", "substantive_relevance"]
    status: Literal["comparable", "partially_comparable", "incomparable"]
    target_quote: str = Field(min_length=6, max_length=450)
    candidate_quote: str = Field(min_length=6, max_length=450)


def terms(values):
    return {re.sub(r"[\s_‐‑–-]+", " ", v.strip().casefold()) for v in values if v.strip()}


def publication_window(published: str | None, cutoff: str):
    deadline = date.fromisoformat(cutoff)
    # The project treats the four calendar months up to and including the cutoff as concurrent.
    previous_month = deadline.year * 12 + deadline.month - 1 - 4
    year, month = divmod(previous_month, 12)
    boundary = date(year, month + 1, min(deadline.day, monthrange(year, month + 1)[1]))
    if not normalize_date(published):
        return None, "insufficient_info", "未取得精确公开日期，无法确定投稿前是否可得。"
    public = date.fromisoformat(published[:10])
    if public > deadline:
        return False, "incomparable", f"{public} 晚于截稿日 {deadline}，排除强制比较。"
    if public >= boundary:
        return True, "partially_comparable", f"{public} 在截稿前四个月窗口内，列为同期工作，供人工复核。"
    return True, "comparable", f"{public} 已公开，早于同期窗口起点 {boundary}。"


def compare_field(label, left, right):
    a, b = terms(left), terms(right)
    if not a or not b:
        return "insufficient_info", f"{label}的一方缺少可核验的描述。"
    common = sorted(a & b)
    if common:
        return "comparable", f"{label}均涉及 {'、'.join(common)}。"
    if label == "任务":
        sub_matches = [
            x if len(x) <= len(y) else y
            for x in a for y in b
            if words(x) and words(y) and (words(x) <= words(y) or words(y) <= words(x))
        ]
        if sub_matches:
            shared_str = "、".join(sorted(set(sub_matches)))
            return "comparable", f"{label}核心范畴一致，均聚焦 {shared_str}。"
        shared_words = words(" ".join(a)) & words(" ".join(b))
        if len(shared_words) >= 2:
            return "partially_comparable", f"{label}存在实质子方向交集（{'、'.join(sorted(shared_words))}）。"
    return "incomparable", f"{label}分别为 {'、'.join(sorted(a))} 和 {'、'.join(sorted(b))}。"


def dataset_metric(target, candidate):
    dataset, ds_text = compare_field("数据集", target.datasets, candidate.datasets)
    metric, metric_text = compare_field("评价指标", target.metrics, candidate.metrics)
    if dataset == "comparable" and metric == "comparable":
        status = "comparable"
    elif "comparable" in (dataset, metric):
        status = "partially_comparable"
    elif "incomparable" in (dataset, metric):
        status = "incomparable"
    elif dataset == metric:
        status = dataset
    else:
        status = "partially_comparable"
    return status, ds_text + metric_text


def protocol(target, candidate):
    a, b = terms(target.protocols), terms(candidate.protocols)
    if not a or not b:
        return "insufficient_info", "缺少训练方式、模型或算力预算，尚不能确认协议一致。"
    for group in (r"training free|fine tuning|pretraining", r"zero shot|few shot",
                  r".*\d+\s*tokens?(?: cache)?", r".*\d+\s*gpus?", r".*\d+\s*gb",
                  r".*\d+b(?: instruct.*)?"):
        x = {t for t in a if re.fullmatch(group, t)}
        y = {t for t in b if re.fullmatch(group, t)}
        if x and y and not x & y:
            return "incomparable", f"协议冲突：{'、'.join(sorted(x))} 与 {'、'.join(sorted(y))}。"
    if a <= b:
        return "comparable", "已披露的目标实验条件均可对应：" + "、".join(sorted(a)) + "。"
    if a & b:
        return "partially_comparable", "部分条件匹配，仍需核实：" + "、".join(sorted(a - b)) + "。"
    return "insufficient_info", "双方协议描述缺少可直接对照的条件。"


def substantive_relevance(target, candidate):
    for label, field in (("理论依据", "theories"), ("核心方法", "methods")):
        shared = terms(getattr(target, field)) & terms(getattr(candidate, field))
        if shared:
            return "comparable", f"{label}有实质交集：{'、'.join(sorted(shared))}。请核对直接借用关系。"
    shared_task = terms(target.tasks) & terms(candidate.tasks)
    shared_data = terms(target.datasets) & terms(candidate.datasets)
    if shared_task and shared_data:
        return "comparable", "问题设定与所用数据集均重合，可据此讨论该文献。"
    if shared_task or shared_data:
        return "partially_comparable", "存在任务或数据集交集，直接的方法依赖仍待核实。"
    if target.tasks and candidate.tasks and target.methods and candidate.methods:
        return "incomparable", "具体任务及核心方法均有差异，目前材料无法支持强制引用。"
    return "insufficient_info", "缺少问题、方法或数据依赖信息，仅凭领域或标题相似无法判定。"


def compare_paper(target: StudyProfile, paper: Literature, cutoff: str, citation: bool = False,
                  matches: tuple[SemanticMatch, ...] = ()):
    other = paper.profile
    prior, time_status, time_reason = publication_window(paper.published_date, cutoff)
    task = compare_field("任务", target.tasks, other.tasks)
    pairs = [
        ("publication_window", "公开时间窗口", (time_status, time_reason)),
        ("task_alignment", "研究任务", task),
        ("dataset_and_metric", "数据集与指标", dataset_metric(target, other)),
        ("compute_and_protocol", "算力与实验协议", protocol(target, other)),
    ]
    if citation:
        pairs.append(("substantive_relevance", "引用实质关联", substantive_relevance(target, other)))
    dims = [ComparabilityDimension(dimension=key, label=label, status=status, summary=summary)
            for key, label, (status, summary) in pairs]
    a, b = terms(target.tasks), terms(other.tasks)
    if a & b:
        score = len(a & b) / max(1, len(a | b))
    elif task[0] == "comparable":
        score = 0.85
    elif task[0] == "partially_comparable":
        score = 0.5
    else:
        score = 0.0
    for match in matches:
        dimension = next((d for d in dims if d.dimension == match.dimension), None)
        if dimension is None:
            continue
        if dimension.dimension in {"compute_and_protocol", "dataset_and_metric"} and dimension.status == "incomparable":
            continue
        dimension.status = match.status
        description = {"comparable": "可对应", "partially_comparable": "部分对应", "incomparable": "存在差异"}[match.status]
        dimension.summary = f"两处原文所述{dimension.label}{description}，可通过本项锚点逐一核对。"
        if dimension.dimension == "task_alignment":
            score = {"comparable": 1.0, "partially_comparable": 0.5, "incomparable": 0.0}[match.status]
    relevant = [d.status for d in ([dims[0], dims[-1]] if citation else dims)]
    overall = "partially_comparable"
    if "incomparable" in relevant:
        overall = "incomparable"
    elif all(s == "comparable" for s in relevant):
        overall = "comparable"
    return CandidatePaperComparison(
        paper_id=paper.paper_id, title=paper.title, authors_display=", ".join(paper.authors),
        published_date=paper.published_date, is_prior_to_cutoff=prior,
        citation_count=paper.citation_count, original_rank=1, fairness_reranked_rank=1,
        semantic_task_score=score, overall_comparability=overall, dimensions=dims, url=paper.url,
    )
