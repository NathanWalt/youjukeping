"""Search public scholarly metadata, preserving first disclosure dates and provenance."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import xml.etree.ElementTree as ET

import httpx
from pydantic import BaseModel, Field

from .claim_extractor import StudyProfile, profile_from_text, unique
from .config import EngineConfig


SEED = Path(__file__).with_name("cache") / "literature_cache.json"
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV = "https://export.arxiv.org/api/query"
S2 = "https://api.semanticscholar.org/graph/v1/paper/search"


class Passage(BaseModel):
    text: str
    section: str = "Abstract"
    url: str | None = None
    available_on: str | None = None


class Literature(BaseModel):
    paper_id: str
    title: str
    authors: list[str] = Field(default_factory=list)
    published_date: str | None = None
    citation_count: int | None = Field(default=None, ge=0)
    url: str
    source: str
    passages: list[Passage] = Field(default_factory=list)
    profile: StudyProfile = Field(default_factory=StudyProfile)
    aliases: list[str] = Field(default_factory=list)
    citation_source: str | None = None
    citation_snapshot_date: str | None = None


def normalize_date(raw) -> str | None:
    if not isinstance(raw, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}(?:T.*)?", raw):
        return None
    try:
        return date.fromisoformat(raw[:10]).isoformat()
    except ValueError:
        return None


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z\d]+|[\u4e00-\u9fff]{2,}", text.casefold())) - {
        "a", "an", "the", "of", "and", "for", "with", "in", "to", "by", "on", "et", "al"}


def title_key(text: str) -> str:
    return "".join(re.findall(r"\w+", text.casefold()))


def names_work(term: str, paper: Literature) -> bool:
    key = title_key(term)
    if not key:
        return False
    names = [paper.title, paper.title.split(":")[0], paper.paper_id, *paper.aliases]
    if any(key == title_key(name) for name in names):
        return True
    year = re.search(r"\b((?:19|20)\d{2})\b", term)
    if year and paper.published_date and year[1] == paper.published_date[:4]:
        if any(name.split() and name.split()[-1].casefold() in words(term) for name in paper.authors):
            return True
    return len(words(term)) >= 3 and words(term) <= words(paper.title)


def relevance(query: str, paper: Literature) -> float:
    if names_work(query, paper):
        return 2.0
    tags = " ".join(x for field in ("tasks", "methods", "datasets", "protocols")
                    for x in getattr(paper.profile, field))
    terms = words(query)
    overlap = terms & words(f"{paper.title} {tags} {' '.join(p.text for p in paper.passages)}")
    return len(overlap) / max(len(terms), 1)


def from_abstract(pid, title, authors, published, url, source, abstract, count=None):
    return Literature(paper_id=pid, title=title, authors=authors, published_date=normalize_date(published),
                      url=url, source=source, passages=[Passage(text=abstract)] if abstract else [],
                      profile=profile_from_text(title + "\n" + abstract), citation_count=count)


def parse_arxiv(content: bytes) -> list[Literature]:
    papers = []
    for entry in ET.fromstring(content).findall(ATOM + "entry"):
        def field(name):
            return " ".join(entry.findtext(ATOM + name, "").split())
        url, title = field("id"), field("title")
        if "/abs/" not in url or not title:
            continue
        version = url.split("/abs/")[-1]
        arxiv_id = re.sub(r"v\d+$", "", version)
        authors = [n.text for n in entry.findall(f"{ATOM}author/{ATOM}name") if n.text]
        paper = from_abstract("arxiv:" + arxiv_id, title, authors, field("published"),
                              "https://arxiv.org/abs/" + version, "arXiv", field("summary"))
        for passage in paper.passages:
            passage.available_on = normalize_date(field("updated") or field("published"))
        papers.append(paper)
    return papers


def parse_s2(data: dict) -> list[Literature]:
    papers = []
    for item in data.get("data", []):
        if not isinstance(item, dict) or not item.get("paperId") or not item.get("title"):
            continue
        aid = (item.get("externalIds") or {}).get("ArXiv")
        pid = "arxiv:" + aid if aid else "s2:" + item["paperId"]
        authors = [a["name"] for a in item.get("authors") or [] if a.get("name")]
        papers.append(from_abstract(pid, item["title"], authors, item.get("publicationDate"),
                                    item.get("url") or "https://www.semanticscholar.org/paper/" + item["paperId"],
                                    "Semantic Scholar", item.get("abstract") or "", item.get("citationCount")))
    return papers


def deduplicate(papers: list[Literature]) -> list[Literature]:
    merged = []
    by_id, by_title = {}, {}
    for paper in papers:
        previous = by_id.get(paper.paper_id) or by_title.get(title_key(paper.title))
        if previous is None:
            previous = paper.model_copy(deep=True)
            merged.append(previous)
        else:
            dates = [d for d in (previous.published_date, paper.published_date) if d]
            previous.published_date = min(dates, default=None)
            if previous.citation_count is None:
                previous.citation_count = paper.citation_count
                previous.citation_source = paper.citation_source
                previous.citation_snapshot_date = paper.citation_snapshot_date
            if not previous.authors:
                previous.authors = paper.authors
            if not previous.passages or (paper.source == "arXiv" and previous.source == "Semantic Scholar"):
                previous.passages, previous.profile = paper.passages, paper.profile
                previous.url, previous.source = paper.url, paper.source
            previous.aliases = unique([*previous.aliases, paper.paper_id, *paper.aliases])
        by_id[paper.paper_id] = by_title[title_key(paper.title)] = previous
    return merged


class AcademicRetriever:
    def __init__(self, config: EngineConfig, transport: httpx.BaseTransport | None = None,
                 seed: Path = SEED):
        self.config, self.transport = config, transport
        self.seed = [Literature.model_validate(x) for x in json.loads(seed.read_bytes())["papers"]]

    def _cached_search(self, client: httpx.Client | None, source: str, terms: list[str], unavailable: set) -> list[Literature]:
        # One file per normalized request. Only public metadata is stored, never the search text.
        digest = hashlib.sha256(json.dumps([source, terms], ensure_ascii=False).encode()).hexdigest()
        path = self.config.cache_dir / (digest + ".json")
        try:
            return [Literature.model_validate(p) for p in json.loads(path.read_bytes())]
        except (OSError, ValueError, TypeError):
            pass
        if client is None or source in unavailable:
            return []
        try:
            if source == "arxiv":
                clauses = [f'all:"{t}"' for t in terms]
                response = client.get(ARXIV, params={"search_query": " OR ".join(clauses), "max_results": 12})
                response.raise_for_status()
                papers = parse_arxiv(response.content)
            else:
                headers = {"x-api-key": self.config.s2_api_key} if self.config.s2_api_key else {}
                fields = "title,abstract,publicationDate,citationCount,authors,url,externalIds"
                response = client.get(S2, params={"query": terms[0], "fields": fields, "limit": 5}, headers=headers)
                response.raise_for_status()
                papers = parse_s2(response.json())
        except httpx.HTTPError as exc:
            if not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code in {401, 403, 429} or exc.response.is_server_error:
                unavailable.add(source)
            return []
        except (ValueError, ET.ParseError, TypeError, AttributeError):
            return []
        if papers:
            temp = None
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
                    temp = Path(f.name)
                    json.dump([p.model_dump() for p in papers], f, ensure_ascii=False)
                os.replace(temp, path)
            except OSError:
                pass  # A read-only cache must not discard results already received.
            finally:
                if temp:
                    temp.unlink(missing_ok=True)
        return papers

    def search(self, queries: list[str], limit: int = 12, unavailable: set | None = None) -> list[Literature]:
        terms = unique(re.sub(r'["\x00-\x1f]', " ", q).strip()[:150] for q in queries)[:6]
        if not terms:
            return []
        papers = list(self.seed)
        if unavailable is None:
            unavailable = set()
        if self.config.online:
            with httpx.Client(timeout=self.config.timeout, transport=self.transport) as client:
                with ThreadPoolExecutor(max_workers=2) as pool:
                    arxiv = pool.submit(self._cached_search, client, "arxiv", terms, unavailable)
                    scholar = []
                    for term in terms:
                        scholar.extend(self._cached_search(client, "s2", [term], unavailable))
                    papers.extend(arxiv.result())
                    papers.extend(scholar)
        else:
            papers.extend(self._cached_search(None, "arxiv", terms, unavailable))
            for term in terms:
                papers.extend(self._cached_search(None, "s2", [term], unavailable))
        scored = [(max(relevance(q, p) for q in terms), p) for p in deduplicate(papers)]
        scored.sort(key=lambda pair: (-pair[0], pair[1].paper_id))
        return [p for score, p in scored if score >= 0.4][:limit]
