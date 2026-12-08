"""Curated public demo cases and AC benchmark summary endpoints."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import anyio
from fastapi import APIRouter, HTTPException, Request

from contracts.schemas import (
    BenchmarkConditionMeta,
    BenchmarkMethodMetrics,
    BenchmarkSummary,
    PresetCaseDetail,
    PresetCaseSummary,
)
from backend.app.config import BackendConfig, ROOT
from backend.app.services.case_catalog import (
    CaseCatalogError,
    list_preset_case_summaries,
    resolve_preset_case,
)

router = APIRouter(prefix="/api/v1", tags=["cases-and-evaluation"])


def _build_unrun_benchmark_placeholder(runner_exists: bool) -> BenchmarkSummary:
    if runner_exists:
        note = (
            "【尚未生成评测结果】当前未检测到 evaluation/results/benchmark_summary.json；"
            "各项指标均如实置为 0.0 占位，可运行 `make eval` 生成实测结果。"
        )
    else:
        note = (
            "【尚未生成评测结果】当前分支尚未合入评测运行器或未生成 "
            "evaluation/results/benchmark_summary.json；各项指标均如实置为 0.0 占位。"
        )

    return BenchmarkSummary(
        conditions=BenchmarkConditionMeta(
            dataset_source="ICLR 2025 OpenReview Public Submissions & Official Reviews (Pending Run)",
            evaluated_papers_count=0,
            evaluated_disputes_count=0,
            excluded_ambiguous_count=0,
            base_model_name="pending-evaluation-run",
            ac_input_leakage_check="AC Meta-review 严格隔离于被测系统输入之外（当前尚未写入实测结果文件）",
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
        limitations_note=note,
    )


def _load_eval_summary(summary_path: Path) -> BenchmarkSummary:
    runner_exists = (ROOT / "evaluation" / "run_ac_benchmark.py").is_file()
    if not summary_path.is_file():
        return _build_unrun_benchmark_placeholder(runner_exists=runner_exists)
    try:
        return BenchmarkSummary.model_validate_json(
            summary_path.read_text(encoding="utf-8")
        )
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="评测结果文件格式校验失败，请检查 evaluation/results/benchmark_summary.json。",
        ) from exc


@router.get("/cases", response_model=list[PresetCaseSummary])
async def list_preset_cases(request: Request) -> list[PresetCaseSummary]:
    cfg: BackendConfig = request.app.state.config
    return await anyio.to_thread.run_sync(
        lambda: list_preset_case_summaries(cfg.cases_dir)
    )


@router.get("/cases/{case_id}", response_model=PresetCaseDetail)
async def get_preset_case_detail(case_id: str, request: Request) -> PresetCaseDetail:
    cfg: BackendConfig = request.app.state.config
    try:
        resolved = await anyio.to_thread.run_sync(
            lambda: resolve_preset_case(cfg.cases_dir, case_id)
        )
        return resolved.detail.model_copy(update={"ac_reference_note": None})
    except CaseCatalogError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@router.get("/eval/summary", response_model=BenchmarkSummary)
async def get_evaluation_summary(request: Request) -> BenchmarkSummary:
    cfg: BackendConfig = request.app.state.config
    return await anyio.to_thread.run_sync(
        lambda: _load_eval_summary(cfg.eval_summary_path)
    )
