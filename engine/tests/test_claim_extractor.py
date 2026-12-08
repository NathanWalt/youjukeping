import json

import httpx

from engine.claim_extractor import extract_claims, extract_local, requested_works
from engine.config import EngineConfig
from engine.llm_client import StructuredClient


def test_bilingual_conditions_and_disputes():
    paper = ("Section 4 Results\nTask: KV cache compression. Datasets: LongBench. Metrics: F1.\n"
             "已比较基线：H2O、Full Cache。\nOur method outperforms all existing baselines.")
    review = '遗漏了《SnapKV》，它采用相同的缓存预算。\nYou must cite "Other Paper" because it defines the loss.'
    result = extract_local(paper, review, "comprehensive")
    assert result.profile.datasets == ["LongBench"] and "F1" in result.profile.metrics
    assert result.profile.baselines == ["H2O", "Full Cache"]
    assert result.claims[0].quote in paper and result.claims[0].section == "Section 4 Results"
    assert [c.targets for c in result.claims[1:]] == [["SnapKV"], ["Other Paper"]]
    assert result.claims[2].reason in review
    focused = extract_local(paper, review, "citation_dispute")
    assert len(focused.claims) == 1 and focused.claims[0].source == "reviewer_claim"
    assert [c.dispute_type for c in extract_local("本文方法全面领先。", "应引用《论文乙》。",
                                                   "missing_baseline").claims] == ["missing_baseline"]


def test_unknown_fields_author_and_year():
    local = extract_local("任务：光谱分类。数据集：天图。指标：准确率。",
                          "Please cite Smith et al. (2020) because it defines the benchmark.", "citation_dispute")
    assert "光谱分类" in local.profile.tasks and "天图" in local.profile.datasets
    assert local.claims[0].targets == ["Smith et al. (2020)"]


def test_model_cannot_invent_quotes_or_datasets():
    body = '{"profile":{"datasets":["invented"]},"claims":[{"source":"reviewer_claim",'+\
           '"dispute_type":"citation_dispute","quote":"made up"}]}'
    client = StructuredClient(EngineConfig(api_key="test"), httpx.MockTransport(
        lambda req: httpx.Response(200, json={"choices": [{"message": {"content": body}}]})))
    result = extract_claims("Task: image classification.", 'Please cite "Real Work".', "citation_dispute", client)
    assert result.used_model and len(result.value.claims) == 1
    assert not result.value.profile.datasets and result.value.claims[0].targets == ["Real Work"]


def test_focused_review_keeps_premises_and_bibliography_but_separates_requests():
    first = ("The comparison is limited to one simulator. Hardware latency remains unknown.\n"
             "[1] Robots in the Wild. ICML 2021.")
    second = "Please compare with other strong alternatives."
    result = extract_local("We tested one simulator.", first + "\n" + second, "missing_baseline")
    assert [c.quote for c in result.claims] == [first, second]
    assert [c.targets for c in result.claims] == [["Robots in the Wild"], []]
    assert not requested_works('Report accuracy for "direct adaptation" in Table 5.')


def test_model_subclause_adds_only_works_named_inside_that_review_unit():
    first = "The review asks for FluxNet. This would check the small-sample regime."
    second = "Please compare with WaveTree."
    value = {"profile": {}, "claims": [{"source": "reviewer_claim", "dispute_type": "missing_baseline",
             "quote": "The review asks for FluxNet.", "targets": ["FluxNet", "WaveTree"]}]}
    client = StructuredClient(EngineConfig(api_key="test"), httpx.MockTransport(
        lambda _: httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(value)}}]})))
    res = extract_claims("Experimental setup.", first + "\n\n" + second, "missing_baseline", client)
    assert [(c.quote, c.targets) for c in res.value.claims] == [(first, ["FluxNet"]), (second, ["WaveTree"])]


def test_comprehensive_keeps_implicit_disputes_and_ignores_empty_headings():
    review = "The reported latency seems optimistic.\n\nThe novelty of the estimator is unclear."
    claims = extract_local("", review, "comprehensive").claims
    assert [(c.dispute_type, c.quote) for c in claims] == [
        ("missing_baseline", "The reported latency seems optimistic."),
        ("citation_dispute", "The novelty of the estimator is unclear."),
    ]
    assert not extract_local("", "# Results\n\nThank you.", "comprehensive").claims
