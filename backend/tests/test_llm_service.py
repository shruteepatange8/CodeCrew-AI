import json

from pydantic import BaseModel

import pytest

from app.services.llm_service import LLMExecutionError, LLMService, OpenAICompatibleProvider


class _Response:
    status_code = 200
    text = ""

    def json(self):
        return {
            "choices": [
                {
                    "message": {
                        "content": json.dumps({"value": "ok"}),
                    }
                }
            ]
        }


class _MockClient:
    def __init__(self):
        self.calls = []

    def post(self, url, headers, json):
        self.calls.append((url, headers, json))
        return _Response()


class _Output(BaseModel):
    value: str


class _TextResponse:
    def __init__(self, text):
        self.text = text


class _SequenceProvider:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = 0

    def generate(self, prompt, system_prompt, schema):
        self.calls += 1
        return next(self.responses)


def test_openai_compatible_provider_uses_chat_completions_contract():
    client = _MockClient()
    provider = OpenAICompatibleProvider(
        api_key="test-key",
        base_url="https://provider.example/v1",
        model="configured-model",
        timeout_seconds=5,
        client=client,
    )

    raw = provider.generate("prompt", "system", _Output.model_json_schema())

    assert json.loads(raw) == {"value": "ok"}
    assert client.calls[0][0] == "https://provider.example/v1/chat/completions"
    assert client.calls[0][1] == {"Authorization": "Bearer test-key"}
    assert client.calls[0][2]["model"] == "configured-model"
    assert client.calls[0][2]["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize(
    "response, expected",
    [
        ('{"value": "ok"}', {"value": "ok"}),
        ('```json\n{"value": "ok"}\n```', {"value": "ok"}),
        ('Here is the result:\n{"value": "ok"}', {"value": "ok"}),
        ('{"value": "ok"}\nThis completes the response.', {"value": "ok"}),
        ('Additional context {"value": "ok"}', {"value": "ok"}),
    ],
)
def test_llm_service_extracts_json_from_common_response_wrappers(response, expected):
    assert LLMService._extract_json(response) == expected


def test_llm_service_rejects_malformed_json_with_bounded_diagnostic():
    with pytest.raises(LLMExecutionError, match="invalid JSON response") as exc_info:
        service = LLMService(api_key="mock_key")
        service._get_provider = lambda: type(
            "Provider",
            (),
            {"generate": lambda self, prompt, system_prompt, schema: '{"value": '},
        )()
        service.generate_structured("Prompt", _Output, max_retries=0)

    assert len(str(exc_info.value)) < 700


def test_llm_service_rejects_schema_validation_failure():
    service = LLMService(api_key="mock_key")
    service._get_provider = lambda: type(
        "Provider",
        (),
        {"generate": lambda self, prompt, system_prompt, schema: '{"other": "value"}'},
    )()

    with pytest.raises(LLMExecutionError, match="did not match expected schema"):
        service.generate_structured("Prompt", _Output, max_retries=0)


def test_llm_service_retries_invalid_structured_output(monkeypatch):
    service = LLMService(api_key="mock_key")
    provider = _SequenceProvider(["not JSON", '{"value": "ok"}'])
    monkeypatch.setattr(service, "_get_provider", lambda: provider)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)

    result = service.generate_structured("Prompt", _Output, max_retries=1)

    assert result.value == "ok"
    assert provider.calls == 2
    assert delays == [0.5]
