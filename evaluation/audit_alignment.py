"""Audit saved predictions offline; never rerun models or overwrite benchmark metrics."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from contracts.schemas import ClaimVerdict
from evaluation.alignment import ALIGNMENT_POLICY, align_target
from evaluation.benchmark_data import ROOT, load_dataset, inference_request
from evaluation.benchmark_methods import Prediction
from evaluation.run_ac_benchmark import write_json

REVIEW_FILE = ROOT / "evaluation/fixtures/alignment_review.json"


def audit_saved_results(details_path: Path, dataset_path: Path | None = None,
                        review_path: Path = REVIEW_FILE) -> dict:
    raw = details_path.read_bytes()
    details = json.loads(raw)
    cases, metadata = load_dataset(dataset_path)
    if details.get("dataset", {}).get("sha256") != metadata["sha256"]:
        raise ValueError("saved results and dataset SHA-256 differ; cannot verify target identity")
    by_id = {case.case_id: case for case in cases}
    review = json.loads(review_path.read_text()) if review_path.exists() else {"findings": []}
    if review.get("dataset_sha256") not in {None, metadata["sha256"]}:
        raise ValueError("manual review and dataset SHA-256 differ")
    findings = {item["case_id"]: item for item in review["findings"]}
    if len(findings) != len(review["findings"]):
        raise ValueError("duplicate case IDs in manual review")
    for case_id, finding in findings.items():
        case = by_id[case_id]
        if finding["original_expected_verdict"] != (case.reference.verdict if case.reference else None):
            raise ValueError("manual review changed the archived reference label")
        if finding["target_excerpt"] not in case.target_statement or finding["reference_excerpt"] not in (case.ac_reference_note or ""):
            raise ValueError("review finding quotes do not match archived source")
    methods = {}
    for method_id, saved in details["methods"].items():
        rows, seen = [], set()
        for record in saved["cases"]:
            case_id = record["case_id"]
            if case_id in seen:
                raise ValueError("duplicate case IDs in saved results")
            seen.add(case_id)
            case = by_id[case_id]
            expected_input = hashlib.sha256(inference_request(case).model_dump_json().encode()).hexdigest()
            if record.get("input_sha256") != expected_input:
                raise ValueError("saved input does not match this case: " + case_id)
            full = record.get("raw_prediction") is not None
            if full:
                claims = Prediction.model_validate(record["raw_prediction"]).verdicts
            else:
                # The old report kept only already-matched claims: absent output cannot be recovered.
                claims = [ClaimVerdict(claim_id=f"legacy-{index}", source=item["source"],
                    original_statement=item["statement"], dispute_type=case.dispute_type,
                    verdict=item["verdict"], confidence=item.get("confidence", 0), reasoning="", recommendation="")
                    for index, item in enumerate(record.get("matched_claims", []))]
            if record.get("error"):
                alignment = {"policy": ALIGNMENT_POLICY, "status": "inference_error", "verdict": None}
            elif not full and not claims:
                alignment = {"policy": ALIGNMENT_POLICY, "status": "legacy_output_unavailable", "verdict": None}
            else:
                alignment = align_target(statement=case.target_statement, source=case.target_source,
                    dispute_type=case.dispute_type, matching=case.target_matching, verdicts=claims).as_dict()
            rows.append({"case_id": case_id, "target": {"statement": case.target_statement,
                    "source": case.target_source, "dispute_type": case.dispute_type},
                "evidence_level": "full_prediction" if full else "legacy_matched_subset",
                "full_output_available": full, "input_hash_verified": True, "original_predicted_verdict": record.get("predicted_verdict"),
                "original_target_missing_or_ambiguous": record.get("target_missing_or_ambiguous"),
                "alignment": alignment, "data_review_finding": findings.get(case_id)})
        methods[method_id] = {"saved_cases": len(rows), "dataset_cases": len(cases), "dataset_complete": len(rows) == len(cases), "counts": dict(Counter(row["alignment"]["status"] for row in rows)), "aligned_verdict_counts": dict(Counter(row["alignment"]["verdict"] for row in rows if row["alignment"]["status"] in {"exact", "complete_fragments"})), "cases": rows}
    return {"audit_type": "offline_alignment_review", "alignment_policy": ALIGNMENT_POLICY,
        "source_alignment_policy": details.get("execution", {}).get("alignment_policy", "unversioned_legacy"),
        "source_details_sha256": hashlib.sha256(raw).hexdigest(), "dataset_sha256": metadata["sha256"],
        "metrics_recomputed": False, "model_calls": 0,
        "limitations": "旧报告只保留已匹配子集，无法恢复未匹配输出、来源标签或判定理由；不把缺失记录当作引擎没有输出。数据口径意见为单次初审，需数据负责人复核；没有修改标签或删除样本。",
        "data_review_findings": review["findings"], "methods": methods}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--details", type=Path, default=ROOT / "evaluation/results/benchmark_details.json")
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "evaluation/results/alignment_audit.json")
    args = parser.parse_args()
    if args.output.resolve() == args.details.resolve() or args.output.resolve().name in {"benchmark_summary.json", "benchmark_details.json"}:
        parser.error("alignment audit must not overwrite the original benchmark reports")
    report = audit_saved_results(args.details, args.dataset)
    write_json(args.output, report)
    for method, item in report["methods"].items():
        print(method, json.dumps(item["counts"], ensure_ascii=False))
    print(f"Data-review findings: {len(report['data_review_findings'])}; model_calls=0; metrics_recomputed=false")
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
