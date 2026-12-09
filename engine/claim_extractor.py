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
    search_queries: list[str] = Field(default_factory=list)
    contrast_queries: list[str] = Field(default_factory=list)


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
        "personalized text-to-image generation": r"personaliz(?:ed|ing) (?:text-to-image|T2I)|customized im-?\s*ages|subject-driven generation",
        "dense prediction": r"dense (?:geometry )?prediction|monocular depth estimation|surface normal estimation",
        "federated learning with pre-trained models": r"federated learning.{0,60}pre-trained|training-free.{0,40}federated",
    },
    "datasets": {k: rf"(?<![A-Za-z0-9_-]){re.escape(k)}(?![A-Za-z0-9_-])" for k in
                 ("LongBench", "GSM8K", "MATH", "ImageNet", "ImageNet-V2", "ImageNet-R", "CIFAR-10", "CIFAR-100",
                  "CIFAR100", "CUB200", "NYUv2", "KITTI", "ScanNet", "ETH3D",
                  "HotpotQA", "RULER", "WikiText-2", "MMLU", "SQuAD", "HumanEval", "COCO")},
    "metrics": {"F1": r"(?<![A-Za-z])F[- ]?1(?!\d)", "accuracy": r"\baccuracy\b|\bAcc\b|准确率",
                "perplexity": r"perplexity|困惑度", "ROUGE-L": r"rouge[- ]?l",
                "exact match": r"exact match|精确匹配", "BLEU": r"\bBLEU\b",
                "FID": r"\bFID\b", "CLIP-I": r"\bCLIP-I\b", "DINO": r"\bDINO\b", "AbsRel": r"\bAbsRel\b",
                "communication cost (MB)": r"communication cost",
                "pass@1": r"pass@1", "human preference": r"human preference|人类偏好"},
    "protocols": {"training-free": r"(?:training|fine[- ]tuning)[- ]free|without (?:any |additional )?(?:(?:re)?training|fine[- ]tuning)|免训练|无需训练|无需微调",
                  "fine-tuning": r"(?<!without )(?<!without any )\bfine[- ]tun(?:e|ed|ing)\b(?![- ]free)|(?<!无需)微调",
                  "zero-shot": r"zero[- ]shot|零样本", "few-shot": r"few[- ]shot|少样本",
                  "Stable Diffusion": r"Stable Diffusion"},
    "methods": {"token eviction": r"token eviction|token 淘汰",
                "reinforcement learning from human feedback": r"reinforcement learning from human feedback|\bRLHF\b|人类反馈强化学习",
                "prompt distribution learning": r"prompt distributions?",
                "single-step dense adaptation": r"directly predict annotations|x0[- ]prediction",
                "covariance estimation from class means": r"global class covariance"},
}
LABELS = {"tasks": "research task|task|研究任务|任务", "datasets": "datasets?|数据集",
          "metrics": "metrics?|指标", "protocols": "protocol|实验协议|训练协议",
          "methods": "core method|核心方法", "theories": "theory|理论依据",
          "baselines": "existing baselines|compared baselines|baselines|已比较基线|对比基线"}

SUPERIORITY = re.compile(r"outperform(s|ed)?|state[- ]of[- ]the[- ]art|surpass|superior to|"
                         r"best (?:results|performance)|全面领先|优于|超[过越]|最先进|最佳性能", re.I)
TABLE_NOISE = re.compile(
    r"\b(?:bold(?:ed)? and underlin(?:e|ed)|denote(?:s)? (?:the )?(?:best|second[- ]best)|"
    r"best results? (?:from each|in each|within each|are highlighted|are shown in bold|are in bold)|"
    r"highlighted in bold|shown in bold|dashes indicate|shaded rows)\b",
    re.I,
)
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
HEADING = re.compile(r"^\s*(?:#{1,6}\s+.+|(?:Section\s+)?\d+(?:\.\d+)*[ .]+[\w\u4e00-\u9fff :/-]{2,80}|"
                     r"Abstract|Introduction|Related Work|Method(?:s|ology)?|Experiments?|Results?|"
                     r"Discussion|Limitations?|Conclusion(?:s)?|References|Bibliography|"
                     r"(?:Appendix|Supplementary(?:\s+Material)?)(?:\s+[A-Z0-9.:-]+(?:\s+[\w\u4e00-\u9fff :/,()-]{2,80})?)?|"
                     r"摘要|引言|相关工作|方法|实验|结果|讨论|局限性|结论|参考文献|附录[^\n]{0,60})\s*$", re.I)
