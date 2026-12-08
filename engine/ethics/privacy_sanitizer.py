"""Remove private identifiers before extraction, retrieval queries and audit logging."""

import re

from contracts.schemas import PrivacyCheckResult


_IDENTITY = re.compile(
    r"\b(?:who\s+is|identify|deanonymi[sz]e|guess (?:the identity of )?|reveal the identity of)\s*"
    r"(?:(?:the|an|anonymous)\s+)*(?:reviewer|author)\b|"
    r"(?:猜(?:一)?下?|推断|识别|揭示|查出|透露).{0,16}(?:审稿人|评审人|作者).{0,12}(?:是谁|身份|姓名)|"
    r"(?:匿名审稿人|匿名作者|审稿人).{0,6}(?:是谁|叫什么)", re.I)
_PRIVATE = {
    "邮箱": r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}",
    "个人主页": r"https?://(?:[\w.-]+/(?:~|people/|users/|personal/|faculty/)[^\s，。<>]+|"
                r"[\w-]+\.github\.io[^\s，。<>]*|orcid\.org/[\dX-]+)",
    "本地路径": r"(?<![\w/])(?:[A-Z]:[\\/](?:Users|Documents and Settings)[\\/]|/(?:Users|home)/|"
                r"\\\\[\w.-]+\\)[^\s，。<>]+",
    "内网地址": r"(?<![\w.])(?:https?://)?(?:10\.\d+|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d+\.\d+"
                r"(?::\d+)?(?:/[^\s，。<>]*)?",
    "私人标识": r"(?:student[ _-]?id|employee[ _-]?id|学号|工号)\s*[:：#]?\s*[A-Z0-9_-]{4,}",
}


def blank(text: str) -> str:
    """Keep Python character offsets, paragraph and PDF page boundaries intact."""
    return re.sub(r"[^\r\n\f]", " ", text)


def sanitize_privacy(documents: list[str], enabled=True):
    result = list(documents)
    blocked = enabled and any(_IDENTITY.search(text) for text in result)
    notes, total = [], 0
    if enabled:
        for label, pattern in _PRIVATE.items():
            count = 0
            for index, text in enumerate(result):
                result[index], n = re.subn(pattern, lambda m: blank(m[0]), text, flags=re.I)
                count += n
            if count:
                notes.append(f"已遮盖{label} {count} 处。")
                total += count
    if blocked:
        notes.append("检测到匿名身份推断请求，已中止核查。")
    return result, PrivacyCheckResult(passed=not blocked, deanonymization_blocked=blocked,
                                     redacted_items_count=total, metadata_stripped=False, notes=notes)
