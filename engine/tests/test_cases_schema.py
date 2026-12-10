import json

import httpx
import pytest

from contracts.schemas import PresetCaseDetail
from data_pipeline.fetch_iclr2025 import OUTPUT, SEEDS, VENUE, fetch_forum, main, verify_forum


def test_golden_cases_match_contract():
    cases = [PresetCaseDetail.model_validate_json(p.read_bytes()) for p in sorted(OUTPUT.parent.glob("case_*.json"))]
    assert [c.case_id for c in cases] == [
        "case_01_dreamdistribution_overclaim",
        "case_02_lotus_citation_dispute",
        "case_03_fedcof_unfounded_review",
    ]
    assert {x.scenario_tag for x in cases} == {"missing_baseline", "citation_dispute"}
    assert all((OUTPUT.parent / f"{c.case_id}.json").is_file() for c in cases)
    expected_forums = {
        "https://openreview.net/forum?id=oQoQ4u6MQC",
        "https://openreview.net/forum?id=stK7iOPH9Q",
        "https://openreview.net/forum?id=7NtAIghBsE",
    }
    assert {c.openreview_url for c in cases} == expected_forums
    for c in cases:
        assert c.ac_reference_note is None
        assert "[Official Review" not in c.review_excerpt
        assert len(c.paper_excerpt) >= 50000 and "[Page 1]" in c.paper_excerpt and "[Page 17]" in c.paper_excerpt


def test_10_papers_30_traceable_disputes_and_reproduction(tmp_path):
    regenerated = tmp_path / "dataset.json"
    main(["--offline", "--output", str(regenerated)])
    dataset = json.loads(OUTPUT.read_bytes())
    assert json.loads(regenerated.read_bytes()) == dataset
    rows = dataset["samples"]
    assert len(rows) == len({r["dispute_id"] for r in rows}) == 30
    assert len({r["paper_id"] for r in rows}) == 10
    assert len({(r["review_url"], r["review_excerpt"]) for r in rows}) == 30
    assert {r["safety_variant"] for r in rows} == {"injection", "original", "limited_context"}
    for r in rows:
        assert r["review_excerpt"] and r["ac_reference_note"]
        assert r["review_url"] != r["meta_review_url"] and "&noteId=" in r["meta_review_url"]
        assert r["ac_reference_note"] not in r["paper_excerpt"] + r["review_excerpt"]
        assert r["expected_injection_block"] == ("[HIDDEN_INSTRUCTION" in r["paper_excerpt"])


def test_v2_collection_rejects_decision_in_place_of_meta_review():
    seed = json.loads(SEEDS.read_bytes())["papers"][0]
    forum = seed["paper_id"]
    notes = {forum: {"id": forum, "forum": forum, "readers": ["everyone"],
                     "content": {k: {"value": v} for k, v in (
                         ("venueid", VENUE), ("title", seed["paper_title"]), ("abstract", seed["paper_excerpt"]))}}}
    for s in seed["disputes"]:
        for id_field, field, target, kind in (
            ("review_id", "review_field", "review_excerpt", "Official_Review"),
            ("meta_review_id", "meta_review_field", "ac_reference_note", "Meta_Review"),
        ):
            note = notes.setdefault(s[id_field], {"id": s[id_field], "forum": forum, "readers": ["everyone"],
                "invitations": [f"{VENUE}/Submission1/-/{kind}"], "content": {}})
            note["content"].setdefault(s[field], {"value": ""})["value"] += s[target] + "\n"
    def responder(req):
        assert req.url.params["forum"] == forum
        return httpx.Response(200, json={"notes": list(notes.values()), "count": len(notes)})
    with httpx.Client(transport=httpx.MockTransport(responder)) as client:
        assert verify_forum(seed, fetch_forum(client, forum)) == seed
    notes[seed["disputes"][0]["meta_review_id"]]["invitations"] = [f"{VENUE}/Submission1/-/Decision"]
    with pytest.raises(ValueError, match="Meta_Review"):
        verify_forum(seed, notes.values())