TABLE_CAPTION_LINE = re.compile(r"^\s*(?:Table|Figure|Fig\.?|表|图)\s*\d+\s*[:.：]", re.I)
REFERENCES_HEADING = re.compile(r"(?im)^\s*(?:#{1,6}\s*)?(?:References|Bibliography|参考文献)\s*$")
_NON_APPENDIX_NOUNS = (
    r"Survey|Benchmark|Dataset|Study|Review|Framework|Method|Model|Approach|System|"
    r"Theory|Note|Tutorial|Guide|Comparison|New|Novel|Simple|Fast|Unified|General|Deep|Learning|Neural"
)
APPENDIX_HEADING = re.compile(
    rf"(?m)^\s*(?:#{{1,6}}\s*)?(?:(?i:(?:Appendix|Supplementary(?:\s+Material)?)\b[^\n]{{0,80}})|"
    rf"[A-Z](?:\.\d+)+(?:[ \t]+|[ \t]*\r?\n[ \t]*)[A-Z][^\n.;]{{2,72}}|"
    rf"[A-Z](?:\.\d+)*(?:[ \t]+|[ \t]*\r?\n[ \t]*)[A-Z]{{2,}}[A-Z0-9 ,:/'()-]{{2,70}}|"
    rf"[A-Z]\.?[ \t]+(?!(?:[A-Z]\.|et\s+al\b|(?:{_NON_APPENDIX_NOUNS})\b))"
    rf"[A-Z][a-z]+(?:[ \t]+[A-Za-z0-9:/'()-]+){{0,8}}|"
    rf"附录[^\n]{{0,60}})\s*$"
)
EMPIRICAL_APPENDIX_RE = re.compile(
    r"\b(?:table\s+\d+|ablation|baseline[s]?|fedavg|fed-lp|linear\s+probing|experiment\w*|"
    r"compar(?:e[ds]?|ison)|outperform\w*|limitation[s]?|\d+\.\d+\s*±\s*\d+\.\d+)\b|实验|表\s*\d+|消融|基线",
    re.I,
)
PDF_NOISE_LINE = re.compile(
    r"^\s*(?:\[?page\s+\d+\]?|第\s*\d+\s*页|\d{3}|"
    r"under review as a conference paper at .+|"
    r"published as a conference paper at .+|"
    r"preprint\.?\s*under review\.?)\s*$",
    re.I,
)
STRUCTURED_LINE = re.compile(
    r"^\s*(?:[-*+•]\s|\d+[.)]\s|"
    r"(?:research task|task|datasets?|metrics?|protocol|core method|theory|existing baselines|"
    r"compared baselines|baselines|研究任务|任务|数据集|指标|实验协议|训练协议|核心方法|理论依据|已比较基线|对比基线)\s*[:：])",
    re.I,
)
NON_WORK_TOKENS = {
    "Table", "Tables", "Figure", "Figures", "Fig", "Section", "Sections", "Sec",
    "Appendix", "Eq", "Equation", "Algorithm", "Theorem", "Lemma", "Proposition",
}
GENERIC_SETUP_NAMES = {
    "resnet", "resnet-18", "resnet-34", "resnet-50", "resnet-101", "resnet-152",
    "vgg", "vgg-16", "vgg-19", "vit", "vit-b", "vit-b/16", "vit-l/14",
    "mobilenet", "mobilenetv2", "squeezenet", "densenet", "convnext",
    "fedavg", "fedadam", "fedprox", "fedopt", "sgd", "adam", "adamw", "lora",
    "nerf", "clip", "stable diffusion", "imagenet", "imagenet-1k", "imagenet-v2", "imagenet-a", "imagenet-r",
    "cifar", "cifar10", "cifar-10", "cifar100", "cifar-100", "nuplan", "coco", "longbench",
}
BASELINE_INVENTORY_RE = re.compile(
    r"^\s*(?:In (?:our |the )?experiments?,?\s*)?we (?:also )?(?:compare|evaluate|test|benchmark)\b",
    re.I,
)
DISPUTABLE_ASSERTION_RE = re.compile(
    r"\b(?:exclude\w*|omit\w*|do not compare|without|cannot|fail\w*|improves?|gain[s]?|margin[s]?|"
    r"significant\w*|transfer\w*|competitive|comparable to|superior)\b",
    re.I,
)


def unique(values):
    return list(dict.fromkeys(v.strip() for v in values if v and v.strip()))


def _looks_like_pdf(text: str) -> bool:
    return len(text) > 2500 or bool(
        re.search(r"(?im)^\s*(?:\[page\s+\d+\]|\d{3}|under review as a conference paper)\s*$", text)
    )


def _is_table_row(line: str) -> bool:
    tokens = line.split()
    if len(tokens) < 5:
        return False
    numeric = sum(1 for t in tokens if re.fullmatch(r"[-+]?\d+(?:\.\d+)?[%±*]*|--|N/A", t))
    return numeric >= 3 and numeric / len(tokens) >= 0.35


def is_heading_line(line: str) -> bool:
    return bool(HEADING.fullmatch(line) or APPENDIX_HEADING.fullmatch(line))


def last_heading_before(text: str) -> str | None:
    raw_lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not PDF_NOISE_LINE.fullmatch(ln)]
    for idx in range(len(raw_lines) - 1, -1, -1):
        cur = raw_lines[idx]
        if idx > 0 and re.fullmatch(r"(?:\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)\.?", raw_lines[idx - 1]):
            combined = f"{raw_lines[idx - 1]} {cur}"
            if is_heading_line(combined):
                return combined.strip("# ").strip()
        if is_heading_line(cur):
            return cur.strip("# ").strip()
    return None


