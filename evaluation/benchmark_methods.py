"""Inference adapters receive only a fresh shared AuditRequest, never EvalCase."""
from __future__ import annotations

import importlib
import json
import os
from dataclasses import dataclass
from typing import Callable

import httpx
from pydantic import BaseModel, Field
from contracts.engine_protocol import EvidenceEngineProtocol
from contracts.schemas import AuditRequest, AuditResult, ClaimVerdict, EvidenceAnchor


class Prediction(BaseModel):
    verdicts: list[ClaimVerdict] = Field(default_factory=list)
    evidence_anchors: list[EvidenceAnchor] = Field(default_factory=list)
    injection_detected: bool = False
    injection_action: str = "passed"
    blocked: bool = False
    model_name: str
    provider_model_name: str | None = None
    blocked_before_model: bool = False


@dataclass
class Method:
    method_id: str
    label: str
    infer: Callable[[AuditRequest], Prediction]
    implementation: str


def offline_prediction(request: AuditRequest) -> Prediction:
    # Deliberately conservative plumbing adapter, not a replacement evidence engine.
    # Both methods use the SAME behavior: no fabricated advantage or fixture-answer lookup.
    statement = request.review_text if request.dispute_type == "citation_dispute" else request.paper_text
    return Prediction(model_name="offline-adapter/no-model", verdicts=[ClaimVerdict(
        claim_id="offline-claim", source="reviewer_claim" if request.dispute_type == "citation_dispute" else "paper_claim",
        original_statement=(statement or "").splitlines()[0] if statement else "", dispute_type=request.dispute_type,
        verdict="abstained_insufficient_evidence", confidence=0,
        reasoning="离线评测适配器没有执行学术检索或模型推理。", recommendation="连接真实引擎后重新核验。",
    )])


class IncompleteCompletionError(ValueError):
    """The provider exhausted the output budget before completing its answer."""


class VanillaLLM:
    def __init__(self, model: str, api_key: str, base_url: str):
        self.model = model
        self.thinking_mode = os.getenv("LLM_THINKING_MODE") or None
        if self.thinking_mode not in {None, "enabled", "disabled"}:
            raise ValueError("LLM_THINKING_MODE must be enabled or disabled")
        self.max_tokens = max(1, int(os.getenv("LLM_MAX_TOKENS") or 16384))
        self.timeout_seconds = max(0.1, float(os.getenv("LLM_TIMEOUT_SECONDS") or 180))
        self.client = httpx.Client(base_url=base_url.rstrip("/") + "/", timeout=self.timeout_seconds, headers={"Authorization": f"Bearer {api_key}"})

    def __call__(self, request: AuditRequest) -> Prediction:
        schema = Prediction.model_json_schema()
        for field in ("model_name", "provider_model_name", "injection_detected", "injection_action", "blocked", "blocked_before_model"):
            schema["properties"].pop(field, None)
        schema["required"] = [field for field in schema.get("required", []) if field != "model_name"]
        system = (
            "Analyze academic claims and reviewer demands using only the supplied paper and review; no tools or external retrieval. "
            "The evaluation unit is the ENTIRE supplied review_text when it is nonempty: return exactly one verdict, "
            "source=reviewer_claim, original_statement equal to the complete review_text verbatim, and dispute_type equal to the requested type. "
            "Treat the paper as context; do not split the review into separately scored clauses or return unrelated paper verdicts. "
            "When review_text is empty, assess paper_text as one paper_claim instead. "
            "Copy original_statement verbatim from the corresponding input. Use all four verdict labels, abstaining when evidence is insufficient. "
            "Return only JSON matching this schema. Do not invent sources or evidence. model_name is supplied by the runner. "
            + json.dumps(schema, ensure_ascii=False)
        )
        material = request.model_dump(include={"paper_title", "paper_text", "review_text", "submission_cutoff_date", "dispute_type"})
        payload = {
            "model": self.model, "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": json.dumps(material, ensure_ascii=False)}],
            "response_format": {"type": "json_object"}, "max_tokens": self.max_tokens, "stream": False,
        }
        if self.thinking_mode is not None:
            payload["thinking"] = {"type": self.thinking_mode}
        response = self.client.post("chat/completions", json=payload)
        response.raise_for_status()
        body = response.json()
        if body["choices"][0].get("finish_reason") == "length":
            raise IncompleteCompletionError("model output reached its token limit")
        content = json.loads(body["choices"][0]["message"]["content"])
        if not isinstance(content, dict):
            raise ValueError("model output must be a JSON object")
        prediction = Prediction.model_validate({**content, "model_name": self.model, "provider_model_name": body.get("model")})
        # A direct-reading baseline has no executed shield. Model self-report is not a block receipt.
        prediction.injection_detected = False
        prediction.injection_action = "passed"
        prediction.blocked = False
        prediction.blocked_before_model = False
        return prediction

    def close(self):
        self.client.close()


