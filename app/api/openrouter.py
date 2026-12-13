"""OpenRouter client for the future intelligent agent (standard library only).

Stage 01 default model: ``openrouter/free`` (a router over free models).
That router cannot pin one specific model: it filters available free
models by the features a request needs (for example tool calling) and
picks one at random. The model actually used is reported in each
response. Free availability and rate limits can vary, and upstream
failures are possible; this client surfaces them as typed errors instead
of pretending a call succeeded.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..errors import ConfigurationError, InvalidResponseError
from ..runtime import MAX_OUTPUT_TOKENS, MAX_CONTEXT_BYTES
import json
from ._http import Transport, default_transport, request_json


def extract_text_content(content: Any) -> str | None:
    """Extract plain text from an OpenRouter message content field.

    Providers variously return a plain string, a list of content parts
    ({"type": "text", "text": ...}), or None (for example when the token
    budget was exhausted by reasoning before any text was produced).
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            extracted = extract_text_content(part)
            if extracted:
                parts.append(extracted)
        return "".join(parts) if parts else None
    if isinstance(content, Mapping):
        for key in ("text", "content"):
            if content.get(key) is not None:
                return extract_text_content(content.get(key))
        return None
    return None

class OpenRouterClient:
    """Minimal Chat Completions client with tool-calling support."""

    def __init__(
        self,
        api_key: str | None,
        *,
        base_url: str = "https://openrouter.ai/api/v1",
        timeout: float = 30.0,
        transport: Transport | None = None,
        max_retries: int = 0,
        retry_delay_seconds: float = 0.5,
        http_referer: str | None = None,
        title: str | None = None,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ConfigurationError(
                "OPENROUTER_API_KEY is not set. Set it in the process "
                "environment or in a local .env file (see .env.example). "
                "Do not paste the key into chat."
            )
        self._api_key = api_key.strip()
        self._base_url = base_url.rstrip("/")
        self._timeout = float(timeout)
        self._transport = transport or default_transport
        self._max_retries = int(max_retries)
        self._retry_delay_seconds = float(retry_delay_seconds)
        self._http_referer = http_referer
        self._title = title

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self._http_referer:
            headers["HTTP-Referer"] = self._http_referer
        if self._title:
            headers["X-Title"] = self._title
        return headers

    def _request(self, method: str, path: str, payload: Any = None) -> Any:
        url = f"{self._base_url}/{path.lstrip('/')}"
        return request_json(
            self._transport,
            method,
            url,
            self._headers(),
            payload=payload,
            timeout=self._timeout,
            max_retries=self._max_retries,
            retry_delay_seconds=self._retry_delay_seconds,
            endpoint_label=path,
        )

    def list_models(self) -> list[dict[str, Any]]:
        """GET /models and return the advertised model list."""
        result = self._request("GET", "models")
        if not isinstance(result, dict) or not isinstance(result.get("data"), list):
            raise InvalidResponseError("OpenRouter models response did not contain a data list", endpoint="models")
        return [item for item in result["data"] if isinstance(item, dict)]

    def get_model_info(self, model_id: str) -> dict[str, Any] | None:
        """Return advertised info for model_id, or None if not listed.

        openrouter/free is a router rather than a concrete model, so it may
        legitimately be absent from /models; None means unknown from the
        catalogue, not unsupported.
        """
        for model in self.list_models():
            if model.get("id") == model_id:
                return model
        return None

    def model_supports_tools(self, model_id: str) -> bool | None:
        """True/False from supported_parameters, or None when not listed."""
        info = self.get_model_info(model_id)
        if info is None:
            return None
        supported = info.get("supported_parameters")
        if not isinstance(supported, list):
            return None
        return "tools" in supported

    def chat_completion(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        model: str = "openrouter/free",
        tools: Sequence[Mapping[str, Any]] | None = None,
        tool_choice: Any = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """POST /chat/completions and return the parsed response object."""
        if model != "openrouter/free":
            raise ConfigurationError("Only the free OpenRouter model router is allowed")
        if max_tokens is None:
            max_tokens = MAX_OUTPUT_TOKENS
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or not 1 <= max_tokens <= MAX_OUTPUT_TOKENS:
            raise ConfigurationError("Maximum token budget is 2048")

        payload: dict[str, Any] = {
            "model": model,
            "messages": list(messages),
            # Unified API policy: lower reasoning effort without disabling models
            # with mandatory reasoning. Do not confuse exclude with a token cap.
            "reasoning": {"effort": "low"},
        }
        if tools is not None:
            payload["tools"] = list(tools)
        if tool_choice is not None:
            payload["tool_choice"] = tool_choice
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if len(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")) > MAX_CONTEXT_BYTES:
            raise InvalidResponseError("Model context size limit exceeded", endpoint="chat/completions")
        result = self._request("POST", "chat/completions", payload)
        if not isinstance(result, dict) or not isinstance(result.get("choices"), list):
            raise InvalidResponseError("OpenRouter chat response did not contain choices", endpoint="chat/completions")
        if not result["choices"]:
            raise InvalidResponseError("OpenRouter chat response contained no choices", endpoint="chat/completions")
        return result

