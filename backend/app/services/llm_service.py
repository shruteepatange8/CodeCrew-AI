import json
import logging
import os
import re
import time
import random
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone
from typing import Any, Optional, Protocol, Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
LLM_MAX_RETRY_LIMIT = 8


class LLMServiceError(Exception):
    """Base exception for LLM Service failures."""


class LLMConfigurationError(LLMServiceError):
    """Raised when LLM API keys or configuration are missing."""


class LLMExecutionError(LLMServiceError):
    """Raised when LLM API calls or response parsing fail."""
    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        retry_after: Optional[float] = None,
        permanent: bool = False,
    ):
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after
        self.permanent = permanent


class LLMInvalidResponseError(LLMExecutionError):
    """Raised when a provider returns a response that needs structured recovery."""


class Provider(Protocol):
    def generate(self, prompt: str, system_prompt: str, schema: dict[str, Any]) -> str:
        """Generate a JSON document as text."""


class GeminiProvider:
    """Google Gemini implementation retained for backwards compatibility."""

    def __init__(self, client: Any, model: str, max_output_tokens: int):
        self.client = client
        self.model = model
        self.max_output_tokens = max_output_tokens

    def generate(self, prompt: str, system_prompt: str, schema: dict[str, Any]) -> str:
        try:
            from google.genai import types

            config = types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_json_schema=schema,
                temperature=0.2,
                max_output_tokens=self.max_output_tokens,
            )
            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=config,
            )
            candidates = getattr(response, "candidates", None) or []
            if candidates:
                finish_reason = getattr(candidates[0], "finish_reason", None)
                finish_reason = getattr(finish_reason, "name", finish_reason)
                finish_reason = str(finish_reason).rsplit(".", 1)[-1].upper()
                if finish_reason == "MAX_TOKENS":
                    raise LLMInvalidResponseError(
                        "Gemini response reached the configured output token limit."
                    )
                if finish_reason in {
                    "SAFETY",
                    "RECITATION",
                    "BLOCKLIST",
                    "PROHIBITED_CONTENT",
                    "SPII",
                    "IMAGE_SAFETY",
                    "MODEL_ARMOR",
                }:
                    raise LLMExecutionError(
                        f"Gemini response was blocked ({finish_reason}).",
                        permanent=True,
                    )

                parts = getattr(getattr(candidates[0], "content", None), "parts", None) or []
                text_parts = [
                    part.text
                    for part in parts
                    if isinstance(getattr(part, "text", None), str)
                ]
                if text_parts:
                    return "".join(text_parts).strip()

            try:
                text = response.text
            except (AttributeError, ValueError):
                text = ""
            return text.strip() if isinstance(text, str) else ""
        except ImportError as exc:
            raise LLMConfigurationError(
                "The 'google-genai' package is required for the Gemini provider."
            ) from exc