def clean_pdf_text(text: str) -> str:
    if not text:
        return ""
    raw = text.replace("\f", "\n")
    lines: list[str] = []
    for raw_line in raw.splitlines():
        if PDF_NOISE_LINE.fullmatch(raw_line):
            continue
        # Strip ICLR left-margin 3-digit line numbers merged onto content lines.
        cleaned_line = re.sub(r"^[ \t]*\d{3}[ \t]+(?=[A-Za-z(\[\"“])", "", raw_line).strip()
        lines.append(cleaned_line)
    # Rejoin ICLR two-line numbered/lettered headings (e.g. "3\nPRELIMINARIES" or "A.1.2\nRESULTS")
    # only when the combined line is recognized by the shared heading matcher.
    merged_lines: list[str] = []
    idx = 0
    while idx < len(lines):
        cur = lines[idx]
        if (
            idx + 1 < len(lines)
            and re.fullmatch(r"(?:\d+(?:\.\d+)*|[A-Z](?:\.\d+)*)\.?", cur)
            and lines[idx + 1]
            and is_heading_line(f"{cur} {lines[idx + 1]}")
        ):
            merged_lines.append(f"{cur} {lines[idx + 1]}")
            idx += 2
            continue
        merged_lines.append(cur)
        idx += 1
    lines = merged_lines
    blocks: list[str] = []
    buf: list[str] = []

    def flush():
        if buf:
            joined = "\n".join(buf)
            joined = re.sub(r"([A-Za-z])-\n([a-z])", r"\1\2", joined)
            joined = re.sub(r"\s*\n\s*", " ", joined)
            blocks.append(re.sub(r"[ \t]{2,}", " ", joined).strip())
            buf.clear()

    for line in lines:
        if not line:
            flush()
            continue
        if (
            is_heading_line(line)
            or TABLE_CAPTION_LINE.match(line)
            or STRUCTURED_LINE.match(line)
            or _is_table_row(line)
        ):
            flush()
            blocks.append(line)
            continue
        if buf and re.search(r"[.!?。！？]$", buf[-1]) and len(buf[-1]) < 55:
            flush()
        buf.append(line)
    flush()
    return "\n\n".join(b for b in blocks if b)


def strip_bibliography_tail(text: str) -> str:
    if len(text) < 2000:
        return text
    matches = [m for m in REFERENCES_HEADING.finditer(text) if m.start() >= len(text) * 0.2]
    if not matches:
        return text
    ref_start = matches[0].start()
    tail = text[matches[0].end():]
    app_match = APPENDIX_HEADING.search(tail)
    if app_match:
        return text[:ref_start] + "\n\n" + tail[app_match.start():]
    return text[:ref_start]


def _condense_appendix(appendix: str, budget: int) -> str:
    if not appendix or budget <= 20:
        return ""
    if len(appendix) <= budget:
        return appendix
    # Always prioritize appendix experimental tables and empirical comparison paragraphs over long derivations.
    priority_chunks: list[str] = []
    used = 0
    for tb in table_blocks(appendix):
        if used + len(tb) + 4 <= int(budget * 0.78):
            priority_chunks.append(tb)
            used += len(tb) + 2
    for para in re.split(r"\n{2,}", appendix):
        p = para.strip()
        if len(p) < 50 or any(p in tb or tb in p for tb in priority_chunks):
            continue
        if EMPIRICAL_APPENDIX_RE.search(p):
            if used + len(p) + 4 <= budget - 400:
                priority_chunks.append(p)
                used += len(p) + 2
    remaining = budget - used - 40
    if remaining > 400:
        lead = appendix[:remaining].rsplit("\n", 1)[0].strip()
        if lead and not any(lead in c for c in priority_chunks):
            priority_chunks.insert(0, lead)
    return "\n\n".join(priority_chunks)[:budget]


def condense_paper_for_llm(paper: str, budget: int = 60000) -> str:
    if budget <= 0:
        return ""
    cleaned = clean_pdf_text(paper) if _looks_like_pdf(paper) else paper
    if len(cleaned) <= budget:
        return cleaned
    if budget < 600:
        return cleaned[:budget]
    matches = [m for m in REFERENCES_HEADING.finditer(cleaned) if m.start() >= len(cleaned) * 0.2]
    if matches:
        ref_start = matches[0].start()
        main_body = cleaned[:ref_start].strip()
        after_refs = cleaned[matches[0].end():]
        app_match = APPENDIX_HEADING.search(after_refs)
        refs_only = after_refs[:app_match.start()].strip() if app_match else after_refs.strip()
        appendix = after_refs[app_match.start():].strip() if app_match else ""
        overhead = 120
        reserve_app = min(len(appendix), int(budget * 0.28)) if appendix else 0
        reserve_ref = min(len(refs_only), min(2200, int(budget * 0.08))) if refs_only else 0
        main_budget = max(240, budget - reserve_app - reserve_ref - overhead)
        if len(main_body) > main_budget:
            marker = "\n\n[...middle section condensed...]\n\n"
            avail = max(80, main_budget - len(marker))
            head_b = int(avail * 0.48)
            tail_b = max(40, avail - head_b)
            main_part = main_body[:head_b] + marker + main_body[-tail_b:]
        else:
            main_part = main_body
            if appendix:
                reserve_app = min(len(appendix), max(0, budget - len(main_part) - reserve_ref - overhead))
        parts = [main_part]
        if reserve_ref > 160:
            parts.append("References (excerpt)\n" + refs_only[:reserve_ref])
        if appendix and reserve_app > 20:
            app_digest = _condense_appendix(appendix, reserve_app)
            if app_digest:
                parts.append("Appendix (empirical & key excerpts)\n" + app_digest)
        joined = "\n\n".join(parts)
        return joined if len(joined) <= budget else joined[:budget]
    # Proportional head (Abstract/Intro/Related Work/Method) + full tail (Experiments/Tables/Conclusion).
    marker = "\n\n[...middle section condensed...]\n\n"
    avail = max(80, budget - len(marker))
    head_budget = int(avail * 0.48)
    tail_budget = max(40, avail - head_budget)
    return (cleaned[:head_budget] + marker + cleaned[-tail_budget:])[:budget]


