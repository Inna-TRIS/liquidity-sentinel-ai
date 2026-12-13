"""Minimal tool-calling loop over an OpenRouter-compatible client.

The model only *proposes* tool calls. Execution happens locally through
the allowlisted ToolRegistry, results go back as role="tool" messages,
and the loop stops immediately when the model answers without tools or
when a bound is exhausted. Both the number of steps and the total number
of tool calls per request are bounded. Malformed tool calls (invalid
JSON arguments, missing call id, missing function name), schema
violations, and tool failures abort the run with an explicit error; a
failed call is never reported as a successful result, and missing
market data is never replaced with invented values.
"""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any, Mapping, Sequence

from ..errors import InvalidResponseError, LiquiditySentinelError
from ..api.openrouter import extract_text_content
from .tools import ToolRegistry
from ..runtime import deadline_scope, check_deadline, MAX_CONTEXT_BYTES

_SYSTEM_PROMPT = (
    "You are Liquidity Sentinel AI. Use the provided tools for factual "
    "data and never invent market numbers. Answer concisely."
)


def _parse_arguments(raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if isinstance(raw, Mapping):
        return dict(raw)
    if isinstance(raw, str):
        if not raw.strip():
            return {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise InvalidResponseError(
                "Tool call arguments were not valid JSON",
                endpoint="chat/completions",
            ) from exc
        if not isinstance(parsed, dict):
            raise InvalidResponseError("Tool call arguments were not a JSON object", endpoint="chat/completions")
        return parsed
    raise InvalidResponseError("Tool call arguments had an unexpected type", endpoint="chat/completions")


def _planned_call(tool_call: Any) -> tuple[str, str, dict[str, Any]]:
    """Validate one proposed tool call without executing anything."""
    if not isinstance(tool_call, Mapping):
        raise InvalidResponseError("Agent tool call was malformed", endpoint="chat/completions")
    call_id = tool_call.get("id")
    if not isinstance(call_id, str) or not call_id.strip():
        raise InvalidResponseError(
            "Agent tool call did not contain a valid id",
            endpoint="chat/completions",
        )
    function = tool_call.get("function")
    if not isinstance(function, Mapping):
        raise InvalidResponseError("Agent tool call had no function", endpoint="chat/completions")
    name = function.get("name")
    if not isinstance(name, str) or not name.strip():
        raise InvalidResponseError(
            "Agent tool call had no function name", endpoint="chat/completions"
        )
    if tool_call.get("type", "function") != "function":
        raise InvalidResponseError("Unsupported tool call type", endpoint="chat/completions")
    arguments = _parse_arguments(function.get("arguments"))
    return call_id, name, arguments


class ToolCallingAgent:
    """Runs a bounded OpenRouter tool-calling conversation."""

    def __init__(
        self,
        client: Any,
        registry: ToolRegistry,
        *,
        model: str = "openrouter/free",
        max_steps: int = 3,
        max_tool_calls: int | None = 10,
    ) -> None:
        if isinstance(max_steps, bool) or not isinstance(max_steps, int) or max_steps < 1:
            raise ValueError("max_steps must be a positive integer")
        if max_tool_calls is not None and (
            isinstance(max_tool_calls, bool)
            or not isinstance(max_tool_calls, int)
            or max_tool_calls < 0
        ):
            raise ValueError("max_tool_calls must be a non-negative integer or None")
        self._client = client
        self._registry = registry
        self._model = model
        self._max_steps = int(max_steps)
        self._max_tool_calls = max_tool_calls

    def run(self, user_prompt: str, *, extra_messages: Sequence[Mapping[str, Any]] = ()) -> str:
        self.trace = []
        try:
            with deadline_scope():
                return self._run(user_prompt, extra_messages=extra_messages)
        except Exception as exc:
            exc.agent_trace = deepcopy(self.trace)
            raise

    def _run(self, user_prompt: str, *, extra_messages: Sequence[Mapping[str, Any]] = ()) -> str:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            *extra_messages,
            {"role": "user", "content": user_prompt},
        ]
        tool_calls_made = 0
        seen_ids = set()
        for _step in range(self._max_steps):
            check_deadline()
            context = {"messages": messages, "tools": self._registry.definitions()}
            if len(json.dumps(context, ensure_ascii=False, allow_nan=False).encode("utf-8")) > MAX_CONTEXT_BYTES:
                raise InvalidResponseError("Model context size limit exceeded", endpoint="chat/completions")
            response = self._client.chat_completion(
                messages=messages,
                model=self._model,
                tools=self._registry.definitions(),
                tool_choice="auto",
            )
            check_deadline()
            choices = response.get("choices") if isinstance(response, Mapping) else None
            if not isinstance(choices, list) or not choices or not isinstance(choices[0], Mapping):
                raise InvalidResponseError("Agent response contained no choices", endpoint="chat/completions")
            record = {"round": _step + 1}
            for key in ("id", "model", "usage"):
                if key in response:
                    record[key] = deepcopy(response[key])
            if "finish_reason" in choices[0]:
                record["finish_reason"] = choices[0]["finish_reason"]
            self.trace.append(record)
            reason = choices[0].get("finish_reason")
            if reason == "length":
                raise InvalidResponseError(
                    "Model generation limit reached (finish_reason=length). "
                    "The response is incomplete and was rejected. No automatic retry was made."
                )
            if reason is not None and reason not in ("stop", "tool_calls", "function_call"):
                raise InvalidResponseError("Model response did not finish normally: " + str(reason), endpoint="chat/completions")
            message = choices[0].get("message")
            if not isinstance(message, Mapping):
                raise InvalidResponseError("Agent response contained no message", endpoint="chat/completions")
            record["assistant_message"] = deepcopy(dict(message))
            raw_tool_calls = message.get("tool_calls")
            if raw_tool_calls is None:
                raw_tool_calls = []
            if not isinstance(raw_tool_calls, (list, tuple)):
                raise InvalidResponseError(
                    "Agent tool_calls was not a list", endpoint="chat/completions"
                )
            tool_calls = list(raw_tool_calls)
            if not tool_calls:
                content = extract_text_content(message.get("content"))
                if content is None or not content.strip():
                    finish_reason = choices[0].get("finish_reason")
                    raise InvalidResponseError(f"Agent final message had no text content (finish_reason={finish_reason})", endpoint="chat/completions")
                return content
            # Validate the whole batch (ids, names, JSON arguments) and
            # the total-call bound before executing any tool in it.
            if _step == self._max_steps - 1:
                raise LiquiditySentinelError("No model round remains after proposed tools")
            planned = [_planned_call(tool_call) for tool_call in tool_calls]
            batch_ids = [call[0] for call in planned]
            if len(set(batch_ids)) != len(batch_ids) or seen_ids.intersection(batch_ids):
                raise InvalidResponseError("Duplicate tool call id", endpoint="chat/completions")
            for call_id, name, arguments in planned:
                self._registry.validate_call(name, arguments)
            if (
                self._max_tool_calls is not None
                and tool_calls_made + len(planned) > self._max_tool_calls
            ):
                raise LiquiditySentinelError(
                    f"Agent tool-call limit exceeded: max_tool_calls={self._max_tool_calls}, "
                    f"already_made={tool_calls_made}, requested={len(planned)}"
                )
            seen_ids.update(batch_ids)
            messages.append(dict(message))
            record["executions"] = []
            for call_id, name, arguments in planned:
                check_deadline()
                execution = {"id": call_id, "tool": name, "arguments": deepcopy(arguments), "status": "started"}
                record["executions"].append(execution)
                try:
                    result = self._registry.call(name, arguments)
                    check_deadline()
                except Exception as exc:
                    execution.update(status="failed", error_type=type(exc).__name__)
                    raise
                execution["status"] = "completed"
                tool_calls_made += 1
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": json.dumps(result, allow_nan=False),
                    }
                )
        raise LiquiditySentinelError("Tool-calling agent exceeded max_steps without a final answer")
