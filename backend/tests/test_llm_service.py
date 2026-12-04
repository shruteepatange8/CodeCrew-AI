import json

from pydantic import BaseModel

import pytest

from app.services.llm_service import (
    GeminiProvider,
    LLMConfigurationError,
    LLMExecutionError,
    LLM_MAX_RETRY_LIMIT,
    LLMService,
    OpenAICompatibleProvider,
)
from app.core.config import settings
from app.schemas.agent_architecture import ArchitecturePlan
from app.schemas.agent_planning import ProjectPlan
from app.schemas.agent_testing import TestingOutput
from app.schemas.debugger import DebuggerResult
from app.schemas.developer import DeveloperOutput
from app.schemas.deployment import DeploymentOutput
from app.schemas.documentation import DocumentationOutput
from app.schemas.review import ReviewOutput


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
        response = next(self.responses)
        if isinstance(response, BaseException):
            raise response
        return response


@pytest.mark.parametrize(
    ("response_model", "agent_name", "key_env"),
    [
        (ProjectPlan, "Planner", "GEMINI_API_KEY"),
        (DeveloperOutput, "Developer", "GEMINI_API_KEY"),
        (ArchitecturePlan, "Architect", "GEMINI_API_KEY_2"),
        (TestingOutput, "Testing", "GEMINI_API_KEY_2"),
        (ReviewOutput, "Reviewer", "GEMINI_API_KEY_3"),
        (DebuggerResult, "Debugger", "GEMINI_API_KEY_3"),
        (DocumentationOutput, "Documentation", "GEMINI_API_KEY_4"),
        (DeploymentOutput, "Deployment", "GEMINI_API_KEY_4"),
    ],
)
def test_agent_model_selects_expected_gemini_key(
    monkeypatch, response_model, agent_name, key_env
):
    key_values = {
        "GEMINI_API_KEY": "test-primary-key",
        "GEMINI_API_KEY_2": "test-secondary-key-2",
        "GEMINI_API_KEY_3": "test-secondary-key-3",
        "GEMINI_API_KEY_4": "test-secondary-key-4",
    }
    for setting_name, key_value in key_values.items():
        monkeypatch.setattr(settings, setting_name, key_value)

    service = LLMService()
    model_agent = service._agent_name_for_model(response_model)
    selected_key, selected_slot = service._gemini_api_key_for_agent(model_agent)

    assert model_agent == agent_name
    assert selected_key == key_values[key_env]
    assert selected_slot == key_env


@pytest.mark.parametrize(
    ("agent_name", "key_env"),
    [
        ("Architect", "GEMINI_API_KEY_2"),
        ("Testing", "GEMINI_API_KEY_2"),
        ("Reviewer", "GEMINI_API_KEY_3"),
        ("Debugger", "GEMINI_API_KEY_3"),
        ("Documentation", "GEMINI_API_KEY_4"),
        ("Deployment", "GEMINI_API_KEY_4"),
    ],
)
def test_missing_secondary_gemini_key_falls_back_to_primary(
    monkeypatch, agent_name, key_env
):
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-primary-key")
    for secondary_key in ("GEMINI_API_KEY_2", "GEMINI_API_KEY_3", "GEMINI_API_KEY_4"):
        monkeypatch.setattr(settings, secondary_key, "")
        monkeypatch.delenv(secondary_key, raising=False)

    selected_key, selected_slot = LLMService()._gemini_api_key_for_agent(agent_name)

    assert LLMService._gemini_key_env_for_agent(agent_name) == key_env
    assert selected_key == "test-primary-key"
    assert selected_slot == "GEMINI_API_KEY"


def test_gemini_provider_passes_agent_to_client_selection(monkeypatch):
    monkeypatch.setattr(settings, "LLM_PROVIDER", "gemini")
    service = LLMService(api_key="test-key")
    selected_agents = []
    client = object()
    monkeypatch.setattr(
        service,
        "_get_genai_client",
        lambda agent_name=None: selected_agents.append(agent_name) or client,
    )

    provider = service._get_provider("Architect")

    assert selected_agents == ["Architect"]
    assert provider.client is client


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