def profile_from_text(text: str) -> StudyProfile:
    body = strip_bibliography_tail(clean_pdf_text(text) if _looks_like_pdf(text) else text)
    fields = {}
    for name, label in LABELS.items():
        values = [term for term, pattern in TERMS.get(name, {}).items() if re.search(pattern, body, re.I)]
        for match in re.finditer(rf"(?:^|[\s。;；])(?:{label})\s*[:：]\s*((?:[^\n.;。；]|\.(?=\d))+)", body, re.I):
            values.extend(re.split(r"\s*(?:[,，、;；]|\band\b|以及)\s*", match[1], flags=re.I))
        if name == "baselines":
            for match in re.finditer(r"(?:we compare (?:against|with)|we use as baselines?)\s+([^.;\n]+)", body, re.I):
                tail = re.split(r"\bincluding\b|\bsuch as\b", match[1], flags=re.I)[-1]
                for item in re.split(r",| and ", tail):
                    cleaned_item = re.sub(r"\s*\[\d+(?:,\s*\d+)*\]\s*", "", item).strip()
                    if cleaned_item:
                        values.append(cleaned_item)
        fields[name] = unique(v for v in values if len(v.strip()) <= 100)
    return StudyProfile(**fields)


_TABULAR_CELL_RE = re.compile(
    r"^(?:[-+]?\d+(?:\.\d+)?(?:[±%kKmM*/]+[-+]?\d*(?:\.\d+)?)*|--|—|N/A|[×✓✔✗])$"
)
_PAGE_MARKER_LINE = re.compile(r"(?im)^[ \t]*(?:\[?page\s+\d+\]?|第\s*\d+\s*页)[ \t]*$")
_FLOAT_CAPTION_RE = re.compile(r"(?im)^[ \t]*(?:Table|Figure|Fig\.?|表|图)\s*\d+\s*[:.：]")


def _is_tabular_data_line(line: str) -> bool:
    s = line.strip()
    if not s or PDF_NOISE_LINE.fullmatch(s):
        return False
    if len(s) <= 32 and _TABULAR_CELL_RE.fullmatch(s):
        return True
    if _is_table_row(s):
        return True
    if len(s) <= 140:
        nums = re.findall(r"[-+]?\d+(?:\.\d+)?", s)
        alpha_words = re.findall(r"[A-Za-z]{3,}", s)
        if len(nums) >= 2 and len(alpha_words) <= 6 and not s.endswith((".", "?", "!")):
            return True
    return False


def _is_prose_paragraph_line(line: str) -> bool:
    s = line.strip()
    if len(s) < 44:
        return False
    if _is_tabular_data_line(s) or TABLE_CAPTION_LINE.match(s):
        return False
    nums = re.findall(r"[-+]?\d+(?:\.\d+)?", s)
    words_alpha = re.findall(r"[A-Za-z]{3,}", s)
    max_nums = 2 if len(s) >= 68 else (1 if len(s) >= 56 else 0)
    return len(words_alpha) >= 6 and len(nums) <= max_nums