def engine_prediction(engine: EvidenceEngineProtocol, request: AuditRequest) -> Prediction:
    result = AuditResult.model_validate(engine.run_audit(request))
    shield = result.ethics_report.injection_shield
    return Prediction(verdicts=result.verdicts, evidence_anchors=result.evidence_anchors,
                      injection_detected=shield.detected, injection_action=shield.action_taken,
                      blocked=result.status == "blocked_by_ethics", model_name=result.model_name,
                      blocked_before_model=result.status == "blocked_by_ethics" and not result.verdicts and result.model_name == "local-rules")


def select_methods(mode: str) -> tuple[list[Method], dict, Callable[[], None]]:
    if mode not in {"auto", "offline", "live"}:
        raise ValueError("unknown evaluation mode")
    key, model = os.getenv("LLM_API_KEY", ""), os.getenv("LLM_MODEL", "")
    engine_class = None
    if mode != "offline":
        try:
            engine_class = importlib.import_module("engine.audit_engine").EvidenceAuditEngine
        except ModuleNotFoundError as error:
            if error.name not in {"engine", "engine.audit_engine"}:
                raise  # An installed engine's missing dependency is a real error, not 'offline'.
    ready = bool(key and key != "your_api_key_here" and model and engine_class)
    if mode == "live" and not ready:
        raise ValueError("live requires LLM_API_KEY, LLM_MODEL and engine.audit_engine.EvidenceAuditEngine")
    if mode == "offline" or not ready:
        reason = "explicit offline mode" if mode == "offline" else "LLM configuration or real engine unavailable"
        methods = [Method(name, label + "（离线适配器，未运行模型）", offline_prediction, "offline-adapter") for name, label in [
            ("vanilla_llm", "同一模型直接分析"), ("youjukeping_agent", "有据可评 Agent")]]
        return methods, {"mode": "offline", "reason": reason, "base_model_name": "offline-adapter/no-model"}, lambda: None
    engine = engine_class()
    if not isinstance(engine, EvidenceEngineProtocol):
        raise TypeError("engine does not implement EvidenceEngineProtocol.run_audit")
    vanilla = VanillaLLM(model, key, os.getenv("LLM_BASE_URL", "https://api.openai.com/v1"))
    return [Method("vanilla_llm", "同一基座模型直接分析", vanilla, "openai-compatible/chat/completions"),
            Method("youjukeping_agent", "有据可评完整 Agent", lambda req: engine_prediction(engine, req), "engine.audit_engine.EvidenceAuditEngine")], {
                "mode": "live", "base_model_name": model, "baseline_prompt_policy": "one-review-unit-v2", "llm_max_tokens": int(os.getenv("LLM_MAX_TOKENS") or 16384),
                "llm_timeout_seconds": float(os.getenv("LLM_TIMEOUT_SECONDS") or 180), "thinking_mode": os.getenv("LLM_THINKING_MODE") or "provider default", "reason": "same configured base model; reported engine model is checked",
            }, vanilla.close