class OpenAICompatibleProvider:
    """Provider for APIs implementing the OpenAI chat-completions contract."""

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        timeout_seconds: float,
        client: Optional[Any] = None,
    ):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.client = client

    @staticmethod
    def _parse_retry_after(value: Optional[str]) -> Optional[float]:
        if not value:
            return None
        value = value.strip()
        try:
            seconds = float(value)
            return max(0.0, seconds)
        except ValueError:
            try:
                retry_time = parsedate_to_datetime(value)
                if retry_time.tzinfo is None:
                    retry_time = retry_time.replace(tzinfo=timezone.utc)
                return max(0.0, (retry_time - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                return None

    def generate(self, prompt: str, system_prompt: str, schema: dict[str, Any]) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        client = self.client or httpx.Client(timeout=httpx.Timeout(self.timeout_seconds))
        owns_client = self.client is None
        try:
            response = client.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
            )
            if response.status_code in (401, 403):
                raise LLMExecutionError(
                    "OpenAI-compatible API authentication failed.",
                    status_code=response.status_code,
                    permanent=True,
                )
            if response.status_code >= 400:
                retry_after_header = response.headers.get("Retry-After")
                raise LLMExecutionError(
                    f"OpenAI-compatible API error {response.status_code}.",
                    status_code=response.status_code,
                    retry_after=OpenAICompatibleProvider._parse_retry_after(retry_after_header),
                    permanent=response.status_code not in {429, 500, 502, 503, 504},
                )
            response_payload = response.json()
            try:
                choice = response_payload["choices"][0]
                message = choice["message"]
            except (KeyError, IndexError, TypeError) as exc:
                raise LLMInvalidResponseError(
                    "OpenAI-compatible API response contained no assistant content."
                ) from exc

            finish_reason = str(choice.get("finish_reason") or "").lower()
            if finish_reason == "length":
                raise LLMInvalidResponseError(
                    "OpenAI-compatible response reached the configured output token limit."
                )
            if finish_reason in {"content_filter", "refusal"} or message.get("refusal"):
                raise LLMExecutionError(
                    "OpenAI-compatible provider refused the structured response.",
                    permanent=True,
                )

            content = message.get("content")
            if isinstance(content, list):
                content = "".join(
                    part.get("text", "")
                    for part in content
                    if isinstance(part, dict)
                    and part.get("type") in {"text", "output_text"}
                    and isinstance(part.get("text", ""), str)
                )
            return content.strip() if isinstance(content, str) else ""
        finally:
            if owns_client:
                client.close()


class LLMService:
    """Provider-independent structured-output service used by all agents."""

    _AGENT_GEMINI_KEY_ENV = {
        "Planner": "GEMINI_API_KEY",
        "Developer": "GEMINI_API_KEY",
        "Architect": "GEMINI_API_KEY_2",
        "Testing": "GEMINI_API_KEY_2",
        "Reviewer": "GEMINI_API_KEY_3",
        "Debugger": "GEMINI_API_KEY_3",
        "Documentation": "GEMINI_API_KEY_4",
        "Deployment": "GEMINI_API_KEY_4",
    }

    def __init__(self, api_key: Optional[str] = None, model_name: Optional[str] = None):
        self._custom_api_key = api_key
        self._custom_model_name = model_name
        self._genai_clients = {}

    @property
    def provider_name(self) -> str:
        return (getattr(settings, "LLM_PROVIDER", None) or "gemini").strip().lower()

    @property
    def api_key(self) -> str:
        if self._custom_api_key is not None:
            return self._custom_api_key
        if self.provider_name in {"openai", "openai-compatible", "openai_compatible"}:
            return (getattr(settings, "LLM_API_KEY", None) or os.getenv("LLM_API_KEY") or "").strip()
        for candidate in (
            getattr(settings, "GEMINI_API_KEY", None),
            os.getenv("GEMINI_API_KEY"),
            os.getenv("GOOGLE_API_KEY"),
        ):
            if candidate and candidate.strip():
                return candidate.strip()
        return ""

    @property
    def model_name(self) -> str:
        if self._custom_model_name is not None:
            return self._custom_model_name
        if self.provider_name in {"openai", "openai-compatible", "openai_compatible"}:
            return (getattr(settings, "LLM_MODEL", None) or os.getenv("LLM_MODEL") or "").strip()
        return (
            getattr(settings, "GEMINI_MODEL", None)
            or os.getenv("GEMINI_MODEL")
            or "gemini-3.8-flash"
        ).strip()

    @property
    def is_configured(self) -> bool:
        if self.provider_name in {"openai", "openai-compatible", "openai_compatible"}:
            return bool(
                self.api_key
                and self.model_name
                and (getattr(settings, "LLM_BASE_URL", None) or os.getenv("LLM_BASE_URL"))
            )
        return bool(self.api_key and "your_gemini_api_key" not in self.api_key)

    @classmethod
    def _gemini_key_env_for_agent(cls, agent_name: Optional[str]) -> str:
        return cls._AGENT_GEMINI_KEY_ENV.get(agent_name or "", "GEMINI_API_KEY")

    def _gemini_api_key_for_agent(self, agent_name: Optional[str]) -> tuple[str, str]:
        if self._custom_api_key is not None:
            return self._custom_api_key.strip(), "custom"

        key_env = self._gemini_key_env_for_agent(agent_name)
        candidate = getattr(settings, key_env, None)
        if not candidate or not candidate.strip():
            candidate = os.getenv(key_env)
        if (
            candidate
            and candidate.strip()
            and "your_gemini_api_key" not in candidate
        ):
            return candidate.strip(), key_env

        return self.api_key, "GEMINI_API_KEY"

    def _get_genai_client(self, agent_name: Optional[str] = None):
        api_key, key_slot = self._gemini_api_key_for_agent(agent_name)
        if not api_key or "your_gemini_api_key" in api_key:
            key_env = self._gemini_key_env_for_agent(agent_name)
            configured_key = (
                key_env
                if key_env == "GEMINI_API_KEY"
                else f"{key_env} or GEMINI_API_KEY"
            )
            raise LLMConfigurationError(
                f"Gemini API Key is missing. Set {configured_key} in backend/.env."
            )
        if key_slot in self._genai_clients:
            return self._genai_clients[key_slot]

        try:
            from google import genai
            from google.genai import types

            client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(
                    timeout=int(settings.GEMINI_TIMEOUT_SECONDS * 1000)
                ),
            )
            self._genai_clients[key_slot] = client
            return client
        except ImportError as exc:
            raise LLMConfigurationError(
                "The 'google-genai' package is required for the Gemini provider."
            ) from exc

    def _get_provider(self, agent_name: Optional[str] = None) -> Provider:
        provider = self.provider_name
        if provider in {"openai", "openai-compatible", "openai_compatible"}:
            base_url = (
                getattr(settings, "LLM_BASE_URL", None)
                or os.getenv("LLM_BASE_URL")
                or ""
            ).strip()
            if not self.is_configured or not base_url:
                raise LLMConfigurationError(
                    "OpenAI-compatible provider requires LLM_API_KEY, LLM_BASE_URL, and LLM_MODEL."
                )
            return OpenAICompatibleProvider(
                api_key=self.api_key,
                base_url=base_url,
                model=self.model_name,
                timeout_seconds=settings.GEMINI_TIMEOUT_SECONDS,
            )
        if provider != "gemini":
            raise LLMConfigurationError(
                f"Unsupported LLM_PROVIDER '{provider}'. Use 'gemini' or 'openai-compatible'."
            )
        return GeminiProvider(
            client=self._get_genai_client(agent_name),
            model=self.model_name,
            max_output_tokens=settings.GEMINI_MAX_OUTPUT_TOKENS,
        )

    @staticmethod
    def _extract_status_code(error: Exception) -> Optional[int]:
        for candidate in (
            getattr(error, "status_code", None),
            getattr(error, "status", None),
            getattr(error, "code", None),
            getattr(error, "http_status", None),
        ):
            if isinstance(candidate, int):
                return candidate
            if isinstance(candidate, str):
                match = re.search(
                    r"\b(408|409|429|500|502|503|504|400|401|403|404|422)\b",
                    candidate,
                )
                if match:
                    return int(match.group(1))

        response = getattr(error, "response", None)
        status_code = getattr(response, "status_code", None)
        if isinstance(status_code, int):
            return status_code

        match = re.search(
            r"\b(?:HTTP(?: status)?|status(?: code)?|code)?\s*[:=]?\s*"
            r"(408|409|429|500|502|503|504|400|401|403|404|422)\b",
            str(error),
            re.I,
        )
        return int(match.group(1)) if match else None

    @classmethod
    def _extract_retry_after(cls, error: Exception) -> Optional[float]:
        for container in (
            error,
            getattr(error, "response", None),
            getattr(getattr(error, "response", None), "headers", None),
        ):
            if container is None:
                continue
            headers = getattr(container, "headers", None)
            if headers:
                value = headers.get("Retry-After") or headers.get("retry-after")
                parsed = OpenAICompatibleProvider._parse_retry_after(value)
                if parsed is not None:
                    return parsed
        return getattr(error, "retry_after", None)

    @classmethod
    def _is_transient_error(cls, error: Exception) -> bool:
        if getattr(error, "permanent", False):
            return False
        status_code = cls._extract_status_code(error)
        if status_code is not None:
            return status_code in {408, 409, 429, 500, 502, 503, 504}
        combined = " ".join(
            [
                str(error).lower(),
                *(str(getattr(error, attr, "")).lower()
                  for attr in ("code", "status_code", "status", "http_status")),
            ]
        )
        return any(
            marker in combined
            for marker in (
                "408",
                "409",
                "503",
                "unavailable",
                "service unavailable",
                "429",
                "resource_exhausted",
                "rate limit",
                "timed out",
                "timeout",
                "connecttimeout",
                "connection",
                "disconnect",
                "remoteprotocolerror",
                "connection reset",
                "handshake",
                "unexpected_eof_while_reading",
                "eof occurred in violation of protocol",
                "ssl_error_eof",
            )
        )

    @staticmethod
    def _safe_response_diagnostic(raw_text: str, limit: int = 500) -> str:
        """Return a bounded diagnostic without echoing likely credentials."""
        diagnostic = raw_text[:limit].replace("\x00", "")
        diagnostic = re.sub(
            r"(?i)(api[_-]?key|authorization|bearer|token|secret|password)"
            r"(\s*[:=]\s*)[^\s,;}\]]+",
            r"\1\2[redacted]",
            diagnostic,
        )
        if len(raw_text) > limit:
            diagnostic += "..."
        return diagnostic

    @staticmethod
    def _agent_name_for_model(response_model: Type[BaseModel]) -> str:
        model_name = response_model.__name__
        mapping = {
            "ProjectPlan": "Planner",
            "ArchitecturePlan": "Architect",
            "DeveloperOutput": "Developer",
            "TestingOutput": "Testing",
            "DebuggerResult": "Debugger",
            "ReviewOutput": "Reviewer",
            "DocumentationOutput": "Documentation",
            "DeploymentOutput": "Deployment",
        }
        return mapping.get(model_name, "LLM")

    @staticmethod
    def _friendly_execution_error(
        error: Exception,
        status_code: Optional[int],
        retry_after: Optional[float] = None,
    ) -> LLMExecutionError:
        if status_code == 429:
            message = "The LLM API rate limit was reached. Please retry the failed agent in a moment."
        elif status_code == 408:
            message = "The LLM API request timed out (HTTP 408). Please retry the failed agent."
        elif status_code == 409:
            message = "The LLM API request conflicted (HTTP 409). Please retry the failed agent."
        elif status_code in {500, 502, 503, 504}:
            message = (
                f"The LLM API is temporarily unavailable (HTTP {status_code}). "
                "Please retry the failed agent shortly."
            )
        elif status_code is not None:
            message = f"LLM API request failed (HTTP {status_code})."
        else:
            message = "LLM API request failed due to a provider or network error."
        return LLMExecutionError(
            message,
            status_code=status_code,
            retry_after=retry_after,
            permanent=status_code is not None and status_code not in {
                408, 409, 429, 500, 502, 503, 504,
            },
        )

    @classmethod
    def _extract_json(cls, raw_text: str) -> Any:
        """Extract one strict JSON document from common LLM response wrappers."""
        if not isinstance(raw_text, str) or not raw_text.strip():
            raise json.JSONDecodeError("response was empty", raw_text or "", 0)

        text = raw_text.strip()
        decoder = json.JSONDecoder()
        for index, character in enumerate(text):
            if character not in "{[":
                continue
            try:
                value, _ = decoder.raw_decode(text[index:])
                return value
            except json.JSONDecodeError:
                continue
        raise json.JSONDecodeError("no valid JSON object or array found", text, 0)

    @classmethod
    def _unwrap_json_envelope(
        cls,
        value: Any,
        response_model: Type[BaseModel],
    ) -> Any:
        envelope_keys = ("output", "result", "data", "response", "content", "payload")
        model_fields = set(response_model.model_fields)
        required_fields = {
            name
            for name, field in response_model.model_fields.items()
            if field.is_required()
        }

        for _ in range(3):
            if not isinstance(value, dict):
                return value
            if required_fields and required_fields.issubset(value):
                return value

            wrapped = next(
                (
                    value[key]
                    for key in envelope_keys
                    if key in value and isinstance(value[key], (dict, list, str))
                ),
                None,
            )
            if wrapped is None:
                return value
            if isinstance(wrapped, str):
                try:
                    wrapped = cls._extract_json(wrapped)
                except json.JSONDecodeError:
                    return value
            if not isinstance(wrapped, (dict, list)):
                return value
            if (
                isinstance(wrapped, dict)
                and model_fields.intersection(wrapped)
            ) or not model_fields.intersection(value):
                value = wrapped
                continue
            return value
        return value

    def generate_structured(
        self,
        prompt: str,
        response_model: Type[T],
        system_instruction: Optional[str] = None,
        max_retries: int = 3,
    ) -> T:
        agent_name = self._agent_name_for_model(response_model)
        provider = self._get_provider(agent_name)
        schema = response_model.model_json_schema()
        system_prompt = (
            f"{system_instruction or 'You are an expert software engineering AI assistant.'}\n\n"
            "CRITICAL INSTRUCTION: Respond only with valid JSON conforming strictly to this "
            f"JSON Schema:\n```json\n{json.dumps(schema, indent=2)}\n```\n"
            "Return ONLY the JSON value. Do not include Markdown, code fences, explanations, "
            "comments, or any text before or after the JSON."
        )
        full_prompt = f"{prompt}\n\nReturn strictly JSON matching the required schema."
        configured_retries = max(0, int(getattr(settings, "LLM_MAX_RETRIES", 3)))
        retry_count = min(
            max(max_retries, 0),
            configured_retries,
            LLM_MAX_RETRY_LIMIT,
        )
        retry_base_delay = max(
            0.0, float(getattr(settings, "LLM_RETRY_BASE_DELAY_SECONDS", 0.5))
        )
        retry_max_delay = max(
            0.0, float(getattr(settings, "LLM_RETRY_MAX_DELAY_SECONDS", 15.0))
        )

        def retry_delay(
            attempt: int,
            retry_after=None,
            status_code=None,
            jitter: bool = True,
        ) -> float:
            if retry_after is not None:
                return min(120.0, max(0.0, float(retry_after)))

            if status_code == 429:
                delay = min(60.0, 10.0 * (2 ** (attempt - 1)))
                if jitter:
                    delay = min(60.0, delay + random.uniform(0.0, 1.0))
                return delay

            delay = min(retry_max_delay, retry_base_delay * (2 ** (attempt - 1)))
            if jitter:
                delay = min(retry_max_delay, delay + random.uniform(0.0, 0.25))
            return delay

        retry_feedback = ""
        last_exception: Optional[LLMExecutionError] = None

        for attempt in range(1, retry_count + 2):
            raw_text = ""
            try:
                attempt_prompt = full_prompt
                if attempt > 1:
                    attempt_prompt += (
                        "\n\nThe previous response was not valid structured output. "
                        "Return ONLY one valid JSON value matching the schema exactly. "
                        "Do not include Markdown, explanations, comments, or trailing text."
                    )
                    if retry_feedback:
                        attempt_prompt += (
                            "\n\nSpecific correction required:\n" + retry_feedback
                        )
                logger.info(
                    "LLM request started (agent=%s, provider=%s, model=%s, attempt=%s/%s, status=http_pending)",
                    agent_name,
                    self.provider_name,
                    self.model_name,
                    attempt,
                    retry_count + 1,
                )
                raw_text = provider.generate(attempt_prompt, system_prompt, schema)
                parsed = self._extract_json(raw_text)
                parsed = self._unwrap_json_envelope(parsed, response_model)
                validated = response_model.model_validate(
                    parsed,
                    strict=True,
                    extra="forbid",
                )
                logger.info(
                    "LLM request succeeded (agent=%s, provider=%s, model=%s, attempt=%s/%s, status=200)",
                    agent_name,
                    self.provider_name,
                    self.model_name,
                    attempt,
                    retry_count + 1,
                )
                return validated
            except json.JSONDecodeError as exc:
                last_exception = LLMExecutionError(
                    "LLM returned invalid JSON response "
                    f"(attempt {attempt}): {exc.msg}. "
                    f"Diagnostic: {self._safe_response_diagnostic(raw_text)}"
                )
                retry_feedback = (
                    f"The previous response was invalid JSON: {exc.msg}. "
                    "Correct the JSON syntax and return the complete required object."
                )
                logger.warning(
                    "LLM structured response failed (agent=%s, provider=%s, model=%s, attempt=%s/%s, status=invalid_json)",
                    agent_name,
                    self.provider_name,
                    self.model_name,
                    attempt,
                    retry_count + 1,
                )
            except ValidationError as exc:
                validation_details = exc.errors(include_input=False)
                validation_summary = "; ".join(
                    f"{'.'.join(str(part) for part in error.get('loc', ())) or 'response'}: "
                    f"{error.get('msg', 'invalid value')}"
                    for error in validation_details[:10]
                )
                last_exception = LLMExecutionError(
                    f"LLM output did not match expected schema '{response_model.__name__}' "
                    f"(attempt {attempt}): {validation_summary}"
                )
                retry_feedback = (
                    f"The previous JSON failed the {response_model.__name__} schema. "
                    f"Validation errors: {validation_summary}. "
                    "Correct every listed issue. Include all required fields with "
                    "the correct types and return the complete JSON object."
                )
                logger.warning(
                    "LLM structured response failed "
                    "(agent=%s, provider=%s, model=%s, attempt=%s/%s, "
                    "status=schema_validation, schema=%s, validation_errors=%s)",
                    agent_name,
                    self.provider_name,
                    self.model_name,
                    attempt,
                    retry_count + 1,
                    response_model.__name__,
                    validation_details[:10],
                )
            except LLMInvalidResponseError as exc:
                last_exception = LLMExecutionError(
                    f"LLM returned an incomplete structured response "
                    f"(attempt {attempt}): {exc}"
                )
                retry_feedback = (
                    f"The previous response was incomplete: {exc}. "
                    "Return the complete object within the configured output limit."
                )
                logger.warning(
                    "LLM structured response was incomplete "
                    "(agent=%s, provider=%s, model=%s, attempt=%s/%s)",
                    agent_name,
                    self.provider_name,
                    self.model_name,
                    attempt,
                    retry_count + 1,
                )
            except LLMConfigurationError:
                raise
            except Exception as exc:
                status_code = self._extract_status_code(exc)
                retry_after = self._extract_retry_after(exc)
                last_exception = self._friendly_execution_error(exc, status_code, retry_after)
                logger.warning(
                    "LLM API failure (agent=%s, provider=%s, model=%s, attempt=%s/%s, status=%s)",
                    agent_name,
                    self.provider_name,
                    self.model_name,
                    attempt,
                    retry_count + 1,
                    status_code or "unknown",
                )
                if not self._is_transient_error(exc) or attempt > retry_count:
                    logger.error(
                        "LLM API final failure (agent=%s, provider=%s, model=%s, attempt=%s/%s, status=%s)",
                        agent_name,
                        self.provider_name,
                        self.model_name,
                        attempt,
                        retry_count + 1,
                        status_code or "unknown",
                    )
                    break
                delay = retry_delay(attempt, retry_after, status_code)
                logger.warning(
                    "LLM transient error; retry scheduled (agent=%s, provider=%s, model=%s, "
                    "attempt=%s/%s, status=%s, retry_delay=%.2fs)",
                    agent_name,
                    self.provider_name,
                    self.model_name,
                    attempt,
                    retry_count + 1,
                    status_code or "unknown",
                    delay,
                )
                time.sleep(delay)
                continue

            if attempt <= retry_count:
                delay = retry_delay(attempt, jitter=False)
                logger.warning(
                    "LLM structured output was invalid; retrying (agent=%s, provider=%s, model=%s, "
                    "attempt=%s/%s, status=invalid_output, retry_delay=%.2fs)",
                    agent_name,
                    self.provider_name,
                    self.model_name,
                    attempt,
                    retry_count + 1,
                    delay,
                )
                time.sleep(delay)

        assert last_exception is not None
        logger.error(
            "LLM final failure (agent=%s, provider=%s, model=%s, attempts=%s, status=invalid_output)",
            agent_name,
            self.provider_name,
            self.model_name,
            retry_count + 1,
        )
        raise last_exception


llm_service = LLMService()