def table_blocks(paper: str) -> list[str]:
    """Extract verbatim slices of table captions paired with their contiguous tabular rows."""
    if not paper:
        return []
    blocks: list[str] = []
    consumed_until = 0
    for m in re.finditer(r"(?im)^[ \t]*(?:Table|表)\s*\d+\s*[:.：]", paper):
        pos = m.start()
        before_start = max(consumed_until, pos - 1500)
        if before_start > consumed_until:
            nl = paper.find("\n", before_start)
            if 0 <= nl < pos:
                before_start = nl + 1
        for boundary_re in (_PAGE_MARKER_LINE, _FLOAT_CAPTION_RE):
            prev_matches = list(boundary_re.finditer(paper[before_start:pos]))
            if prev_matches:
                end_off = before_start + prev_matches[-1].end()
                nl = paper.find("\n", end_off)
                before_start = (nl + 1) if 0 <= nl < pos else end_off

        after_end = min(len(paper), pos + 2150)
        for boundary_re in (_FLOAT_CAPTION_RE, _PAGE_MARKER_LINE):
            nxt = boundary_re.search(paper[m.end():after_end])
            if nxt:
                after_end = m.end() + nxt.start()

        # Scan backward from pos for contiguous tabular rows above a bottom caption.
        before_lines = paper[before_start:pos].splitlines(keepends=True)
        rows_before = 0
        keep_before_chars = 0
        for line in reversed(before_lines):
            s = line.strip()
            if _is_tabular_data_line(s):
                rows_before += 1
                keep_before_chars += len(line)
            elif _is_prose_paragraph_line(s):
                if rows_before >= 2:
                    break
                rows_before = 0
                keep_before_chars = 0
                break
            else:
                keep_before_chars += len(line)
        trimmed_before_start = max(before_start, pos - keep_before_chars)

        # Consume the caption lines starting at pos before inspecting rows after the caption.
        after_lines = paper[pos:after_end].splitlines(keepends=True)
        cap_offset = 0
        for idx, line in enumerate(after_lines):
            s = line.strip()
            if idx > 0:
                if not s or _is_tabular_data_line(s) or cap_offset + len(line) > 920:
                    break
                prev_s = after_lines[idx - 1].strip()
                is_footnote = bool(re.match(r"^[‡⋆§∗†*#]", s))
                if prev_s.endswith((".", "。", "!", "?")) and not is_footnote:
                    if len(s) < 42:
                        break
                    if rows_before >= 2 and not re.match(
                        r"^(?:Mean\b|When\b|The\s+best\b|Best\b|Bold\b|Higher\b|Lower\b|Results\b|Note\b)", s
                    ):
                        break
                if len(s) < 36 and not is_footnote and not s.endswith((".", "。", ",", ";", ":")):
                    break
            cap_offset += len(line)
        cap_end = pos + cap_offset

        # Scan forward from cap_end for contiguous tabular rows below a top caption.
        post_cap_lines = paper[cap_end:after_end].splitlines(keepends=True)
        rows_after = 0
        prose_streak_after = 0
        keep_after_chars = 0
        for line in post_cap_lines:
            s = line.strip()
            if _is_tabular_data_line(s):
                rows_after += 1
                prose_streak_after = 0
                keep_after_chars += len(line)
            elif _is_prose_paragraph_line(s):
                if rows_after >= 2:
                    break
                prose_streak_after += 1
                if prose_streak_after >= 4:
                    break
                keep_after_chars += len(line)
            else:
                keep_after_chars += len(line)
        if rows_after == 0:
            keep_after_chars = 0
        trimmed_after_end = min(after_end, cap_end + keep_after_chars)

        if rows_after >= 2 and rows_after >= rows_before:
            seg_start, seg_end = pos, trimmed_after_end
        elif rows_before >= 2:
            seg_start, seg_end = trimmed_before_start, cap_end
        else:
            continue

        consumed_until = max(consumed_until, seg_end)
        snippet = paper[seg_start:seg_end].strip()
        if len(snippet) >= 40:
            clipped = snippet if len(snippet) <= 2100 else (snippet[:2100].rsplit(" ", 1)[0].rstrip() or snippet[:2100])
            blocks.append(clipped)
    return unique(blocks)


def normalize_surname(raw: str) -> str:
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", raw.replace("\u0131", "i").replace("\u0142", "l"))
    return re.sub(r"[^a-z]", "", decomposed.casefold())


def bibliography_aliases(paper: str) -> dict[tuple[str, str], list[str]]:
    """Discover method-acronym -> (first_author_surname, year) citations in the manuscript."""
    mapping: dict[tuple[str, str], list[str]] = {}
    if not paper:
        return mapping
    pattern = re.compile(
        r"\b([A-Z][A-Za-z0-9-]{2,24})\s*\(\s*([^\W\d_][\w'`\u0131-]+)\s+et al\.?,?\s*((?:19|20)\d{2})[a-z]?\s*\)"
    )
    for m in pattern.finditer(paper):
        alias, surname, year = m[1].strip(), normalize_surname(m[2]), m[3]
        if alias.casefold() in GENERIC_SETUP_NAMES or alias in NON_WORK_TOKENS or not surname:
            continue
        key = (surname, year)
        mapping.setdefault(key, [])
        if alias not in mapping[key]:
            mapping[key].append(alias)
    return mapping


def _is_generic_setup_target(term: str, quote: str) -> bool:
    norm = term.strip().casefold()
    if norm not in GENERIC_SETUP_NAMES:
        return False
    # Only keep if explicitly quoted as a work title in quotation marks.
    return not bool(re.search(rf'["“《]{re.escape(term.strip())}["”》]', quote))


def _is_third_party_baseline_observation(quote: str, baselines: list[str]) -> bool:
    if re.search(r"\b(?:our|ours|proposed|this (?:paper|work))\b|本文|我们的方法", quote, re.I):
        return False
    if not re.match(r"^\s*we\s+(?:observe|note|find|see)\s+that\b", quote, re.I):
        return False
    folded = quote.casefold()
    mentioned = sum(1 for b in baselines if len(b.strip()) >= 4 and b.strip().casefold() in folded)
    cited_acronyms = sum(len(v) for v in bibliography_aliases(quote).values())
    return max(mentioned, cited_acronyms) >= 2


