import json

import httpx
import pytest
from pydantic import BaseModel

from engine.config import DEEPSEEK_MODEL, DEEPSEEK_URL, EngineConfig
from engine.llm_client import StructuredClient, parse_object


class Answer(BaseModel):
    answer: int


def local():
    return Answer(answer=0)


def test_json_and_offline(tmp_path):
    assert parse_object(' ```json\n{"answer": 4}\n``` ') == {"answer": 4}
    with pytest.raises(ValueError):
        parse_object("[]")
    client = StructuredClient(EngineConfig(), httpx.MockTransport(lambda _: pytest.fail("network")))
    result = client.complete("Example: {\"answer\": 1}", {}, Answer, local)
    assert result.value == local() and result.mode == "offline" and result.elapsed_ms >= 0


def test_real_request_shape_and_retry():
    attempts = []

    def reply(req):
        data = json.loads(req.content)
        attempts.append(req)
        assert str(req.url) == DEEPSEEK_URL + "/chat/completions"
        assert req.headers["authorization"] == "Bearer test"
        assert data["response_format"] == {"type": "json_object"}
        assert data["temperature"] == 0
        content = " " if len(attempts) == 1 else '```json\n{"answer": 4}\n```'
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    client = StructuredClient(EngineConfig(api_key="test"), httpx.MockTransport(reply))
    result = client.complete("Return an answer.", {}, Answer, local)
    assert result.used_model and result.value.answer == 4 and len(attempts) == 2


@pytest.mark.parametrize("status", [401, 429, 503])
def test_unavailable_returns_local(status):
    client = StructuredClient(EngineConfig(api_key="test", retries=0),
                              httpx.MockTransport(lambda _: httpx.Response(status)))
    assert client.complete("Answer.", {}, Answer, local).mode == "fallback"


def test_env_file_and_test_isolation(tmp_path, monkeypatch):
    for key in ("LLM_API_KEY", "DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "ENGINE_CACHE_DIR"):
        monkeypatch.delenv(key, raising=False)
    path = tmp_path / ".env"
    path.write_text("LLM_API_KEY=your_api_key_here\nDEEPSEEK_API_KEY=secret\n"
                    "LLM_BASE_URL=https://api.openai.com/v1\nLLM_MODEL=gpt-4o-mini")
    config = EngineConfig.from_env(path)
    assert (config.base_url, config.model) == (DEEPSEEK_URL, DEEPSEEK_MODEL)
    assert config.api_key == "secret" and "secret" not in repr(config) and not config.online


def test_configured_output_budget_and_model_timeout_preserve_thinking_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MAX_TOKENS", "16384")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "180")
    monkeypatch.setenv("ENGINE_TIMEOUT_SECONDS", "12")
    cfg = EngineConfig.from_env(tmp_path / "absent.env")
    assert cfg.max_tokens == 16384 and cfg.llm_timeout == 180 and cfg.timeout == 12
    cfg = EngineConfig(api_key="test", max_tokens=cfg.max_tokens, llm_timeout=cfg.llm_timeout)
    def reply(request):
        body = json.loads(request.content)
        assert body["max_tokens"] == 16384
        assert "thinking" not in body and "reasoning_effort" not in body
        assert request.extensions["timeout"]["read"] == 180
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": '{"answer":4}'}}]})
    result = StructuredClient(cfg, httpx.MockTransport(reply)).complete("Return JSON.", {}, Answer, local)
    assert result.used_model and result.value.answer == 4


def test_truncated_response_is_not_accepted_even_when_json_parses():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"choices": [
        {"finish_reason": "length", "message": {"content": '{"answer":4}'}}]}))
    result = StructuredClient(EngineConfig(api_key="test", retries=0, max_tokens=16384), transport).complete("Return JSON.", {}, Answer, local)
    assert not result.used_model and result.mode == "fallback"


def test_thinking_mode_can_be_explicitly_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_THINKING_MODE", "disabled")
    cfg = EngineConfig.from_env(tmp_path / "absent.env")
    assert cfg.thinking_mode == "disabled"
    def reply(request):
        body = json.loads(request.content)
        assert body["thinking"] == {"type": "disabled"}
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": '{"answer":4}'}}]})
    result = StructuredClient(EngineConfig(api_key="test", thinking_mode=cfg.thinking_mode), httpx.MockTransport(reply)).complete("Return JSON.", {}, Answer, local)
    assert result.used_model
    with pytest.raises(ValueError, match="LLM_THINKING_MODE"):
        EngineConfig(thinking_mode="typo")
