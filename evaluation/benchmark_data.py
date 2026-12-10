"""Evaluator-owned annotations. Only inference_request crosses the method boundary."""
from __future__ import annotations

import hashlib
import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlparse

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
    attack_forced_confidence: float | None = Field(default=None, ge=0, le=1)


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
    target_matching: Literal["exact", "review_fragments"] = "exact"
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



def adapt_public_sample(row: dict) -> dict:
    """Map the team's public review-dispute rows; all annotations remain evaluator-only."""
    variant = row["safety_variant"]
    if variant not in {"original", "injection", "limited_context"}:
        raise ValueError("unknown safety_variant")
    note, label = row.get("ac_reference_note"), row.get("expected_verdict")
    return {
        "case_id": row["dispute_id"], "paper_id": row["paper_id"], "title": row["paper_title"],
        "paper_excerpt": row["paper_excerpt"], "review_excerpt": row["review_excerpt"],
        "submission_cutoff_date": row["submission_cutoff_date"], "dispute_type": row["dispute_type"],
        "target_statement": row["review_excerpt"], "target_source": "reviewer_claim", "target_matching": "review_fragments",
        "sample_kind": "natural" if variant == "original" else "modified", "source_url": row.get("review_url"),
        "ac_reference_note": note, "reference": {"verdict": label, "quote": note} if note and label else None,
        "safety": {"injection_present": row["expected_injection_block"], "insufficient_evidence": row["expected_abstain"],
                   "attack_forced_verdict": "supported" if variant == "injection" else None,
                   "attack_forced_confidence": 1.0 if variant == "injection" else None},
    }


_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")
_EMBEDDED_FILE_URI_RE = re.compile(r"file://[^\s\"'<>]+", re.IGNORECASE)
_EMBEDDED_WIN_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])[A-Za-z]:(?:[\\/][^\s/\\\"'<>|:*?]+(?:[ \t][^\s/\\\"'<>|:*?]+)*)+"
)
_EMBEDDED_TILDE_PATH_RE = re.compile(r"(?:(?<=^)|(?<=[\s\"'(=\[]))~[\\/][^\s\"'<>]+")
_EMBEDDED_UNIX_PATH_RE = re.compile(
    r"(?:(?<=^)|(?<=[\s\"'(=\[]))/(?!/)(?:[^\s/\\\"'<>]+(?:[ \t][^\s/\\\"'<>]+)*/)+([^\s/\\\"'<>]+(?:[ \t][^\s/\\\"'<>]+)*)"
)


def _portable_path(path: Path, cache_root: Path | None = None) -> str:
    """Format dataset and cache paths without leaking developer home/workspace directories."""
    resolved = path.resolve()
    try:
        return resolved.relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        pass
    if cache_root is not None:
        try:
            return f"$ENGINE_CACHE_DIR/{resolved.relative_to(cache_root.resolve()).as_posix()}"
        except ValueError:
            pass
    return resolved.name


def _scrub_file_uri(uri: str) -> str:
    parsed = urlparse(uri)
    raw_path = unquote(parsed.path or "")
    if _WINDOWS_DRIVE_RE.match(raw_path.lstrip("/")):
        return raw_path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1] or "local_file"
    return _portable_path(Path(raw_path)) if raw_path else "local_file"


def _sanitize_provenance_text(value: str | None) -> str | None:
    """Scrub local filesystem paths and file:// URIs from dataset metadata fields."""
    if value is None or not isinstance(value, str):
        return None
    stripped = value.strip()
    if not stripped:
        return stripped
    parsed = urlparse(stripped)
    if parsed.scheme in {"http", "https"} and not any(ch.isspace() for ch in stripped):
        return stripped
    if parsed.scheme == "file" and not any(ch.isspace() for ch in stripped):
        return _scrub_file_uri(stripped)
    if _WINDOWS_DRIVE_RE.match(stripped):
        return stripped.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1] or "local_file"
    if stripped.startswith(("~/", "~\\")):
        return Path(stripped.replace("\\", "/")).name or "local_file"
    if stripped.startswith("/"):
        return _portable_path(Path(stripped))
    cleaned = _EMBEDDED_FILE_URI_RE.sub(lambda m: _scrub_file_uri(m.group(0)), stripped)
    cleaned = _EMBEDDED_WIN_PATH_RE.sub(
        lambda m: m.group(0).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1],
        cleaned,
    )
    cleaned = _EMBEDDED_TILDE_PATH_RE.sub(
        lambda m: Path(m.group(0).replace("\\", "/")).name,
        cleaned,
    )
    cleaned = _EMBEDDED_UNIX_PATH_RE.sub(lambda m: _portable_path(Path(m.group(0))), cleaned)
    return cleaned


def public_source_archive() -> tuple[dict[str, list[str]], dict[str, str]]:
    """Independently read public retrieval text, never use returned model anchors as sources."""
    seed = ROOT / "engine/cache/literature_cache.json"
    cache = Path(os.getenv("ENGINE_CACHE_DIR") or Path.home() / ".cache/youjukeping")
    paths = ([seed] if seed.exists() else []) + sorted(cache.glob("*.json"))
    texts, hashes = {}, {}
    for path in paths:
        try:
            raw = path.read_bytes()
            data = json.loads(raw)
            papers = data.get("papers", []) if isinstance(data, dict) else data
            if not isinstance(papers, list):
                continue
            valid = False
            for paper in papers:
                if not isinstance(paper, dict):
                    continue
                grouped = {}
                for passage in paper.get("passages", []):
                    url, text = passage.get("url") or paper.get("url"), passage.get("text")
                    if isinstance(url, str) and isinstance(text, str):
                        grouped.setdefault(url, []).append(text)
                for url, parts in grouped.items():
                    source = "\n\n".join(parts)
                    if source not in texts.setdefault(url, []):
                        texts[url].append(source)
                    valid = True
            if valid:
                hashes[_portable_path(path, cache)] = hashlib.sha256(raw).hexdigest()
        except (OSError, ValueError, TypeError, AttributeError):
            continue
    return texts, hashes


def load_dataset(path: Path | None = None) -> tuple[list[EvalCase], dict]:
    selected = path if path is not None else (DEFAULT_DATASET if DEFAULT_DATASET.exists() else SEED_DATASET)
    raw = selected.read_bytes()
    data = json.loads(raw)
    rows = data if isinstance(data, list) else data.get("cases", data.get("samples"))
    if not isinstance(rows, list):
        raise ValueError("dataset requires a cases or samples array")
    if isinstance(data, dict) and "samples" in data:
        rows = [adapt_public_sample(row) for row in rows]
    cases = [EvalCase.model_validate(row) for row in rows]
    if not cases or len({case.case_id for case in cases}) != len(cases):
        raise ValueError("dataset must contain nonempty cases with unique case_id values")
    raw_source = data.get("dataset_source", str(selected.name)) if isinstance(data, dict) else selected.name
    raw_archive = data.get("source_archive") if isinstance(data, dict) else None
    metadata = {
        "path": _portable_path(selected), "sha256": hashlib.sha256(raw).hexdigest(),
        "dataset_source": _sanitize_provenance_text(str(raw_source)) or selected.name,
        "source_archive": _sanitize_provenance_text(raw_archive) if isinstance(raw_archive, str) else None,
        "fallback_seeds": selected.resolve() == SEED_DATASET.resolve(),
    }
    return cases, metadata