def test_openai_compatible_provider_uses_shared_retry_and_retry_after(monkeypatch):
    class _UnavailableResponse:
        status_code = 503
        headers = {"Retry-After": "2"}

    class _SequencedClient:
        def __init__(self):
            self.responses = iter([_UnavailableResponse(), _Response()])

        def post(self, url, headers, json):
            return next(self.responses)

    provider = OpenAICompatibleProvider(
        api_key="test-key",
        base_url="https://provider.example/v1",
        model="configured-model",
        timeout_seconds=5,
        client=_SequencedClient(),
    )
    service = LLMService(api_key="mock-key")
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)

    result = service.generate_structured("Prompt", _Output)

    assert result.value == "ok"
    assert delays == [2.0]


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
        service._get_provider = lambda agent_name=None: type(
            "Provider",
            (),
            {"generate": lambda self, prompt, system_prompt, schema: '{"value": '},
        )()
        service.generate_structured("Prompt", _Output, max_retries=0)

    assert len(str(exc_info.value)) < 700


def test_llm_service_rejects_schema_validation_failure():
    service = LLMService(api_key="mock_key")
    service._get_provider = lambda agent_name=None: type(
        "Provider",
        (),
        {"generate": lambda self, prompt, system_prompt, schema: '{"other": "value"}'},
    )()

    with pytest.raises(LLMExecutionError, match="did not match expected schema"):
        service.generate_structured("Prompt", _Output, max_retries=0)


@pytest.mark.parametrize(
    "raw_response",
    [
        '{"files":[{"path":"app.py","language":"python","purpose":"entry","content":"def main(): pass"}]}',
        '{"project_summary":"Missing files"}',
        '{"project_summary":"Empty files","files":[]}',
        '{"project_summary":"Empty content","files":[{"path":"app.py","language":"python","purpose":"entry","content":"  "}]}',
        '{"project_summary":',
    ],
)
def test_llm_service_rejects_invalid_developer_output(raw_response, monkeypatch):
    service = LLMService(api_key="mock_key")
    provider = _SequenceProvider([raw_response])
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)
    monkeypatch.setattr("app.services.llm_service.time.sleep", lambda *_: None)

    with pytest.raises(LLMExecutionError):
        service.generate_structured(
            "Generate a project.",
            DeveloperOutput,
            max_retries=0,
        )

    assert provider.calls == 1


def test_llm_service_retries_invalid_structured_output(monkeypatch):
    service = LLMService(api_key="mock_key")
    provider = _SequenceProvider(["not JSON", '{"value": "ok"}'])
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)

    result = service.generate_structured("Prompt", _Output, max_retries=1)

    assert result.value == "ok"
    assert provider.calls == 2
    assert delays == [0.5]


def test_openai_compatible_provider_requires_api_key(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "LLM_PROVIDER", "openai-compatible")
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    monkeypatch.setattr(settings, "LLM_BASE_URL", "https://provider.example/v1")
    monkeypatch.setattr(settings, "LLM_MODEL", "configured-model")

    service = LLMService()
    with pytest.raises(LLMConfigurationError, match="requires LLM_API_KEY"):
        service._get_provider()


@pytest.mark.parametrize("status_code", [429, 500, 502, 503, 504])
def test_llm_service_retries_configured_transient_statuses(status_code, monkeypatch):
    service = LLMService(api_key="mock_key")

    class _TransientError(Exception):
        def __init__(self):
            super().__init__(f"{status_code} temporary provider failure")
            self.status_code = status_code

    provider = _SequenceProvider([_TransientError(), '{"value": "ok"}'])
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)
    monkeypatch.setattr("app.services.llm_service.random.uniform", lambda *_: 0.0)

    result = service.generate_structured("Prompt", _Output)

    assert result.value == "ok"
    assert provider.calls == 2
    assert len(delays) == 1


def test_llm_service_retries_repeated_503_with_exponential_jitter(monkeypatch):
    service = LLMService(api_key="mock_key")

    class _ServiceUnavailable(Exception):
        status_code = 503

    provider = _SequenceProvider([
        _ServiceUnavailable("503 UNAVAILABLE"),
        _ServiceUnavailable("503 UNAVAILABLE"),
        '{"value": "ok"}',
    ])
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)
    monkeypatch.setattr(
        "app.services.llm_service.random.uniform",
        lambda lower, upper: upper,
    )

    result = service.generate_structured("Prompt", _Output)

    assert result.value == "ok"
    assert provider.calls == 3
    assert delays == [0.75, 1.25]


def test_llm_service_respects_retry_after(monkeypatch):
    service = LLMService(api_key="mock_key")

    class _RetryAfterError(Exception):
        status_code = 429

        def __init__(self):
            super().__init__("429 resource exhausted")
            self.response = type(
                "Response",
                (),
                {"headers": {"Retry-After": "7"}},
            )()

    provider = _SequenceProvider([_RetryAfterError(), '{"value": "ok"}'])
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)

    result = service.generate_structured("Prompt", _Output)

    assert result.value == "ok"
    assert delays == [7.0]