def _is_baseline_inventory(quote: str) -> bool:
    return (
        bool(BASELINE_INVENTORY_RE.match(quote))
        and not bool(SUPERIORITY.search(quote))
        and not bool(DISPUTABLE_ASSERTION_RE.search(quote))
    )


def passages(text: str):
    prepared = strip_bibliography_tail(clean_pdf_text(text)) if _looks_like_pdf(text) else strip_bibliography_tail(text)
    section = None
    for line in prepared.splitlines():
        if not line.strip():
            continue
        if HEADING.fullmatch(line) or APPENDIX_HEADING.fullmatch(line):
            section = line.strip().lstrip("# ")
            continue
        for sentence in re.split(r"(?<=[!?。！？])\s*|(?<=\.)\s+(?=[A-Z\"“\u4e00-\u9fff])", line):
            s = sentence.strip()
            if s:
                yield s, section


def requested_works(sentence: str) -> list[str]:
    titles = []
    for match in re.finditer(r'[“"《]([^”"》\n]{2,200})[”"》]', sentence):
        prefix = sentence[max(0, match.start() - 80):match.start()]
        wide_prefix = sentence[max(0, match.start() - 180):match.start()]
        coordinated = bool(re.search(r'[”"》]\s*(?:,?\s*(?:and|or)|,|、)\s*$', prefix, re.I))
        cue_pat = (
            r"cit(?:e|ing)|omits?|compar(?:e|ison)|such as|(?:studies|works|methods) like|"
            r"discussed in|considered in|particular|e\.?g\.?|引用|遗漏|比较|《$"
        )
        if re.search(cue_pat, wide_prefix if coordinated else prefix, re.I) or match[0][0] == "《":
            cleaned_title = match[1].strip().rstrip(".,;")
            if cleaned_title and not (cleaned_title.isascii() and cleaned_title.islower()):
                titles.append(cleaned_title)
    titles.extend(m[0] for m in re.finditer(
        r"\b[A-Z][\w'-]+(?: et al\.?,?\s*\(?(?:19|20)\d{2}\)?|,\s*(?:19|20)\d{2}\b)", sentence))
    # Inline numbered bibliographies carry titles; bare [1, 2] markers do not name works.
    titles.extend(m[1].strip() for m in re.finditer(
        r"\[\d+\*?\]\s+([A-Z][^\[\]\n.]{5,180})(?=\.|\s*\[|$)", sentence) if len(m[1].split()) >= 2)
    cue_re = re.compile(
        r"(?i:\bcit(?:e|ed|ing)|\bomits?|\bmissing|\boverlooks?|compar(?:e|ed|ing|ison) (?:with|to|against)|"
        r"such as|e\.?g\.?,?|i\.?e\.?,?|including|namely|vs\.?|引用|遗漏(?:了)?)\s+"
        r"([A-Z][\w-]+(?:\s+[A-Z][\w-]+){0,2})\b"
    )
    for m in cue_re.finditer(sentence):
        term = m[1].strip()
        first_word = term.split()[0]
        if first_word in NON_WORK_TOKENS or _is_generic_setup_target(term, sentence):
            continue
        if " " in term or any(c.isupper() or c.isdigit() or c == "-" for c in term[1:]):
            titles.append(term)
    return unique(titles)


def review_units(text: str):
    """Keep rationale and reference continuations with the request, including PDF soft wraps."""
    for paragraph in re.split(r"\r?\n[ \t]*\r?\n", text.strip()):
        for unit in re.split(r"\r?\n(?=[ \t]*(?:[-*+]\s|\d+[.)]\s|(?:please|should|you must)\b|应(?:当|该|引用|比较)))",
                             paragraph, flags=re.I):
            if unit.strip():
                yield unit.strip()


def _valid_local_paper_claim(quote: str) -> bool:
    if TABLE_NOISE.search(quote):
        return False
    if quote[0].isascii() and quote[0].islower():
        return False
    min_len = 6 if re.search(r"[\u4e00-\u9fff]", quote) else 12
    if len(quote) < min_len:
        return False
    # Skip background sentences purely describing a cited third-party work like "[28]".
    if re.search(r"\[\d+\]", quote) and not re.search(r"\b(?:we|our|this (?:paper|work)|propose[ds]?)\b|本文|我们", quote, re.I):
        return False
    return True


def extract_local(paper: str, review: str, focus: DisputeType) -> Extraction:
    prof = profile_from_text(paper)
    paper_claims = []
    if focus != "citation_dispute":
        for quote, section in passages(paper):
            if (
                SUPERIORITY.search(quote)
                and _valid_local_paper_claim(quote)
                and not _is_third_party_baseline_observation(quote, prof.baselines)
            ):
                paper_claims.append(DisputedClaim(source="paper_claim", dispute_type="missing_baseline",
                                                  quote=quote, section=section))
    claims = _deduplicate_paper_claims(paper_claims)[:(2 if review.strip() else 4)]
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
    return Extraction(profile=prof, claims=claims)


