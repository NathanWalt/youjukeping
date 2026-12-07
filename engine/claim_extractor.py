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
    titles = re.findall(r'[“"《]([^”"》\n]{2,200})[”"》]', sentence)
    if not titles:
        match = re.search(r"(?:\bcite\s+|\b(?:omits?|overlooks?)\s+|compar(?:e|ison) (?:with|to)\s+|"
                          r"引用\s*|遗漏(?:了)?\s*)([^.,。；;，]{2,150})", sentence, re.I)
        if match:
            titles = [re.split(r"\s+(?:because|since|which|otherwise|or (?:I|we) will)\b|因为|否则",
                               match[1], flags=re.I)[0].strip(" .:：()")]
        author_year = re.search(r"\b[A-Z][\w'-]+ et al\.?(?:,?\s*\(?((?:19|20)\d{2})\)?)", sentence)
        if author_year:
            titles = [author_year[0].strip()]
    return unique(titles)


def extract_local(paper: str, review: str, focus: DisputeType) -> Extraction:
    claims = []
    if focus != "citation_dispute":
        for quote, section in passages(paper):
            if SUPERIORITY.search(quote):
                claims.append(DisputedClaim(source="paper_claim", dispute_type="missing_baseline",
                                            quote=quote, section=section))
    for quote, section in passages(review):
        for kind, pattern in (("citation_dispute", CITATION), ("missing_baseline", MISSING)):
            if focus in ("comprehensive", kind) and pattern.search(quote):
                claims.append(DisputedClaim(source="reviewer_claim", dispute_type=kind, quote=quote,
                                            section=section, targets=requested_works(quote), reason=quote))
    return Extraction(profile=profile_from_text(paper), claims=claims)


def extract_claims(paper: str, review: str, focus: DisputeType, client: StructuredClient) -> Completion[Extraction]:
    local = extract_local(paper, review, focus)
    result = client.complete(
        "Extract experimental conditions from the paper only. Quote each disputed statement exactly. "
        "For reviewer demands capture named works, author/year keywords and the reviewer's stated reason. "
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
        claim = claim.model_copy(update={
            "targets": [t for t in claim.targets if t and t.casefold() in source.casefold()],
            "reason": claim.reason if claim.reason in source else "",
        })
        claims[(claim.source, claim.dispute_type, claim.quote)] = claim
    return Completion(Extraction(profile=profile, claims=list(claims.values())),
                      True, result.elapsed_ms, result.mode)