@pytest.mark.parametrize("status_code", [408, 409])
def test_llm_service_retries_request_timeout_and_conflict(status_code, monkeypatch):
    service = LLMService(api_key="mock_key")

    class _RetryableError(Exception):
        def __init__(self):
            super().__init__(f"HTTP {status_code}")
            self.status_code = status_code

    provider = _SequenceProvider([_RetryableError(), '{"value": "ok"}'])
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)

    result = service.generate_structured("Prompt", _Output)

    assert result.value == "ok"
    assert provider.calls == 2
    assert len(delays) == 1


def test_llm_service_enforces_hard_retry_limit(monkeypatch):
    service = LLMService(api_key="mock_key")
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", LLM_MAX_RETRY_LIMIT + 10)

    class _UnavailableError(Exception):
        status_code = 503

    provider = _SequenceProvider([_UnavailableError("503") for _ in range(LLM_MAX_RETRY_LIMIT + 2)])
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)

    with pytest.raises(LLMExecutionError):
        service.generate_structured("Prompt", _Output, max_retries=LLM_MAX_RETRY_LIMIT + 10)

    assert provider.calls == LLM_MAX_RETRY_LIMIT + 1
    assert len(delays) == LLM_MAX_RETRY_LIMIT


@pytest.mark.parametrize("status_code", [400, 401, 403, 404, 422])
def test_llm_service_does_not_retry_permanent_http_errors(status_code, monkeypatch):
    service = LLMService(api_key="mock_key")

    class _PermanentError(Exception):
        def __init__(self):
            super().__init__(f"{status_code} permanent request failure")
            self.status_code = status_code

    provider = _SequenceProvider([_PermanentError()])
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)

    with pytest.raises(LLMExecutionError):
        service.generate_structured("Prompt", _Output)

    assert provider.calls == 1
    assert delays == []


@pytest.mark.parametrize("message", [
    "[SSL: UNEXPECTED_EOF_WHILE_READING] EOF occurred in violation of protocol (_ssl.c:1028)",
    "unexpected_eof_while_reading",
])
def test_llm_service_treats_ssl_eof_as_transient(message):
    assert LLMService._is_transient_error(RuntimeError(message))


def test_llm_service_does_not_retry_certificate_verification_failure():
    error = RuntimeError("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed")
    assert not LLMService._is_transient_error(error)


@pytest.mark.parametrize(
    "response",
    [
        '{"output":{"value":"ok"}}',
        '{"result":"{\\"value\\":\\"ok\\"}"}',
        '{"data":{"value":"ok"}}',
        '{"response":{"value":"ok"}}',
    ],
)
def test_llm_service_unwraps_supported_json_envelopes(response, monkeypatch):
    service = LLMService(api_key="mock_key")
    provider = _SequenceProvider([response])
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)

    result = service.generate_structured("Prompt", _Output, max_retries=0)

    assert result.value == "ok"


@pytest.mark.parametrize(
    "response",
    [
        '{"value": 7}',
        '{"value":"ok","unexpected":true}',
    ],
)
def test_llm_service_rejects_wrong_types_and_extra_fields(response, monkeypatch):
    service = LLMService(api_key="mock_key")
    provider = _SequenceProvider([response])
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)

    with pytest.raises(LLMExecutionError, match="did not match expected schema"):
        service.generate_structured("Prompt", _Output, max_retries=0)


def test_openai_compatible_provider_collects_multiple_text_parts():
    class MultipartResponse(_Response):
        def json(self):
            return {
                "choices": [{
                    "finish_reason": "stop",
                    "message": {
                        "content": [
                            {"type": "text", "text": '{"value":'},
                            {"type": "output_text", "text": '"ok"}'},
                        ]
                    },
                }]
            }

    class MultipartClient(_MockClient):
        def post(self, url, headers, json):
            self.calls.append((url, headers, json))
            return MultipartResponse()

    provider = OpenAICompatibleProvider(
        api_key="test-key",
        base_url="https://provider.example/v1",
        model="configured-model",
        timeout_seconds=5,
        client=MultipartClient(),
    )

    assert json.loads(provider.generate("prompt", "system", _Output.model_json_schema())) == {
        "value": "ok"
    }


