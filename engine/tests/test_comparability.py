import pytest

from engine.claim_extractor import StudyProfile
from engine.comparability import compare_paper, publication_window
from engine.config import EngineConfig
from engine.retriever import AcademicRetriever


@pytest.mark.parametrize("published,prior,status", [
    ("2024-10-02", False, "incomparable"), ("2024-10-01", True, "partially_comparable"),
    ("2024-06-01", True, "partially_comparable"), ("2024-05-31", True, "comparable"),
    (None, None, "insufficient_info"),
])
def test_publication_boundaries(published, prior, status):
    assert publication_window(published, "2024-10-01")[:2] == (prior, status)


def test_protocol_exclusion_and_unrelated_citation():
    papers = {p.aliases[0]: p for p in AcademicRetriever(EngineConfig()).seed}
    target = papers["SnapKV"].profile
    baseline = compare_paper(target, papers["SnapKV"], "2024-10-01")
    assert len(baseline.dimensions) == 4 and baseline.overall_comparability == "comparable"
    rival = compare_paper(target, papers["CSKV"], "2024-10-01")
    assert rival.dimensions[-1].status == "incomparable" and rival.overall_comparability == "incomparable"
    citation = compare_paper(target, papers["InstructGPT"], "2024-10-01", citation=True)
    assert citation.dimensions[-1].status == "incomparable"
    sparse = compare_paper(StudyProfile(), papers["SnapKV"], "2024-10-01")
    assert sparse.overall_comparability == "partially_comparable"


def test_method_dependency_and_publication_lock_are_independent():
    paper = AcademicRetriever(EngineConfig()).seed[0]
    c = compare_paper(paper.profile, paper, "2023-01-01", citation=True)
    assert c.dimensions[-1].status == "comparable" and c.overall_comparability == "incomparable"


def test_semantic_matches_need_two_real_quotes_and_respect_hard_constraints():
    import json
    import httpx
    from engine.audit_engine import enrich_public_profiles
    from engine.llm_client import StructuredClient
    from engine.retriever import Literature, Passage

    target = "我们利用单目影像估算场景深度，训练时冻结全部权重。"
    quote = "We infer range from one camera."
    paper = Literature(paper_id="s2:example", title="Depth from RGB", source="Semantic Scholar",
                       url="https://example.org/paper", published_date="2024-11-01", passages=[Passage(text=quote)],
                       profile=StudyProfile(tasks=["range estimation"], protocols=["fine-tuning"]))
    def match(dimension, candidate_quote):
        return dict(dimension=dimension, status="comparable", target_quote=target, candidate_quote=candidate_quote)
    response = {"papers": [{"paper_id": paper.paper_id, "comparisons": [
        match("task_alignment", quote), match("dataset_and_metric", "A fabricated metric."),
        match("compute_and_protocol", quote),
    ]}]}
    client = StructuredClient(EngineConfig(api_key="test"), httpx.MockTransport(lambda _: httpx.Response(
        200, json={"choices": [{"message": {"content": json.dumps(response)}}]})))
    _, matches = enrich_public_profiles(client, target, [paper])
    target_profile = StudyProfile(tasks=["单目深度估计"], protocols=["training-free"])
    comparison = compare_paper(target_profile, paper, "2024-10-01", matches=matches[paper.paper_id])
    assert [d.status for d in comparison.dimensions] == [
        "incomparable", "comparable", "insufficient_info", "incomparable"]
    assert comparison.overall_comparability == "incomparable"
