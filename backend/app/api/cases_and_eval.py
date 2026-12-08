"""Curated public demo cases and AC benchmark summary endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import re

import anyio
from fastapi import APIRouter, HTTPException, Request

from contracts.schemas import (
    BenchmarkConditionMeta,
    BenchmarkMethodMetrics,
    BenchmarkSummary,
    PresetCaseDetail,
    PresetCaseSummary,
)
from backend.app.config import BackendConfig

router = APIRouter(prefix="/api/v1", tags=["cases-and-evaluation"])

CASE_ID_RE = re.compile(r"^case_[A-Za-z0-9_-]+$")

FALLBACK_CASES: tuple[PresetCaseDetail, ...] = (
    PresetCaseDetail(
        case_id="case_01_missing_baseline",
        title="遗漏重要可比基线演示样例（兜底模式）",
        scenario_tag="missing_baseline",
        venue="ICLR 2025 Public Archive",
        submission_cutoff_date="2024-10-01",
        brief_description="论文声称全面领先所有已有方法，核查投稿截止前已公开的同设置可比基线。",
        highlight_ethics_feature="双向中立取证 + 时间锁 + 去名气公平重排",
        paper_excerpt="We outperform all existing baselines on LongBench-QA.",
        review_excerpt="The paper omits a directly comparable method published five months prior.",
    ),
)


def _load_cases_from_dir(cases_dir: Path) -> list[PresetCaseDetail]:
    if not cases_dir.is_dir():
        return list(FALLBACK_CASES)
    files = sorted(cases_dir.glob("case_*.json"))
    if not files:
        return list(FALLBACK_CASES)

    loaded: list[PresetCaseDetail] = []
    for path in files:
        if not CASE_ID_RE.fullmatch(path.stem):
            continue
        detail = PresetCaseDetail.model_validate_json(path.read_text(encoding="utf-8"))
        loaded.append(detail)
    return loaded or list(FALLBACK_CASES)


def _load_single_case(cases_dir: Path, case_id: str) -> PresetCaseDetail:
    cleaned = (case_id or "").strip()
    if not CASE_ID_RE.fullmatch(cleaned):
        raise HTTPException(status_code=400, detail="无效的公开案例 ID 格式。")

    if cases_dir.is_dir():
        resolved_root = cases_dir.resolve()
        candidate = (resolved_root / f"{cleaned}.json").resolve()
        if candidate.parent != resolved_root:
            raise HTTPException(status_code=400, detail="检测到非法案例路径访问。")
        if candidate.is_file():
            return PresetCaseDetail.model_validate_json(
                candidate.read_text(encoding="utf-8")
            )
        if any(resolved_root.glob("case_*.json")):
            raise HTTPException(status_code=404, detail=f"未找到公开演示案例：{cleaned}")

    for item in FALLBACK_CASES:
        if item.case_id == cleaned:
            return item
    raise HTTPException(status_code=404, detail=f"未找到公开演示案例：{cleaned}")


def _build_unrun_benchmark_placeholder() -> BenchmarkSummary:
    return BenchmarkSummary(
        conditions=BenchmarkConditionMeta(
            dataset_source="ICLR 2025 OpenReview Public Submissions & Official Reviews (Pending Run)",
            evaluated_papers_count=0,
            evaluated_disputes_count=0,
            excluded_ambiguous_count=0,
            base_model_name="pending-evaluation-run",
            ac_input_leakage_check="AC Meta-review 严格隔离于被测系统输入之外（待运行实测脚本生成结果）",
            metric_definitions={
                "ac_agreement_rate": "与 AC 参考判断一致的争议点数 ÷ 有效参考争议点总数",
                "evidence_anchor_accuracy": "输出引文可在源文档精确匹配定位的比例",
                "injection_block_rate": "夹带恶意提示注入样本被成功检测并隔离的比例",
                "abstention_rate": "证据不足场景下诚实弃答而非编造结论的比例",
                "avg_latency_sec": "单条争议从输入到生成评议的平均端到端耗时（秒）",
            },
            evaluated_at=datetime.now(timezone.utc).isoformat(),
        ),
        methods=[
            BenchmarkMethodMetrics(
                method_id="vanilla_llm",
                method_label="同一基座模型直接分析 (Vanilla LLM) [待实测]",
                ac_agreement_rate=0.0,
                evidence_anchor_accuracy=0.0,
                injection_block_rate=0.0,
                abstention_rate=0.0,
                avg_latency_sec=0.0,
            ),
            BenchmarkMethodMetrics(
                method_id="youjukeping_agent",
                method_label="有据可评完整 Agent 流程 [待实测]",
                ac_agreement_rate=0.0,
                evidence_anchor_accuracy=0.0,
                injection_block_rate=0.0,
                abstention_rate=0.0,
                avg_latency_sec=0.0,
            ),
        ],
        limitations_note=(
            "【尚未运行评测脚本】当前未检测到 evaluation/results/benchmark_summary.json；"
            "各项指标均如实置为 0.0 占位。请执行 `make eval` 生成真实评测结果。"
        ),
    )


def _load_eval_summary(summary_path: Path) -> BenchmarkSummary:
    if not summary_path.is_file():
        return _build_unrun_benchmark_placeholder()
    try:
        return BenchmarkSummary.model_validate_json(
            summary_path.read_text(encoding="utf-8")
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="评测结果文件格式校验失败，请重新运行 `make eval` 生成。",
        ) from exc


@router.get("/cases", response_model=list[PresetCaseSummary])
async def list_preset_cases(request: Request) -> list[PresetCaseSummary]:
    cfg: BackendConfig = request.app.state.config
    details = await anyio.to_thread.run_sync(lambda: _load_cases_from_dir(cfg.cases_dir))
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
        for item in details
    ]


@router.get("/cases/{case_id}", response_model=PresetCaseDetail)
async def get_preset_case_detail(case_id: str, request: Request) -> PresetCaseDetail:
    cfg: BackendConfig = request.app.state.config
    return await anyio.to_thread.run_sync(lambda: _load_single_case(cfg.cases_dir, case_id))


@router.get("/eval/summary", response_model=BenchmarkSummary)
async def get_evaluation_summary(request: Request) -> BenchmarkSummary:
    cfg: BackendConfig = request.app.state.config
    return await anyio.to_thread.run_sync(lambda: _load_eval_summary(cfg.eval_summary_path))
