"""Tool registry and schemas for the intelligent agent.

Handlers are plain callables taking an arguments dict and returning a
JSON-serializable mapping. Dispatch is allowlist-only: unknown tool names
are rejected, arguments are validated against the registered JSON schema
(required fields, types, enum values, and no unexpected parameters), and
handler failures are wrapped in ToolExecutionError instead of being
reported as successful results. Market-data handlers must be wired with
real API responses by the caller (see MARKET_TOOL_DEFINITIONS); missing
data must surface as an error, never as invented numbers.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from ..errors import LiquiditySentinelError, ApiTimeoutError, RateLimitError

ToolHandler = Callable[[dict[str, Any]], Mapping[str, Any]]


class UnknownToolError(LiquiditySentinelError):
    """The model requested a tool that is not in the allowlist."""


class ToolArgumentError(LiquiditySentinelError):
    """Tool arguments did not match the registered schema."""


class ToolExecutionError(LiquiditySentinelError):
    """A registered tool handler failed or returned an invalid result."""


_ALLOWED_SCHEMA_TYPES = {
    "string",
    "integer",
    "number",
    "boolean",
    "object",
    "array",
    "null",
}


def _validate_registered_schema(parameters: Mapping[str, Any]) -> None:
    """Reject malformed registered schemas at registration time."""
    if not isinstance(parameters, Mapping):
        raise ValueError("tool parameters schema must be a mapping")
    schema_type = parameters.get("type")
    if schema_type is not None and schema_type != "object":
        raise ValueError("tool parameters schema type must be 'object'")
    properties = parameters.get("properties")
    if properties is not None:
        if not isinstance(properties, Mapping):
            raise ValueError("tool parameters.properties must be a mapping")
        for field, field_schema in properties.items():
            if not isinstance(field, str) or not field:
                raise ValueError("tool parameter names must be non-empty strings")
            if not isinstance(field_schema, Mapping):
                raise ValueError(f"tool parameter {field!r} schema must be a mapping")
            declared_type = field_schema.get("type")
            if declared_type is not None and declared_type not in _ALLOWED_SCHEMA_TYPES:
                raise ValueError(
                    f"tool parameter {field!r} has unsupported type {declared_type!r}"
                )
            if "enum" in field_schema and not isinstance(
                field_schema.get("enum"), (list, tuple)
            ):
                raise ValueError(f"tool parameter {field!r} enum must be a list")
    required = parameters.get("required")
    if required is not None:
        if isinstance(required, (str, bytes)) or not isinstance(required, (list, tuple, set)):
            raise ValueError("tool parameters.required must be a list of field names")
        if any(not isinstance(item, str) or not item for item in required):
            raise ValueError("tool parameters.required entries must be non-empty strings")
        if properties is not None and not set(required).issubset(properties):
            raise ValueError("tool parameters.required must be declared in properties")


def _finite_number(value):
    try:
        return math.isfinite(float(value))
    except (OverflowError, TypeError, ValueError):
        return False


def _matches_type(value: Any, declared_type: str) -> bool:
    if declared_type == "string":
        return isinstance(value, str)
    if declared_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if declared_type == "number":
        return (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and _finite_number(value)
        )
    if declared_type == "boolean":
        return isinstance(value, bool)
    if declared_type == "object":
        return isinstance(value, Mapping)
    if declared_type == "array":
        return isinstance(value, (list, tuple))
    if declared_type == "null":
        return value is None
    return False


def _validate_arguments(spec: "ToolSpec", arguments: dict[str, Any]) -> None:
    schema = spec.parameters if isinstance(spec.parameters, Mapping) else {}
    properties = schema.get("properties")
    if not isinstance(properties, Mapping):
        properties = {}
    for field in schema.get("required") or []:
        if field not in arguments:
            raise ToolArgumentError(
                f"Tool {spec.name!r} missing required argument {field!r}"
            )
    if isinstance(schema.get("properties"), Mapping):
        unexpected = [key for key in arguments if key not in properties]
        if unexpected:
            rendered = ", ".join(sorted(str(key) for key in unexpected))
            raise ToolArgumentError(
                f"Tool {spec.name!r} got unexpected argument(s): {rendered}"
            )
    for field, value in arguments.items():
        field_schema = properties.get(field)
        if not isinstance(field_schema, Mapping):
            continue
        declared_type = field_schema.get("type")
        if declared_type is not None and not _matches_type(value, declared_type):
            raise ToolArgumentError(
                f"Tool {spec.name!r} argument {field!r} must be of type {declared_type!r}"
            )
        if declared_type in ("number", "integer"):
            if "minimum" in field_schema and value < field_schema["minimum"] or "maximum" in field_schema and value > field_schema["maximum"]:
                raise ToolArgumentError(f"Tool {spec.name!r} argument {field!r} is outside allowed range")
        if "enum" in field_schema and value not in list(field_schema["enum"]):
            raise ToolArgumentError(
                f"Tool {spec.name!r} argument {field!r} must be one of "
                f"{list(field_schema['enum'])!r}"
            )


@dataclass(frozen=True)
class ToolSpec:
    name: str
    handler: ToolHandler
    parameters: Mapping[str, Any]
    description: str = ""
    validator: Callable[[dict[str, Any]], Any] | None = None

    @property
    def definition(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": dict(self.parameters),
            },
        }


class ToolRegistry:
    """Allowlist of callable tools exposed to the model."""

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        if not isinstance(spec.name, str) or not spec.name.strip():
            raise ValueError("tool name must not be empty")
        _validate_registered_schema(spec.parameters)
        self._tools[spec.name] = spec

    def definitions(self) -> list[dict[str, Any]]:
        return [spec.definition for spec in self._tools.values()]

    def names(self) -> list[str]:
        return sorted(self._tools)

    def validate_call(self, name: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        if not isinstance(name, str) or name not in self._tools:
            raise UnknownToolError(f"Unknown tool requested: {name!r}")
        spec = self._tools[name]
        if arguments is None:
            args: dict[str, Any] = {}
        elif isinstance(arguments, Mapping):
            args = dict(arguments)
        else:
            raise ToolArgumentError(f"Tool {name!r} arguments must be a mapping")
        _validate_arguments(spec, args)
        if spec.validator is not None:
            try:
                spec.validator(args)
            except ValueError as exc:
                raise ToolArgumentError(str(exc)) from exc
        return args

    def call(self, name: str, arguments: Mapping[str, Any] | None = None) -> dict[str, Any]:
        args = self.validate_call(name, arguments)
        spec = self._tools[name]
        try:
            result = spec.handler(dict(args))
        except (UnknownToolError, ToolArgumentError):
            raise
        except (ApiTimeoutError, RateLimitError):
            raise
        except LiquiditySentinelError as exc:
            raise ToolExecutionError(f"Tool {name!r} failed: {exc}") from exc
        except Exception as exc:
            raise ToolExecutionError(
                f"Tool {name!r} failed ({type(exc).__name__}): {exc}"
            ) from exc
        if not isinstance(result, Mapping):
            raise ToolExecutionError(f"Tool {name!r} did not return a mapping")
        try:
            return json.loads(json.dumps(result, allow_nan=False))
        except (TypeError, ValueError) as exc:
            raise ToolExecutionError(
                f"Tool {name!r} returned a non-JSON-serializable result"
            ) from exc


def _object_schema(properties: Mapping[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "object", "properties": dict(properties), "required": list(required)}


def make_echo_check_tool(record: list[str] | None = None) -> ToolSpec:
    """Harmless local tool used only to verify real tool-calling support."""
    def handler(arguments: dict[str, Any]) -> Mapping[str, Any]:
        message = str(arguments.get("message", ""))
        if record is not None:
            record.append(message)
        return {"status": "ok", "echo": message}

    return ToolSpec(
        name="echo_check",
        handler=handler,
        description="Echo a short message back. Used to verify tool calling.",
        parameters=_object_schema(
            {"message": {"type": "string", "description": "Short message to echo"}},
            ["message"],
        ),
    )


# Compatibility export generated from the same six registered production tools.
# The client is never called while definitions are built.
def market_tool_definitions():
    from .risk_tools import build_risk_registry
    return build_risk_registry(None).definitions()

def __getattr__(name):
    if name == "MARKET_TOOL_DEFINITIONS":
        return market_tool_definitions()
    raise AttributeError(name)
