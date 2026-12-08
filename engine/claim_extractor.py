"""Ground paper claims and reviewer requests in separate, verbatim source passages."""

import re
from typing import Literal

from pydantic import BaseModel, Field

from contracts.schemas import DisputeType
from .llm_client import Completion, StructuredClient


class StudyProfile(BaseModel):
    tasks: list[str] = Field(default_factory=list)
    datasets: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)
    protocols: list[str] = Field(default_factory=list)
    methods: list[str] = Field(default_factory=list)
    theories: list[str] = Field(default_factory=list)
    baselines: list[str] = Field(default_factory=list)


class DisputedClaim(BaseModel):
    source: Literal["paper_claim", "reviewer_claim"]
    dispute_type: Literal["missing_baseline", "citation_dispute"]
    quote: str = Field(min_length=1)
    section: str | None = None
    targets: list[str] = Field(default_factory=list, description="Requested work titles or author-year identifiers")
    reason: str = ""


class Extraction(BaseModel):
    profile: StudyProfile
    claims: list[DisputedClaim]


# Terms shared by both languages. Explicitly labelled fields also work for unseen research areas.
TERMS = {
    "tasks": {
        "KV cache compression": r"KV[- ]?(?:cache|缓存)|键值缓存",
        "long-context inference": r"long[- ]context (?:inference|language model)|长上下文推理",
        "instruction following": r"instruction[- ]following|follow (?:human )?instructions|指令遵循",
        "image classification": r"image classification|图像分类",
        "question answering": r"question answering|问答",
        "language modeling": r"language model(?:l)?ing|语言建模",
        "graph classification": r"graph classification|图分类",
        "machine translation": r"machine translation|机器翻译",
        "mathematical reasoning": r"math(?:ematical)? reasoning|数学推理",
        "video generation": r"video generation|视频生成",
    },
    "datasets": {k: rf"(?<![A-Za-z0-9_-]){re.escape(k)}(?![A-Za-z0-9_-])" for k in
                 ("LongBench", "GSM8K", "MATH", "ImageNet", "CIFAR-10", "CIFAR-100",
                  "HotpotQA", "RULER", "WikiText-2", "MMLU", "SQuAD", "HumanEval", "COCO")},
    "metrics": {"F1": r"(?<![A-Za-z])F[- ]?1(?!\d)", "accuracy": r"\baccuracy\b|准确率",
                "perplexity": r"perplexity|困惑度", "ROUGE-L": r"rouge[- ]?l",
                "exact match": r"exact match|精确匹配", "BLEU": r"\bBLEU\b",
                "pass@1": r"pass@1", "human preference": r"human preference|人类偏好"},
    "protocols": {"training-free": r"(?:training|fine[- ]tuning)[- ]free|without (?:any |additional )?(?:(?:re)?training|fine[- ]tuning)|免训练|无需训练|无需微调",
                  "fine-tuning": r"(?<!without )(?<!without any )\bfine[- ]tun(?:e|ed|ing)\b(?![- ]free)|(?<!无需)微调",
                  "zero-shot": r"zero[- ]shot|零样本", "few-shot": r"few[- ]shot|少样本"},
    "methods": {"token eviction": r"token eviction|token 淘汰",
                "reinforcement learning from human feedback": r"reinforcement learning from human feedback|\bRLHF\b|人类反馈强化学习"},
}
LABELS = {"tasks": "research task|task|研究任务|任务", "datasets": "datasets?|数据集",
          "metrics": "metrics?|指标", "protocols": "protocol|实验协议|训练协议",
          "methods": "core method|核心方法", "theories": "theory|理论依据",
          "baselines": "existing baselines|compared baselines|baselines|已比较基线|对比基线"}

SUPERIORITY = re.compile(r"outperform(s|ed)?|state[- ]of[- ]the[- ]art|surpass|superior to|"
                         r"best (?:results|performance)|全面领先|优于|超[过越]|最先进|最佳性能", re.I)
MISSING = re.compile(r"omit|missing|overlook|fail(?:s|ed)? to compare|should (?:also )?compare|"
                      r"compar(?:e|ing) (?:with|against|to)|should be compared|"
                      r"lack.{0,55}(?:baseline|comparison)|comparison (?:with|to)|"
                      r"未(?:与|比较|对比)|遗漏|缺少.{0,16}(?:对比|基线)|应.{0,8}比较", re.I)
