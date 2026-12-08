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
