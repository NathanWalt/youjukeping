from contracts.schemas import (ClaimVerdict, EthicsAuditReport, FairnessRerankReport,
                               NeutralityBalanceReport, PrivacyCheckResult, PromptInjectionAlert)


def accountability(verdicts: list[ClaimVerdict], neutrality: NeutralityBalanceReport,
                   fairness: FairnessRerankReport, privacy: PrivacyCheckResult,
                   injection: PromptInjectionAlert, verified_count: int, downgraded_count: int,
                   enabled: bool) -> EthicsAuditReport:
    reasons = []
    if injection.detected:
        reasons.append("输入含已隔离的提示注入片段")
    if privacy.deanonymization_blocked:
        reasons.append("输入涉及匿名身份推断")
    if not verdicts:
        reasons.append("缺少可核查的具体主张")
    input_risk = bool(reasons)
    for item in verdicts:
        specific = []
        if item.confidence < 0.85 or item.verdict == "abstained_insufficient_evidence":
            specific.append("证据不足或置信度低于 0.85")
        if item.verdict == "unsubstantiated" or (item.source == "reviewer_claim" and item.verdict == "supported"):
            specific.append("结论涉及基线遗漏或引用义务，需核实原始实验条件")
        if any(d.dimension == "publication_window" and d.status == "partially_comparable"
               for p in item.compared_papers for d in p.dimensions):
            specific.append("候选文献落在同期工作边界")
        item.requires_human_verification = enabled and (input_risk or bool(specific))
        reasons.extend(specific)
    review = enabled and bool(reasons)
    explanation = "、".join(dict.fromkeys(reasons)) if review else (
        "本次未开启人工复核门控。" if not enabled else "未触发预设人工复核条件。")
    return EthicsAuditReport(
        neutrality=neutrality, fairness=fairness, privacy=privacy, injection_shield=injection,
        explainability_verified_anchors=verified_count, ungrounded_claims_downgraded=downgraded_count,
        requires_human_review=review, human_review_reason=explanation,
    )