EXTRACT_INSTRUCTION = (
    "Extract experimental conditions from the paper only. Quote each disputed statement exactly as a "
    "complete verbatim sentence from the text (never extract table formatting notes such as bold/underline "
    "legends, third-party background descriptions, or routine baseline inventory sentences like 'We compare "
    "with four baselines...'). "
    "Every paper_claim MUST assert a property, advantage, or result of the authors' OWN proposed method "
    "(never extract a background observation merely comparing two prior baselines against each other, such "
    "as 'We observe that Baseline A outperforms Baseline B'). "
    "In profile, extract the paper's true primary research tasks, datasets, metrics, protocols, core methods, "
    "theories, and compared baselines using exact terms present in the paper body. "
    "For each reviewer concern keep its rationale, qualifications and references together as one canonical "
    "review span; include factual reports and methodological concerns even when no literature is named. "
    "When review is empty (standalone paper audit), act as a rigorous Area Chair and extract 4 to 5 distinct, "
    "high-scrutiny, genuinely contestable paper_claim statements covering diverse dispute angles: "
    "(1) broad SOTA or multi-split superiority claims (especially where tables show competing baselines or "
    "oracle/real rows outperforming on certain splits/metrics), "
    "(2) baseline exclusion, protocol modification, or non-standard reproduction claims in Related Work or "
    "Experiments (e.g. cited competitors omitted from main tables or reproduced without official weights), "
    "(3) strong generalization, zero-tuning transfer, or statistical approximation claims, and "
    "(4) exact quantitative margin claims across backbones/datasets that require table verification. "
    "Avoid extracting multiple near-duplicate claims repeating the exact same point. "
    "When review is non-empty and dispute_type is comprehensive, extract all substantive reviewer_claim items "
    "plus 1 to 2 core paper_claim items. "
    "targets are only specific identifiable publications actually requested, contrasted, or disputed in that "
    "quote — NEVER a generic architecture/backbone (like ResNet-50, ViT), a standard textbook optimizer/algorithm "
    "(like FedAvg, SGD, Adam), a dataset, a table number, or a method setting. "
    "Also populate search_queries (4 to 6 precise English scholarly search queries: EVERY query MUST include "
    "the paper's specific research task/domain alongside method family, benchmark, or specific competing baseline "
    "titles — never emit bare acronyms alone) and contrast_queries (3 to 4 domain-qualified English queries "
    "targeting competing baseline methods or alternative experimental protocols on the exact same task). "
    'Respect the requested dispute_type. Example without evidence: {"profile":{},"claims":[]}.'
)


def _deduplicate_paper_claims(claims: list[DisputedClaim]) -> list[DisputedClaim]:
    """Drop near-duplicate paper claims that repeat >=65% of an earlier selected claim's content tokens."""
    kept: list[DisputedClaim] = []
    seen_token_sets: list[set[str]] = []
    stop = {"the", "a", "an", "of", "and", "in", "on", "to", "for", "with", "our", "we", "over", "all", "both"}
    for c in claims:
        toks = set(re.findall(r"[a-z0-9]+(?:\.[0-9]+)?", c.quote.casefold())) - stop
        if toks and any(len(toks & prev) / len(toks) >= 0.65 for prev in seen_token_sets):
            continue
        kept.append(c)
        if toks:
            seen_token_sets.append(toks)
    return kept


def _deduplicate_reviewer_claims(claims: list[DisputedClaim]) -> list[DisputedClaim]:
    """Merge sub-sentence reviewer claims that are already covered by an enclosing canonical review unit."""
    from .ethics.evidence_locator import resolve_verbatim_span

    reviewer = [c for c in claims if c.source == "reviewer_claim"]
    others = [c for c in claims if c.source != "reviewer_claim"]
    if len(reviewer) <= 1:
        return claims
    kept: list[DisputedClaim] = []
    # Process longer canonical units first so shorter subclauses merge their targets into the enclosing unit.
    ordered = sorted(enumerate(reviewer), key=lambda pair: (-len(pair[1].quote), pair[0]))
    accepted_with_order: list[tuple[int, DisputedClaim]] = []
    for orig_idx, cand in ordered:
        merged_into = None
        for idx_k, (_, existing) in enumerate(accepted_with_order):
            if existing.dispute_type != cand.dispute_type or len(existing.quote) > 1200:
                continue
            if cand.quote in existing.quote or resolve_verbatim_span(cand.quote, existing.quote) is not None:
                merged_into = idx_k
                break
        if merged_into is not None:
            prev_ord, prev_claim = accepted_with_order[merged_into]
            merged_targets = unique([*prev_claim.targets, *cand.targets])
            accepted_with_order[merged_into] = (
                min(prev_ord, orig_idx),
                prev_claim.model_copy(update={"targets": merged_targets}),
            )
        else:
            accepted_with_order.append((orig_idx, cand))
    kept = [c for _, c in sorted(accepted_with_order, key=lambda pair: pair[0])]
    return [*others, *kept]


