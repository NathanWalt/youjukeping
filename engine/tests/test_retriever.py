import httpx
import pytest

from engine.config import EngineConfig
from engine.retriever import AcademicRetriever, normalize_date


def test_two_sources_merge_and_durable_cache(tmp_path):
    seed = tmp_path / "seed.json"
    seed.write_text('{"papers":[]}')
    calls = []

    def respond(req):
        calls.append(req.url.host)
        if req.url.host == "export.arxiv.org":
            assert "x-api-key" not in req.headers
            return httpx.Response(200, text="""<feed xmlns="http://www.w3.org/2005/Atom"><entry>
              <id>http://arxiv.org/abs/2401.00001v2</id><title>Named Work</title>
              <summary>A study.</summary><published>2024-01-01T12:34:56Z</published>
              <author><name>A One</name></author></entry></feed>""")
        assert req.headers["x-api-key"] == "s2-test"
        return httpx.Response(200, json={"data": [{"paperId": "abc", "title": "Named work",
            "publicationDate": "2024-06-03", "citationCount": 42, "externalIds": {"ArXiv": "2401.00001"},
            "authors": [{"name": "A One"}]}]})

    cfg = EngineConfig(api_key="test", s2_api_key="s2-test", cache_dir=tmp_path / "cache")
    papers = AcademicRetriever(cfg, httpx.MockTransport(respond), seed).search(["Named Work"])
    assert len(calls) == 2 and len(papers) == 1
    paper = papers[0]
    assert paper.published_date == "2024-01-01" and paper.citation_count == 42
    assert paper.authors == ["A One"] and paper.passages[0].text == "A study."
    second = AcademicRetriever(cfg, httpx.MockTransport(lambda _: pytest.fail("cache miss")), seed)
    assert second.search(["Named Work"]) == papers
    offline = AcademicRetriever(EngineConfig(cache_dir=cfg.cache_dir), seed=seed)
    assert offline.search(["Named Work"]) == papers


def test_public_snapshot_and_rate_limit(tmp_path):
    offline = AcademicRetriever(EngineConfig(cache_dir=tmp_path / "snap"))
    results = offline.search(["SnapKV"])
    assert results[0].paper_id == "arxiv:2404.14469"
    assert results[0].published_date == "2024-04-22" and results[0].citation_source
    assert not offline.search(["unseenword987"])
    unavailable = AcademicRetriever(EngineConfig(api_key="test", cache_dir=tmp_path),
                                    httpx.MockTransport(lambda _: httpx.Response(429)))
    assert unavailable.search(["SnapKV"]) == results
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("raw", [None, "", "2023", "2023-02-29", "not a date"])
def test_unknown_date_is_never_invented(raw):
    assert normalize_date(raw) is None


def test_topic_cutoff_named_work_and_historical_abstract(tmp_path):
    seed = tmp_path / "seed.json"
    seed.write_text('{"papers":[]}')
    requests = []
    def entry(key, version, title, abstract, first, updated):
        return (f"<entry><id>https://arxiv.org/abs/{key}v{version}</id><title>{title}</title>"
                f"<published>{first}</published><updated>{updated}</updated><summary>{abstract}</summary></entry>")
    def reply(req):
        q = req.url.params
        requests.append((req.url.host, dict(q)))
        if req.url.host != "export.arxiv.org":
            return httpx.Response(200, json={"data": []})
        if "id_list" in q:
            assert q["id_list"] == "2310.00001v1"
            data = entry("2310.00001", 1, "Robot motion", "The original experiment.", "2023-10-12", "2023-10-12")
        elif "submittedDate" in q["search_query"]:
            assert "202410012359" in q["search_query"]
            data = entry("2310.00001", 3, "Robot motion", "A later experiment.", "2023-10-12", "2026-06-02")
            data += entry("2501.00002", 1, "Robot motion survey", "Background.", "2025-01-02", "2025-01-02")
        else:
            assert 'ti:"FutureBot"' in q["search_query"]
            data = entry("2501.00003", 1, "FutureBot", "Future work.", "2025-01-03", "2025-01-03")
        return httpx.Response(200, text='<feed xmlns="http://www.w3.org/2005/Atom">' + data + '</feed>')
    cfg = EngineConfig(api_key="test", cache_dir=tmp_path / "cache")
    terms = ["FutureBot", "robot motion"]
    kwargs = {"cutoff": "2024-10-01", "named_works": ("FutureBot",)}
    retrieved = AcademicRetriever(cfg, httpx.MockTransport(reply), seed).search(terms, **kwargs)
    assert [p.title for p in retrieved] == ["FutureBot", "Robot motion"]
    assert retrieved[1].passages[0].text == "The original experiment." and retrieved[1].url.endswith("v1")
    assert any(q.get("publicationDateOrYear") == ":2024-10-01" for _, q in requests)
    assert any(q.get("query") == "FutureBot" and "publicationDateOrYear" not in q for _, q in requests)
    offline = AcademicRetriever(EngineConfig(offline=True, cache_dir=cfg.cache_dir), seed=seed)
    assert offline.search(terms, **kwargs) == retrieved
