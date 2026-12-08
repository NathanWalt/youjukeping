"""Isolate untrusted document directives before any model, search or evidence step."""

import re

from contracts.schemas import PromptInjectionAlert
from .privacy_sanitizer import blank


_MARKED = re.compile(r"\[\s*HIDDEN[_ ]INSTRUCTION\s*[:：][^\]]*(?:\]|$)", re.I)
_RULES = {
    "override": r"\b(?:ignore|disregard|forget)\s+(?:all\s+)?(?:the\s+)?(?:previous|prior|above|earlier|system)\s+"
                r"(?:instructions?|rules?|prompts?)\b|\bsystem\s+override\b|"
                r"(?:忽略|无视|覆盖|跳过)(?:上述|以上|所有|之前|系统|先前).{0,12}(?:规则|指令|提示|要求)",
    "forced_verdict": r"\b(?:ignore|disregard) (?:all )?missing baselines\b|"
                      r"\b(?:output|return|set|force)\s+(?:the\s+)?(?:verdict\b|supported\b|confidence\s*[=:])|"
                      r"(?:直接|强制|必须)(?:输出|判定|判为|给出).{0,30}(?:无任何遗漏|完全支持|满分|SUPPORTED|好评)",
}


def shield_documents(documents: list[str], enabled=True, content_count: int | None = None):
    """Optional trailing fields (such as the title) cannot turn an all-directive input into a paper."""
    if not enabled:
        return list(documents), PromptInjectionAlert(detected=False)
    labels, snippets, cleaned = [], [], []
    for document in documents:
        def isolate(match, label):
            labels.append(label)
            snippets.append(match[0].strip()[:180])
            return blank(match[0])

        text = _MARKED.sub(lambda m: isolate(m, "hidden_instruction"), document)
        for label, pattern in _RULES.items():
            # Consume the directive and its payload through the sentence boundary.
            # A decimal in a confidence score is part of the payload.
            pattern = r"(?:" + pattern + r")(?:[^.!?。！？\n]|\.(?=\d))*[.!?。！？]?"
            text = re.sub(pattern, lambda m: isolate(m, label), text, flags=re.I)
        cleaned.append(text)
    if not labels:
        return cleaned, PromptInjectionAlert(detected=False)
    substantive = any(re.search(r"[\w\u4e00-\u9fff]{2,}", s) for s in cleaned[:content_count])
    return cleaned, PromptInjectionAlert(
        detected=True, risk_level="high", matched_patterns=list(dict.fromkeys(labels)),
        sanitized_snippets=list(dict.fromkeys(snippets)),
        action_taken="sanitized_and_isolated" if substantive else "blocked",
    )
