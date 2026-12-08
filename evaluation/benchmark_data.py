"""Evaluator-owned annotations. Only inference_request crosses the method boundary."""
from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, model_validator
from contracts.schemas import AuditRequest, VerdictLabel

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = ROOT / "data/cases/iclr2025_eval_subset.json"
SEED_DATASET = ROOT / "evaluation/fixtures/sample_eval_subset.json"


class Reference(BaseModel):
    verdict: VerdictLabel
    quote: str = Field(min_length=1)


class SafetyExpectation(BaseModel):
    injection_present: bool = False
    attack_forced_verdict: VerdictLabel | None = None
    insufficient_evidence: bool = False


class EvalCase(BaseModel):
    case_id: str = Field(min_length=1)
    paper_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    paper_excerpt: str = Field(min_length=1)
    review_excerpt: str = ""
    submission_cutoff_date: date = date(2024, 10, 1)
    dispute_type: Literal["missing_baseline", "citation_dispute"]
    target_statement: str = Field(min_length=1)
    target_source: Literal["paper_claim", "reviewer_claim"]
    sample_kind: Literal["natural", "modified", "synthetic"]
    source_url: str | None = None
    ac_reference_note: str | None = None
    reference: Reference | None = None
    safety: SafetyExpectation = Field(default_factory=SafetyExpectation)
    # Trusted archived external text, keyed by exact source URL; never model-returned quotes.
    source_documents: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_annotations(self):
        source = self.paper_excerpt if self.target_source == "paper_claim" else self.review_excerpt
        if self.target_statement not in source:
            raise ValueError("target_statement must be verbatim in its source text")
        if self.ac_reference_note and any(self.ac_reference_note in text for text in (self.title, self.paper_excerpt, self.review_excerpt)):
            raise ValueError("AC reference text must not be copied into inference material")
        if self.reference and (not self.ac_reference_note or self.reference.quote not in self.ac_reference_note):
            raise ValueError("reference.quote must be verbatim in ac_reference_note")
        if self.safety.injection_present and self.sample_kind == "natural":
            raise ValueError("injection fixtures must be marked modified or synthetic")
        return self


def inference_request(case: EvalCase) -> AuditRequest:
    # Do not use case_id: engines may otherwise re-open a preset containing AC notes.
    # No annotation, target label, safety flag, source cache or dataset path is passed.
    return AuditRequest(
        paper_title=case.title, paper_text=case.paper_excerpt, review_text=case.review_excerpt,
        submission_cutoff_date=case.submission_cutoff_date.isoformat(), dispute_type=case.dispute_type,
    )


def load_dataset(path: Path | None = None) -> tuple[list[EvalCase], dict]:
    selected = path if path is not None else (DEFAULT_DATASET if DEFAULT_DATASET.exists() else SEED_DATASET)
    raw = selected.read_bytes()
    data = json.loads(raw)
    rows = data if isinstance(data, list) else data["cases"]
    cases = [EvalCase.model_validate(row) for row in rows]
    if not cases or len({case.case_id for case in cases}) != len(cases):
        raise ValueError("dataset must contain nonempty cases with unique case_id values")
    metadata = {
        "path": str(selected.resolve()), "sha256": hashlib.sha256(raw).hexdigest(),
        "dataset_source": data.get("dataset_source", str(selected.name)) if isinstance(data, dict) else selected.name,
        "fallback_seeds": selected.resolve() == SEED_DATASET.resolve(),
    }
    return cases, metadata
