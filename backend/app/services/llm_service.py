import json
import logging
import os
import re
import time
from typing import Any, Optional, Protocol, Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import settings

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LLMServiceError(Exception):
    """Base exception for LLM Service failures."""


class LLMConfigurationError(LLMServiceError):
    """Raised when LLM API keys or configuration are missing."""


class LLMExecutionError(LLMServiceError):
    """Raised when LLM API calls or response parsing fail."""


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
                temperature=0.2,
                max_output_tokens=self.max_output_tokens,
            )
            response = self.client.models.generate_content(
                model=self.model,
                contents=prompt,
                config=config,
            )
            return response.text.strip()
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
                raise LLMExecutionError("OpenAI-compatible API authentication failed.")
            if response.status_code >= 400:
                raise LLMExecutionError(
                    f"OpenAI-compatible API error {response.status_code}: {response.text[:400]}"
                )
            response_payload = response.json()
            try:
                content = response_payload["choices"][0]["message"]["content"]
            except (KeyError, IndexError, TypeError) as exc:
                raise LLMExecutionError(
                    "OpenAI-compatible API response contained no assistant content."
                ) from exc
            if not isinstance(content, str) or not content.strip():
                raise LLMExecutionError("OpenAI-compatible API returned empty assistant content.")
            return content.strip()
        finally:
            if owns_client:
                client.close()


class LLMService:
    """Provider-independent structured-output service used by all agents."""

    def __init__(self, api_key: Optional[str] = None, model_name: Optional[str] = None):
        self._custom_api_key = api_key
        self._custom_model_name = model_name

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

    def _get_genai_client(self):
        if not self.is_configured:
            raise LLMConfigurationError(
                "Gemini API Key is missing. Set GEMINI_API_KEY in backend/.env."
            )
        try:
            from google import genai
            from google.genai import types

            return genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(
                    timeout=int(settings.GEMINI_TIMEOUT_SECONDS * 1000)
                ),
            )
        except ImportError as exc:
            raise LLMConfigurationError(
                "The 'google-genai' package is required for the Gemini provider."
            ) from exc

    def _get_provider(self) -> Provider:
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
            client=self._get_genai_client(),
            model=self.model_name,
            max_output_tokens=settings.GEMINI_MAX_OUTPUT_TOKENS,
        )

    @staticmethod
    def _is_transient_error(error: Exception) -> bool:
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
                "handshake",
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

    def generate_structured(
        self,
        prompt: str,
        response_model: Type[T],
        system_instruction: Optional[str] = None,
        max_retries: int = 3,
    ) -> T:
        provider = self._get_provider()
        schema = response_model.model_json_schema()
        system_prompt = (
            f"{system_instruction or 'You are an expert software engineering AI assistant.'}\n\n"
            "CRITICAL INSTRUCTION: Respond only with valid JSON conforming strictly to this "
            f"JSON Schema:\n```json\n{json.dumps(schema, indent=2)}\n```\n"
            "Return ONLY the JSON value. Do not include Markdown, code fences, explanations, "
            "comments, or any text before or after the JSON."
        )
        full_prompt = f"{prompt}\n\nReturn strictly JSON matching the required schema."
        retry_count = min(max(max_retries, 0), 3)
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
                logger.info(
                    "LLM request started (provider=%s, model=%s, attempt=%s/%s)",
                    self.provider_name,
                    self.model_name,
                    attempt,
                    retry_count + 1,
                )
                raw_text = provider.generate(attempt_prompt, system_prompt, schema)
                parsed = self._extract_json(raw_text)
                return response_model.model_validate(parsed)
            except json.JSONDecodeError as exc:
                last_exception = LLMExecutionError(
                    "LLM returned invalid JSON response "
                    f"(attempt {attempt}): {exc.msg}. "
                    f"Diagnostic: {self._safe_response_diagnostic(raw_text)}"
                )
            except ValidationError as exc:
                last_exception = LLMExecutionError(
                    f"LLM output did not match expected schema '{response_model.__name__}' "
                    f"(attempt {attempt}): {exc}"
                )
            except LLMConfigurationError:
                raise
            except Exception as exc:
                last_exception = LLMExecutionError(f"LLM API execution error: {exc}")
                if not self._is_transient_error(exc) or attempt > retry_count:
                    break
                delay = min(8.0, 0.5 * (2 ** (attempt - 1)))
                logger.warning(
                    "LLM transient error (%s); retrying in %.1fs",
                    type(exc).__name__,
                    delay,
                )
                time.sleep(delay)
                continue

            if attempt <= retry_count:
                delay = min(8.0, 0.5 * (2 ** (attempt - 1)))
                logger.warning(
                    "LLM structured output was invalid; retrying in %.1fs",
                    delay,
                )
                time.sleep(delay)

        assert last_exception is not None
        raise last_exception


llm_service = LLMService()
