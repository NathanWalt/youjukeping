from datetime import date
from math import log1p

from contracts.schemas import CandidatePaperComparison, FairnessRerankReport


def content_score(paper: CandidatePaperComparison) -> float:
    weights = {"comparable": 1, "partially_comparable": 0.5, "insufficient_info": 0.15, "incomparable": 0}
    conditions = sum(weights[d.status] for d in paper.dimensions) / max(1, len(paper.dimensions))
    return (0.4 * paper.semantic_task_score + 0.4 * conditions
            + 0.2 * weights[paper.overall_comparability])


def rerank(papers: list[CandidatePaperComparison], enabled: bool, cutoff: str):
    original = sorted((p.model_copy(deep=True) for p in papers),
                      key=lambda p: (-(log1p(p.citation_count or 0) + content_score(p)), p.paper_id))
    for rank, paper in enumerate(original, 1):
        paper.original_rank = paper.fairness_reranked_rank = rank
    ranked = sorted(original, key=lambda p: (-content_score(p), p.paper_id)) if enabled else original
    for rank, paper in enumerate(ranked, 1):
        if enabled:
            paper.authors_display = "已隐藏作者署名"
            paper.fairness_reranked_rank = rank
    promoted = changes = 0
    deadline = date.fromisoformat(cutoff)
    for rank, paper in enumerate(ranked, 1):
        changes += rank != paper.original_rank
        if rank < paper.original_rank:
            age = (deadline - date.fromisoformat(paper.published_date)).days if paper.published_date else None
            overtaken = [p for p in original if p.original_rank < paper.original_rank and
                         p.fairness_reranked_rank > rank]
            relatively_low = paper.citation_count is not None and any(
                (p.citation_count or 0) > paper.citation_count for p in overtaken)
            promoted += relatively_low or (age is not None and 0 <= age <= 365)
    return ranked, FairnessRerankReport(
        applied=enabled, rank_changes_count=changes, promoted_new_or_low_citation_count=promoted,
        explanation="按任务与实验条件排序，同分按文献标识排序；新近指截稿前一年。"
                    if enabled else "默认排序综合内容匹配度与引用量的对数权重。",
    )