CITATION = re.compile(r"\bcit(?:e|ed|ing|ation[s]?)\b|\breferenc(?:e|ing)\b|"
                      r"引用|补引|引述", re.I)
REVIEW_CONCERN = re.compile(r"\b(?:accuracy|latency|generaliz\w*|ablation|performance|evaluat\w*|"
                            r"experiments?|datasets?|benchmarks?|metrics?|results?|novelty|priority|prior art)\b"
                            r"|实验|泛化|消融|评测|性能|指标|创新性|优先权", re.I)
PRIOR_WORK = re.compile(r"\b(?:novelty|priority|prior art)\b|创新性|优先权", re.I)
HEADING = re.compile(r"^\s*(?:#{1,6}\s+.+|(?:Section\s+)?\d+(?:\.\d+)*[ .]+[\w\u4e00-\u9fff -]{2,70}|"
                     r"Abstract|Introduction|Experiments|Results|Conclusion|摘要|实验|结论)\s*$", re.I)


def unique(values):
    return list(dict.fromkeys(v.strip() for v in values if v and v.strip()))


def profile_from_text(text: str) -> StudyProfile:
    fields = {}
    for name, label in LABELS.items():
        values = [term for term, pattern in TERMS.get(name, {}).items() if re.search(pattern, text, re.I)]
        for match in re.finditer(rf"(?:^|[\s。;；])(?:{label})\s*[:：]\s*((?:[^\n.;。；]|\.(?=\d))+)", text, re.I):
            values.extend(re.split(r"\s*(?:[,，、;；]|\band\b|以及)\s*", match[1], flags=re.I))
        if name == "baselines":
            for match in re.finditer(r"(?:we compare (?:against|with)|we use as baselines?)\s+([^.;\n]+)", text, re.I):
                values.extend(re.split(r",| and ", match[1]))
        fields[name] = unique(v for v in values if len(v.strip()) <= 100)
    return StudyProfile(**fields)


def passages(text: str):
    section = None
    for line in text.splitlines():
        if HEADING.fullmatch(line):
            section = line.strip().lstrip("# ")
            continue
        for sentence in re.split(r"(?<=[!?。！？])\s*|(?<=\.)\s+(?=[A-Z\"“\u4e00-\u9fff])", line):
            if sentence.strip():
                yield sentence.strip(), section


def requested_works(sentence: str) -> list[str]:
    titles = []
    for match in re.finditer(r'[“"《]([^”"》\n]{2,200})[”"》]', sentence):
        prefix = sentence[max(0, match.start() - 80):match.start()]
        if re.search(r"cit(?:e|ing)|omits?|compar(?:e|ison)|such as|引用|遗漏|比较|《$", prefix, re.I) or match[0][0] == "《":
            titles.append(match[1])
    titles.extend(m[0] for m in re.finditer(
        r"\b[A-Z][\w'-]+(?: et al\.?,?\s*\(?(?:19|20)\d{2}\)?|,\s*(?:19|20)\d{2}\b)", sentence))
    # Inline numbered bibliographies carry titles; bare [1, 2] markers do not name works.
    titles.extend(m[1].strip() for m in re.finditer(
        r"\[\d+\*?\]\s+([A-Z][^\[\]\n.]{5,180})(?=\.|\s*\[|$)", sentence) if len(m[1].split()) >= 2)
    for m in re.finditer(r"(?i:\bcite|\bomits?|\boverlooks?|compar(?:e|ison) (?:with|to|against)|"
                         r"such as|e\.g\.,?|引用|遗漏(?:了)?)\s+([A-Z][\w-]{1,50})\b", sentence):
        term = m[1]
        if any(c.isupper() or c.isdigit() or c == "-" for c in term[1:]):
            titles.append(term)
    return unique(titles)


