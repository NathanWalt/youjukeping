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