def test_gemini_provider_retries_output_token_limit(monkeypatch):
    class FakeConfig:
        def __init__(self, **kwargs):
            self.values = kwargs
            self.response_json_schema = kwargs.get("response_json_schema")

    class FakeTypes:
        GenerateContentConfig = FakeConfig

    class Response:
        def __init__(self, finish_reason, text):
            self.candidates = [
                type(
                    "Candidate",
                    (),
                    {
                        "finish_reason": finish_reason,
                        "content": type(
                            "Content",
                            (),
                            {"parts": [type("Part", (), {"text": text})()]},
                        )(),
                    },
                )()
            ]

    class Models:
        def __init__(self):
            self.responses = iter([
                Response("MAX_TOKENS", '{"value":'),
                Response("STOP", '{"value":"ok"}'),
            ])

        def generate_content(self, **kwargs):
            self.config = kwargs["config"]
            return next(self.responses)

    class Client:
        def __init__(self):
            self.models = Models()

    import sys
    import types as python_types

    genai_module = python_types.ModuleType("google.genai")
    genai_module.types = FakeTypes
    monkeypatch.setitem(sys.modules, "google.genai", genai_module)

    client = Client()
    provider = GeminiProvider(client, "test-model", 100)
    service = LLMService(api_key="mock-key")
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)
    monkeypatch.setattr("app.services.llm_service.time.sleep", lambda *_: None)

    result = service.generate_structured("Prompt", _Output, max_retries=1)

    assert result.value == "ok"
    assert client.models.config.response_json_schema == _Output.model_json_schema()


def test_gemini_provider_collects_multiple_response_parts(monkeypatch):
    class FakeConfig:
        def __init__(self, **kwargs):
            self.values = kwargs

    class FakeTypes:
        GenerateContentConfig = FakeConfig

    class Response:
        candidates = [
            type(
                "Candidate",
                (),
                {
                    "finish_reason": "STOP",
                    "content": type(
                        "Content",
                        (),
                        {"parts": [
                            type("Part", (), {"text": '{"value":'})(),
                            type("Part", (), {"text": '"ok"}'})(),
                        ]},
                    )(),
                },
            )()
        ]

        @property
        def text(self):
            raise ValueError("text convenience property unavailable")

    class Models:
        def generate_content(self, **kwargs):
            self.config = kwargs["config"]
            return Response()

    class Client:
        def __init__(self):
            self.models = Models()

    import sys
    import types as python_types

    genai_module = python_types.ModuleType("google.genai")
    genai_module.types = FakeTypes
    monkeypatch.setitem(sys.modules, "google.genai", genai_module)

    client = Client()
    provider = GeminiProvider(client, "test-model", 100)
    raw = provider.generate("prompt", "system", _Output.model_json_schema())

    assert json.loads(raw) == {"value": "ok"}
    assert client.models.config.values["response_json_schema"] == _Output.model_json_schema()


def test_llm_service_retries_and_exhausts_repeated_503_responses(monkeypatch):
    class ServiceUnavailable(Exception):
        status_code = 503

    provider = _SequenceProvider([
        ServiceUnavailable("503 UNAVAILABLE"),
        ServiceUnavailable("503 UNAVAILABLE"),
        ServiceUnavailable("503 UNAVAILABLE"),
    ])
    service = LLMService(api_key="mock_key")
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)
    monkeypatch.setattr("app.services.llm_service.time.sleep", lambda *_: None)

    with pytest.raises(LLMExecutionError) as exc_info:
        service.generate_structured("Prompt", _Output, max_retries=2)

    assert provider.calls == 3
    assert exc_info.value.status_code == 503
    assert "temporarily unavailable (HTTP 503)" in str(exc_info.value)


def test_llm_service_respects_retry_after_on_503(monkeypatch):
    class ServiceUnavailable(Exception):
        status_code = 503

        def __init__(self):
            super().__init__("503 UNAVAILABLE")
            self.response = type(
                "Response",
                (),
                {"headers": {"Retry-After": "4"}},
            )()

    provider = _SequenceProvider([ServiceUnavailable(), '{"value":"ok"}'])
    service = LLMService(api_key="mock_key")
    monkeypatch.setattr(service, "_get_provider", lambda agent_name=None: provider)
    delays = []
    monkeypatch.setattr("app.services.llm_service.time.sleep", delays.append)

    result = service.generate_structured("Prompt", _Output)

    assert result.value == "ok"
    assert delays == [4.0]
