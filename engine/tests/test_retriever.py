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
    offline = AcademicRetriever(EngineConfig())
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
