"""Search public scholarly metadata, preserving first disclosure dates and provenance."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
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
OPENALEX = "https://api.openalex.org/works"
QUERY_STOPWORDS = {
    "a", "an", "the", "of", "and", "for", "with", "in", "to", "by", "on", "et", "al",
    "from", "using", "via", "based", "towards", "under", "alternative", "experimental", "protocol",
}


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
    if not terms:
        return 0.0
    title_terms = words(paper.title)
    body_terms = title_terms | words(f"{tags} {' '.join(p.text for p in paper.passages)}")
    overlap = terms & body_terms
    if len(terms) >= 3 and len(overlap) < 2:
        return 0.0
    title_bonus = 0.1 * len(terms & title_terms)
    return (len(overlap) / len(terms)) + title_bonus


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


def reconstruct_openalex_abstract(inverted_index) -> str:
    if not isinstance(inverted_index, dict) or not inverted_index:
        return ""
    tokens: dict[int, str] = {}
    for token, positions in inverted_index.items():
        if isinstance(token, str) and isinstance(positions, list):
            for pos in positions:
                if isinstance(pos, int) and 0 <= pos < 5000:
                    tokens[pos] = token
    return " ".join(tokens[i] for i in sorted(tokens))


def _extract_arxiv_id_from_openalex(item: dict) -> str | None:
    candidates = [str(item.get("doi") or "")]
    ids = item.get("ids")
    if isinstance(ids, dict):
        candidates.extend(str(v) for v in ids.values() if v)
    for loc in item.get("locations") or []:
        if isinstance(loc, dict):
            candidates.append(str(loc.get("landing_page_url") or ""))
            candidates.append(str(loc.get("pdf_url") or ""))
    for raw in candidates:
        m = re.search(r"(?:10\.48550/arxiv\.|arxiv\.org/(?:abs|pdf)/)(\d{4}\.\d{4,5})", raw, re.I)
        if m:
            return m[1]
    return None


def parse_openalex(data: dict) -> list[Literature]:
    papers = []
    for item in data.get("results") or []:
        if not isinstance(item, dict):
            continue
        oid = str(item.get("id") or "").strip()
        title = str(item.get("display_name") or item.get("title") or "").strip()
        if not oid or not title:
            continue
        aid = _extract_arxiv_id_from_openalex(item)
        pid = f"arxiv:{aid}" if aid else f"openalex:{oid.rsplit('/', 1)[-1]}"
        primary_url = ((item.get("primary_location") or {}).get("landing_page_url") or "").strip()
        url = f"https://arxiv.org/abs/{aid}" if aid else (primary_url or str(item.get("doi") or oid))
        authors = [
            (a.get("author") or {}).get("display_name")
            for a in (item.get("authorships") or [])
            if isinstance(a, dict) and (a.get("author") or {}).get("display_name")
        ]
        abstract = reconstruct_openalex_abstract(item.get("abstract_inverted_index"))
        papers.append(
            from_abstract(
                pid,
                title,
                authors,
                item.get("publication_date"),
                url,
                "OpenAlex",
                abstract,
                item.get("cited_by_count"),
            )
        )
    return papers


def _arxiv_topic_clause(term: str) -> str:
    raw_words = [
        w for w in re.findall(r"[A-Za-z0-9]{2,}", term)
        if w.casefold() not in QUERY_STOPWORDS
    ]
    if len(term.split()) <= 2 or len(raw_words) <= 2:
        return f'all:"{term}"'
    picked = unique(w for w in raw_words if len(w) >= 3)[:3]
    if len(picked) <= 1:
        return f'all:"{term}"'
    return "(" + " AND ".join(f"all:{w}" for w in picked) + ")"


def _merge_published_dates(prev_date: str | None, prev_source: str, new_date: str | None, new_source: str) -> str | None:
    dates = [(d, src) for d, src in ((prev_date, prev_source), (new_date, new_source)) if d]
    if not dates:
        return None
    if len(dates) == 1:
        return dates[0][0]
    (d1, s1), (d2, s2) = dates
    # Prevent a non-arXiv "YYYY-01-01" year-only metadata placeholder from backdating an exact arXiv timestamp in the same year.
    if d1[:4] == d2[:4]:
        if s1 == "arXiv" and not d1.endswith("-01-01") and s2 != "arXiv" and d2.endswith("-01-01"):
            return d1
        if s2 == "arXiv" and not d2.endswith("-01-01") and s1 != "arXiv" and d1.endswith("-01-01"):
            return d2
    return min(d1, d2)


def deduplicate(papers: list[Literature]) -> list[Literature]:
    merged = []
    by_id, by_title = {}, {}
    for paper in papers:
        previous = by_id.get(paper.paper_id) or by_title.get(title_key(paper.title))
        if previous is None:
            previous = paper.model_copy(deep=True)
            merged.append(previous)
        else:
            previous.published_date = _merge_published_dates(
                previous.published_date, previous.source, paper.published_date, paper.source
            )
            if previous.citation_count is None:
                previous.citation_count = paper.citation_count
                previous.citation_source = paper.citation_source
                previous.citation_snapshot_date = paper.citation_snapshot_date
            if not previous.authors:
                previous.authors = paper.authors
            if paper.paper_id.startswith("arxiv:") and not previous.paper_id.startswith("arxiv:"):
                previous.paper_id = paper.paper_id
            if (
                not previous.passages
                or (paper.source == "arXiv v1" and previous.source != "arXiv v1")
                or (paper.source.startswith("arXiv") and previous.source in {"Semantic Scholar", "OpenAlex"})
            ):
                previous.passages, previous.profile = paper.passages, paper.profile
                previous.url, previous.source = paper.url, paper.source
            for fname in ("tasks", "datasets", "metrics", "protocols", "methods", "theories", "baselines"):
                if not getattr(previous.profile, fname) and getattr(paper.profile, fname):
                    setattr(previous.profile, fname, list(getattr(paper.profile, fname)))
            previous.aliases = unique([*previous.aliases, paper.paper_id, *paper.aliases])
        by_id[paper.paper_id] = by_title[title_key(paper.title)] = previous
    return merged


class AcademicRetriever:
    def __init__(self, config: EngineConfig, transport: httpx.BaseTransport | None = None,
                 seed: Path = SEED, enable_openalex: bool | None = None):
        self.config, self.transport = config, transport
        self.enable_openalex = (transport is None) if enable_openalex is None else enable_openalex
        self.seed = [Literature.model_validate(x) for x in json.loads(seed.read_bytes())["papers"]]

    def _cached_search(self, client: httpx.Client | None, source: str, terms: list[str], unavailable: set,
                       cutoff: str | None = None, named: bool = False) -> list[Literature]:
        # One file per normalized request. Only public metadata is stored, never the search text.
        key = [source, terms, cutoff, named] if cutoff or named else [source, terms]
        digest = hashlib.sha256(json.dumps(key, ensure_ascii=False).encode()).hexdigest()
        path = self.config.cache_dir / (digest + ".json")
        try:
            return [Literature.model_validate(p) for p in json.loads(path.read_bytes())]
        except (OSError, ValueError, TypeError):
            pass
        provider = "arxiv" if source == "arxiv-v1" else source
        if client is None or provider in unavailable:
            if cutoff or named:
                return self._cached_search(None, source, terms, unavailable)
            return []
        try:
            if provider == "arxiv":
                if source == "arxiv-v1":
                    params = {"id_list": ",".join(terms), "max_results": len(terms)}
                else:
                    if named:
                        clauses = []
                        for t in terms:
                            author_year = re.match(r"^\s*([A-Z][A-Za-z'-]+)\s+et al\.?", t)
                            if author_year:
                                clauses.append(f"au:{author_year[1]}")
                            elif not re.search(r"\b(?:19|20)\d{2}\b", t):
                                clauses.append(f'ti:"{t}"')
                            else:
                                clauses.append(f'all:"{t}"')
                    else:
                        clauses = [_arxiv_topic_clause(t) for t in terms]
                    query = " OR ".join(clauses)
                    if cutoff:
                        query = f"({query}) AND submittedDate:[199101010000 TO {cutoff.replace('-', '')}2359]"
                    params = {"search_query": query, "max_results": 16 if self.enable_openalex else 12}
                response = client.get(ARXIV, params=params)
                response.raise_for_status()
                papers = parse_arxiv(response.content)
            elif provider == "openalex":
                filters = ["has_abstract:true"]
                if not named:
                    filters.append("concepts.id:C41008148")
                if cutoff and not named:
                    filters.append(f"to_publication_date:{cutoff}")
                params = {
                    "search": terms[0],
                    "per-page": 8,
                    "filter": ",".join(filters),
                    "select": (
                        "id,title,display_name,publication_date,cited_by_count,doi,ids,"
                        "primary_location,locations,authorships,abstract_inverted_index"
                    ),
                }
                response = client.get(OPENALEX, params=params)
                response.raise_for_status()
                papers = parse_openalex(response.json())
            else:
                headers = {"x-api-key": self.config.s2_api_key} if self.config.s2_api_key else {}
                fields = "title,abstract,publicationDate,citationCount,authors,url,externalIds"
                params = {"query": terms[0], "fields": fields, "limit": 8}
                if cutoff:
                    params["publicationDateOrYear"] = ":" + cutoff
                response = client.get(S2, params=params, headers=headers)
                response.raise_for_status()
                papers = parse_s2(response.json())
        except httpx.HTTPError as exc:
            if not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code in {401, 403, 429} or exc.response.is_server_error:
                unavailable.add(provider)
            return self._cached_search(None, source, terms, unavailable) if cutoff or named else []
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

    def search(self, queries: list[str], limit: int = 12, unavailable: set | None = None, *,
               cutoff: str | None = None, named_works: tuple[str, ...] = ()) -> list[Literature]:
        cleaned = unique(re.sub(r'["\x00-\x1f]', " ", q).strip()[:150] for q in queries)
        named_set = {re.sub(r'["\x00-\x1f]', " ", w).strip()[:150] for w in named_works}
        named = [t for t in cleaned if t in named_set][:6]
        topics = [t for t in cleaned if t not in named_set][:8]
        terms = [*named, *topics]
        if not terms:
            return []
        if unavailable is None:
            unavailable = set()
        live_papers: list[Literature] = []
        session = httpx.Client(timeout=self.config.timeout, transport=self.transport) if self.config.online else nullcontext(None)
        workers = 6 if self.enable_openalex else 2
        with session as client, ThreadPoolExecutor(max_workers=workers) as pool:
            # Exact work lookups also find post-deadline publications, which can rebut an obligation.
            # Cutoff-bounded topic search protects the limited recall budget from later neighbours.
            for group, deadline, title_search in ((named, None, True), (topics, cutoff, False)):
                if not group:
                    continue
                arxiv_future = pool.submit(
                    self._cached_search, client, "arxiv", group, unavailable, deadline, title_search
                )
                oa_futures = [
                    pool.submit(self._cached_search, client, "openalex", [term], unavailable, deadline, title_search)
                    for term in group
                ] if self.enable_openalex else []
                for term in group:
                    live_papers.extend(self._cached_search(client, "s2", [term], unavailable, deadline, title_search))
                for f in oa_futures:
                    live_papers.extend(f.result())
                live_papers.extend(arxiv_future.result())
            all_live_down = (
                not self.config.online
                or (not live_papers and "arxiv" in unavailable and "s2" in unavailable
                    and (not self.enable_openalex or "openalex" in unavailable))
            )
            if all_live_down:
                seed_pool = list(self.seed)
            else:
                query_blob = " ".join((*queries, *named_works)).casefold()
                seed_pool = [
                    s for s in self.seed
                    if any(names_work(t, s) for t in (*terms, *named_works))
                    or any(
                        len(alias) >= 5
                        and any(ch.isupper() or ch.isdigit() or ch == "-" for ch in alias[1:])
                        and re.search(rf"(?<![a-z0-9]){re.escape(alias.casefold())}(?![a-z0-9])", query_blob)
                        for alias in s.aliases
                    )
                ]
            papers = [*live_papers, *seed_pool]
            scored = []
            for p in deduplicate(papers):
                exact = any(names_work(t, p) for t in (*named_works, *named))
                title_exact = any(
                    title_key(t) in {title_key(n) for n in (p.title, p.title.split(":")[0], p.paper_id, *p.aliases)}
                    for t in (*named_works, *named)
                )
                if cutoff and p.published_date and p.published_date > cutoff and not exact:
                    continue
                score = 2.0 if exact else max(relevance(q, p) for q in terms)
                if score >= 0.4:
                    scored.append((not title_exact, not exact, -score, p.paper_id, p))
            cap = max(limit, len(named_works)) if named_works else limit
            ranked = [entry[-1] for entry in sorted(scored, key=lambda entry: entry[:4])[:cap]]
            if cutoff:
                self._restore_early_versions(client, ranked, cutoff, unavailable)
            return ranked

    def _restore_early_versions(self, client, ranked, cutoff, unavailable):
        stale = {p.paper_id: p for p in ranked if p.source == "arXiv" and p.published_date
                 and p.published_date <= cutoff and p.passages and
                 all(x.available_on and x.available_on > cutoff for x in p.passages)}
        if not stale:
            return
        ids = [pid.removeprefix("arxiv:") + "v1" for pid in stale]
        for first in self._cached_search(client, "arxiv-v1", ids, unavailable):
            paper = stale.get(first.paper_id)
            dates = [x.available_on for x in first.passages]
            if (paper is not None and first.url.rsplit("/", 1)[-1] in ids and dates
                    and all(d and d <= cutoff for d in dates)):
                paper.url, paper.passages, paper.profile = first.url, first.passages, first.profile