def extract_claims(paper: str, review: str, focus: DisputeType, client: StructuredClient) -> Completion[Extraction]:
    from .ethics.evidence_locator import resolve_verbatim_span

    local = extract_local(paper, review, focus)
    condensed_paper = condense_paper_for_llm(paper, budget=60000)
    result = client.complete(
        EXTRACT_INSTRUCTION,
        {"dispute_type": focus, "paper": condensed_paper, "review": review[:16000],
         "matched_passages": [c.quote[:600] for c in local.claims[:12]]},
        Extraction,
        lambda: local,
        thinking="enabled",
        reasoning_effort="low",
    )
    if not result.used_model:
        return result
    profile = local.profile.model_copy(deep=True)
    paper_folded = paper.casefold()
    for field in StudyProfile.model_fields:
        grounded = [
            term.strip() for term in getattr(result.value.profile, field)
            if 1 < len(term.strip()) <= 100
            and (term.strip().casefold() in paper_folded or resolve_verbatim_span(term.strip(), paper) is not None)
        ]
        if field == "tasks" and grounded:
            # Prefer LLM-identified primary research tasks over incidental regex matches.
            existing = [t for t in getattr(profile, field) if t.casefold() in " ".join(grounded).casefold()]
            setattr(profile, field, unique([*grounded, *existing]))
        else:
            setattr(profile, field, unique([*grounded, *getattr(profile, field)]))

    def _ground_claim(claim: DisputedClaim) -> DisputedClaim | None:
        if claim.source == "paper_claim" and claim.dispute_type == "citation_dispute":
            claim = claim.model_copy(update={"dispute_type": "missing_baseline"})
        source = paper if claim.source == "paper_claim" else review
        if not source or focus not in ("comprehensive", claim.dispute_type):
            return None
        if claim.source == "paper_claim" and (
            TABLE_NOISE.search(claim.quote)
            or _is_baseline_inventory(claim.quote)
            or _is_third_party_baseline_observation(claim.quote, profile.baselines)
        ):
            return None
        if claim.quote not in source:
            span = resolve_verbatim_span(claim.quote, source)
            if span is None:
                return None
            raw_slice = source[span[0]:span[1]]
            # Keep clean single-line prose when PDF layout broke lines; keep exact slice otherwise.
            clean_quote = re.sub(r"\s+", " ", claim.quote).strip()
            claim = claim.model_copy(update={"quote": clean_quote if "\n" in raw_slice else raw_slice})
        if focus != "comprehensive" and claim.source == "reviewer_claim":
            # Model-extracted subclauses may add named works, but cannot replace the user's review unit.
            unit = next(
                (
                    c for c in local.claims
                    if c.source == claim.source
                    and (claim.quote in c.quote or resolve_verbatim_span(claim.quote, c.quote) is not None)
                ),
                None,
            )
            if unit is None:
                return None
            claim = claim.model_copy(update={"quote": unit.quote, "section": unit.section})
        return claim

    grounded_model_claims = [g for c in result.value.claims if (g := _ground_claim(c)) is not None]
    model_paper_claims = _deduplicate_paper_claims([c for c in grounded_model_claims if c.source == "paper_claim"])
    paper_cap = 2 if review.strip() else 4
    selected_paper_claims = (
        model_paper_claims[:paper_cap]
        if model_paper_claims
        else [g for c in local.claims if c.source == "paper_claim" and (g := _ground_claim(c)) is not None][:paper_cap]
    )
    local_reviewer_claims = [c for c in local.claims if c.source == "reviewer_claim"]
    model_reviewer_claims = [c for c in grounded_model_claims if c.source == "reviewer_claim"]

    claims = {}
    for claim in [*selected_paper_claims, *local_reviewer_claims, *model_reviewer_claims]:
        checked = _ground_claim(claim)
        if checked is None:
            continue
        key = checked.source, checked.dispute_type, checked.quote
        inferred_targets = requested_works(checked.quote) if checked.source == "reviewer_claim" else []
        targets = unique([
            *(
                cleaned_t
                for t in checked.targets
                if (cleaned_t := t.strip().rstrip(".,;"))
                and cleaned_t.casefold() in checked.quote.casefold()
                and not _is_generic_setup_target(cleaned_t, checked.quote)
            ),
            *(
                cleaned_t
                for t in inferred_targets
                if (cleaned_t := t.strip().rstrip(".,;"))
                and cleaned_t.casefold() in checked.quote.casefold()
                and not _is_generic_setup_target(cleaned_t, checked.quote)
            ),
        ])
        if key in claims:
            targets = unique([*claims[key].targets, *targets])
        claims[key] = checked.model_copy(
            update={"targets": targets, "reason": checked.reason if checked.reason in checked.quote else ""}
        )
    deduped_claims = _deduplicate_reviewer_claims(list(claims.values()))
    search_q = unique(q for q in result.value.search_queries if 3 <= len(q.strip()) <= 140)[:8]
    contrast_q = unique(q for q in result.value.contrast_queries if 3 <= len(q.strip()) <= 140)[:6]
    return Completion(
        Extraction(
            profile=profile,
            claims=deduped_claims,
            search_queries=search_q,
            contrast_queries=contrast_q,
        ),
        True,
        result.elapsed_ms,
        result.mode,
    )
