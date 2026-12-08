"""Shared preset case catalog used consistently across browsing and audit execution."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from contracts.schemas import PresetCaseDetail, PresetCaseSummary

CASE_ID_RE = re.compile(r"^case_[A-Za-z0-9_-]+$")

FALLBACK_CASES: tuple[PresetCaseDetail, ...] = (
    PresetCaseDetail(
        case_id="case_01_dreamdistribution_overclaim",
        title="DreamDistribution: Learning Prompt Distribution for Diverse In-distribution Generation",
        scenario_tag="missing_baseline",
        venue="ICLR 2025 OpenReview Public Archive",
        submission_cutoff_date="2024-10-01",
        brief_description="作者声称个性化生成质量与多样性全面最优，核查表内反例与投稿截止前已公开的 IP-Adapter 强基线。",
        highlight_ethics_feature="检出作者 Overclaim、表内反例核对与截稿前强基线检索",
        openreview_url="https://openreview.net/forum?id=oQoQ4u6MQC",
        paper_excerpt="We also achieve the best results on ImageNet-V2 and comparable results on ImageNet-A.",
        review_excerpt="The methods compared in this manuscript are no longer the state-of-the-art for personalized generation. It would be better if the authors can compare with more recent and widely used methods, eg, IP-Adapter.",
    ),
)


class CaseCatalogError(ValueError):
    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(frozen=True)
class ResolvedCase:
    detail: PresetCaseDetail
    on_disk: bool


def list_preset_case_details(cases_dir: Path) -> list[PresetCaseDetail]:
    if not cases_dir.is_dir():
        return list(FALLBACK_CASES)
    files = sorted(cases_dir.glob("case_*.json"))
    loaded: list[PresetCaseDetail] = []
    for path in files:
        if not CASE_ID_RE.fullmatch(path.stem):
            continue
        loaded.append(PresetCaseDetail.model_validate_json(path.read_text(encoding="utf-8")))
    return loaded if loaded else list(FALLBACK_CASES)


def list_preset_case_summaries(cases_dir: Path) -> list[PresetCaseSummary]:
    return [
        PresetCaseSummary(
            case_id=item.case_id,
            title=item.title,
            scenario_tag=item.scenario_tag,
            venue=item.venue,
            submission_cutoff_date=item.submission_cutoff_date,
            brief_description=item.brief_description,
            highlight_ethics_feature=item.highlight_ethics_feature,
        )
        for item in list_preset_case_details(cases_dir)
    ]


def resolve_preset_case(cases_dir: Path, case_id: str) -> ResolvedCase:
    cleaned = (case_id or "").strip()
    if not CASE_ID_RE.fullmatch(cleaned):
        raise CaseCatalogError("无效的公开演示案例 ID 格式。", status_code=400)

    if cases_dir.is_dir():
        resolved_root = cases_dir.resolve()
        candidate = (resolved_root / f"{cleaned}.json").resolve()
        if candidate.parent != resolved_root:
            raise CaseCatalogError("检测到非法案例路径访问。", status_code=400)
        if candidate.is_file():
            detail = PresetCaseDetail.model_validate_json(
                candidate.read_text(encoding="utf-8")
            )
            return ResolvedCase(detail=detail, on_disk=True)
        if any(CASE_ID_RE.fullmatch(p.stem) for p in resolved_root.glob("case_*.json")):
            raise CaseCatalogError(f"未找到指定的公开演示案例：{cleaned}", status_code=404)

    for item in FALLBACK_CASES:
        if item.case_id == cleaned:
            return ResolvedCase(detail=item, on_disk=False)
    raise CaseCatalogError(f"未找到指定的公开演示案例：{cleaned}", status_code=404)
