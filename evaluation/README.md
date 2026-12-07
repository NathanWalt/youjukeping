# AC Reference Evaluation (`evaluation/`)

Automated evaluation pipeline comparing:
1. **Vanilla LLM Baseline** (same base LLM analyzing paper + review directly without external retrieval or ethics guardrails)
2. **YouJuKePing Full Agent** (complete retrieval, temporal/comparability check, and 6-dimension ethics pipeline)

Evaluated against explicit AC Meta-review judgments on public ICLR 2025 cases (AC notes never enter the evaluated systems). Outputs `evaluation/results/benchmark_summary.json` conforming to `contracts.schemas.BenchmarkSummary` with full test condition and metric disclosures.