def review_units(text: str):
    """Keep rationale and reference continuations with the request, including PDF soft wraps."""
    for paragraph in re.split(r"\r?\n[ \t]*\r?\n", text.strip()):
        for unit in re.split(r"\r?\n(?=[ \t]*(?:[-*+]\s|\d+[.)]\s|(?:please|should|you must)\b|应(?:当|该|引用|比较)))",
                             paragraph, flags=re.I):
            if unit.strip():
                yield unit.strip()


def extract_local(paper: str, review: str, focus: DisputeType) -> Extraction:
    claims = []
    if focus != "citation_dispute":
        for quote, section in passages(paper):
            if SUPERIORITY.search(quote):
                claims.append(DisputedClaim(source="paper_claim", dispute_type="missing_baseline",
                                            quote=quote, section=section))
    if focus == "comprehensive":
        for quote, section in passages(review):
            for kind, pattern in (("citation_dispute", CITATION), ("missing_baseline", MISSING)):
                if pattern.search(quote):
                    claims.append(DisputedClaim(source="reviewer_claim", dispute_type=kind, quote=quote,
                                                section=section, targets=requested_works(quote), reason=quote))
        for unit in review_units(review):
            if REVIEW_CONCERN.search(unit) and not HEADING.fullmatch(unit) and not any(
                    c.source == "reviewer_claim" and c.quote in unit for c in claims):
                kind = "citation_dispute" if PRIOR_WORK.search(unit) else "missing_baseline"
                claims.append(DisputedClaim(source="reviewer_claim", dispute_type=kind, quote=unit,
                                            targets=requested_works(unit), reason=unit))
    else:
        pattern, other = (CITATION, MISSING) if focus == "citation_dispute" else (MISSING, CITATION)
        for quote in review_units(review):
            if (other.search(quote) and not pattern.search(quote)) or not re.search(r"\w{2,}", quote):
                continue
            claims.append(DisputedClaim(source="reviewer_claim", dispute_type=focus, quote=quote,
                                        targets=requested_works(quote), reason=quote))
    return Extraction(profile=profile_from_text(paper), claims=claims)


def extract_claims(paper: str, review: str, focus: DisputeType, client: StructuredClient) -> Completion[Extraction]:
    local = extract_local(paper, review, focus)
    result = client.complete(
        "Extract experimental conditions from the paper only. Quote each disputed statement exactly. "
        "For each reviewer concern keep its rationale, qualifications and references together. Include "
        "factual reports and methodological concerns even when no literature is named. targets are only "
        "specific identifiable works actually requested or disputed, never a generic comparison group, "
        "a dataset, a table number, or a quoted method setting. "
        'Respect the requested dispute_type. Example without evidence: {"profile":{},"claims":[]}.',
        {"dispute_type": focus, "paper": paper[:18000], "review": review[:9000],
         "matched_passages": [c.quote[:600] for c in local.claims[:16]]},
        Extraction, lambda: local,
    )
    if not result.used_model:
        return result
    profile = local.profile.model_copy(deep=True)
    for field in StudyProfile.model_fields:
        grounded = [term for term in getattr(result.value.profile, field)
                    if 1 < len(term) <= 100 and term.casefold() in paper.casefold()]
        setattr(profile, field, unique([*getattr(profile, field), *grounded]))
    claims = {}
    for claim in [*local.claims, *result.value.claims]:
        source = paper if claim.source == "paper_claim" else review
        if focus not in ("comprehensive", claim.dispute_type) or claim.quote not in source:
            continue
        if focus != "comprehensive" and claim.source == "reviewer_claim":
            # Model-extracted subclauses may add named works, but cannot replace the user's review unit.
            unit = next((c for c in local.claims if c.source == claim.source and claim.quote in c.quote), None)
            if unit is None:
                continue
            claim = claim.model_copy(update={"quote": unit.quote, "section": unit.section})
        key = claim.source, claim.dispute_type, claim.quote
        targets = [t for t in claim.targets if t.strip() and t.casefold() in claim.quote.casefold()]
        if key in claims:
            targets = unique([*claims[key].targets, *targets])
        claims[key] = claim.model_copy(update={"targets": targets, "reason": claim.reason if claim.reason in claim.quote else ""})
    return Completion(Extraction(profile=profile, claims=list(claims.values())),
                      True, result.elapsed_ms, result.mode)
