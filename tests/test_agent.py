"""Unit tests for the tool-calling loop using an in-test stub client.

The stub returns canned OpenRouter-shaped responses offline. This tests
local dispatch inside ToolCallingAgent; it is not a live API check.
"""

import json
import unittest

from app.agent import (
    ToolArgumentError,
    ToolCallingAgent,
    ToolExecutionError,
    ToolRegistry,
    ToolSpec,
    UnknownToolError,
    make_echo_check_tool,
)
from app.errors import InvalidResponseError, LiquiditySentinelError


class StubClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []

    def chat_completion(self, messages, model="openrouter/free", tools=None, tool_choice=None):
        self.calls.append({"messages": list(messages), "model": model, "tools": tools, "tool_choice": tool_choice})
        return self._responses.pop(0)


def _function_call(call_id, name, arguments):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }


def _tool_calls_response(tool_calls):
    return {
        "choices": [
            {"message": {"role": "assistant", "content": None, "tool_calls": tool_calls}}
        ]
    }


def _final_response(content):
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


def _make_typed_tool(record):
    def handler(arguments):
        record.append(dict(arguments))
        return {"status": "ok", "arguments": arguments}

    return ToolSpec(
        name="typed_tool",
        handler=handler,
        description="Typed tool used for schema validation tests.",
        parameters={
            "type": "object",
            "properties": {
                "message": {"type": "string"},
                "count": {"type": "integer"},
                "ratio": {"type": "number"},
                "enabled": {"type": "boolean"},
                "tags": {"type": "array"},
                "mode": {"type": "string", "enum": ["fast", "slow"]},
            },
            "required": ["message"],
        },
    )

class ToolCallingAgentTest(unittest.TestCase):
    def test_executes_tool_locally_then_returns_final_answer(self):
        recorded = []
        registry = ToolRegistry()
        registry.register(make_echo_check_tool(recorded))
        client = StubClient([
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {"name": "echo_check", "arguments": json.dumps({"message": "ping"})},
                                }
                            ],
                        }
                    }
                ]
            },
            {"choices": [{"message": {"role": "assistant", "content": "Echoed ping"}}]},
        ])
        agent = ToolCallingAgent(client, registry)
        self.assertEqual(agent.run("use the tool"), "Echoed ping")
        self.assertEqual(recorded, ["ping"])
        second_messages = client.calls[1]["messages"]
        tool_message = [m for m in second_messages if m.get("role") == "tool"][0]
        self.assertEqual(json.loads(tool_message["content"]), {"status": "ok", "echo": "ping"})

    def test_unknown_tool_is_rejected_by_allowlist(self):
        registry = ToolRegistry()
        registry.register(make_echo_check_tool([]))
        client = StubClient([
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {"id": "call_9", "type": "function", "function": {"name": "not_registered", "arguments": "{}"}}
                            ],
                        }
                    }
                ]
            }
        ])
        with self.assertRaises(UnknownToolError):
            ToolCallingAgent(client, registry).run("try unknown tool")

    def test_plain_answer_needs_no_tool(self):
        client = StubClient([{"choices": [{"message": {"role": "assistant", "content": "hello"}}]}])
        self.assertEqual(ToolCallingAgent(client, ToolRegistry()).run("hi"), "hello")


    def test_total_tool_call_limit_across_steps_executes_nothing_extra(self):
        recorded = []
        registry = ToolRegistry()
        registry.register(make_echo_check_tool(recorded))
        client = StubClient(
            [
                _tool_calls_response(
                    [
                        _function_call("c1", "echo_check", json.dumps({"message": "one"})),
                        _function_call("c2", "echo_check", json.dumps({"message": "two"})),
                    ]
                ),
                _tool_calls_response(
                    [
                        _function_call("c3", "echo_check", json.dumps({"message": "three"})),
                        _function_call("c4", "echo_check", json.dumps({"message": "four"})),
                    ]
                ),
                _final_response("done"),
            ]
        )
        agent = ToolCallingAgent(client, registry, max_steps=3, max_tool_calls=3)
        with self.assertRaises(LiquiditySentinelError) as ctx:
            agent.run("go")
        self.assertIn("max_tool_calls=3", str(ctx.exception))
        self.assertEqual(recorded, ["one", "two"])
        self.assertEqual(len(client.calls), 2)

    def test_tool_call_batch_over_limit_executes_nothing(self):
        recorded = []
        registry = ToolRegistry()
        registry.register(make_echo_check_tool(recorded))
        client = StubClient(
            [
                _tool_calls_response(
                    [
                        _function_call("c1", "echo_check", json.dumps({"message": "one"})),
                        _function_call("c2", "echo_check", json.dumps({"message": "two"})),
                    ]
                )
            ]
        )
        agent = ToolCallingAgent(client, registry, max_tool_calls=1)
        with self.assertRaises(LiquiditySentinelError):
            agent.run("go")
        self.assertEqual(recorded, [])
        self.assertEqual(len(client.calls), 1)

    def test_missing_tool_call_id_is_rejected_before_execution(self):
        recorded = []
        registry = ToolRegistry()
        registry.register(make_echo_check_tool(recorded))
        call_without_id = {
            "type": "function",
            "function": {"name": "echo_check", "arguments": json.dumps({"message": "ping"})},
        }
        client = StubClient([_tool_calls_response([call_without_id])])
        with self.assertRaises(InvalidResponseError):
            ToolCallingAgent(client, registry).run("go")
        self.assertEqual(recorded, [])
        self.assertEqual(len(client.calls), 1)

    def test_malformed_second_call_prevents_executing_first(self):
        recorded = []
        registry = ToolRegistry()
        registry.register(make_echo_check_tool(recorded))
        call_without_id = {
            "type": "function",
            "function": {"name": "echo_check", "arguments": json.dumps({"message": "two"})},
        }
        client = StubClient(
            [
                _tool_calls_response(
                    [
                        _function_call("c1", "echo_check", json.dumps({"message": "one"})),
                        call_without_id,
                    ]
                )
            ]
        )
        with self.assertRaises(InvalidResponseError):
            ToolCallingAgent(client, registry).run("go")
        self.assertEqual(recorded, [])

    def test_invalid_json_arguments_are_rejected_before_execution(self):
        for arguments in ("{not-json", "[1, 2]"):
            with self.subTest(arguments=arguments):
                recorded = []
                registry = ToolRegistry()
                registry.register(make_echo_check_tool(recorded))
                client = StubClient(
                    [_tool_calls_response([_function_call("c1", "echo_check", arguments)])]
                )
                with self.assertRaises(InvalidResponseError):
                    ToolCallingAgent(client, registry).run("go")
                self.assertEqual(recorded, [])

    def test_schema_violation_via_agent_is_not_reported_as_success(self):
        recorded = []
        registry = ToolRegistry()
        registry.register(make_echo_check_tool(recorded))
        client = StubClient(
            [
                _tool_calls_response(
                    [_function_call("c1", "echo_check", json.dumps({}))]
                ),
                _final_response("should not be reached"),
            ]
        )
        with self.assertRaises(ToolArgumentError):
            ToolCallingAgent(client, registry).run("go")
        self.assertEqual(recorded, [])
        self.assertEqual(len(client.calls), 1)

    def test_tool_handler_failure_aborts_run_without_final_answer(self):
        def failing_handler(arguments):
            raise RuntimeError("upstream unavailable")

        registry = ToolRegistry()
        registry.register(
            ToolSpec(
                name="failing_tool",
                handler=failing_handler,
                parameters={"type": "object", "properties": {}, "required": []},
            )
        )
        client = StubClient(
            [
                _tool_calls_response([_function_call("c1", "failing_tool", "{}")]),
                _final_response("should not be reached"),
            ]
        )
        with self.assertRaises(ToolExecutionError):
            ToolCallingAgent(client, registry).run("go")
        self.assertEqual(len(client.calls), 1)

    def test_empty_or_whitespace_final_answer_is_rejected(self):
        for content in ("", "   ", " \n\t ", None):
            with self.subTest(content=content):
                client = StubClient([_final_response(content)])
                with self.assertRaises(InvalidResponseError):
                    ToolCallingAgent(client, ToolRegistry()).run("go")


class ToolRegistryValidationTest(unittest.TestCase):
    def test_valid_typed_arguments_are_accepted(self):
        record = []
        registry = ToolRegistry()
        registry.register(_make_typed_tool(record))
        arguments = {
            "message": "hello",
            "count": 3,
            "ratio": 1.5,
            "enabled": True,
            "tags": ["a", "b"],
            "mode": "fast",
        }
        result = registry.call("typed_tool", arguments)
        self.assertEqual(result["arguments"], arguments)
        self.assertEqual(record, [arguments])

    def test_missing_required_argument_is_rejected_without_calling_handler(self):
        record = []
        registry = ToolRegistry()
        registry.register(_make_typed_tool(record))
        with self.assertRaises(ToolArgumentError):
            registry.call("typed_tool", {"count": 1})
        self.assertEqual(record, [])

    def test_unexpected_argument_is_rejected_without_calling_handler(self):
        record = []
        registry = ToolRegistry()
        registry.register(_make_typed_tool(record))
        with self.assertRaises(ToolArgumentError):
            registry.call("typed_tool", {"message": "x", "extra": 1})
        self.assertEqual(record, [])

    def test_wrong_argument_types_are_rejected_without_calling_handler(self):
        cases = [
            ("message not string", {"message": 123}),
            ("count float", {"message": "x", "count": 1.5}),
            ("count bool", {"message": "x", "count": True}),
            ("ratio string", {"message": "x", "ratio": "1.5"}),
            ("ratio nan", {"message": "x", "ratio": float("nan")}),
            ("enabled string", {"message": "x", "enabled": "yes"}),
            ("tags string", {"message": "x", "tags": "a"}),
            ("mode outside enum", {"message": "x", "mode": "other"}),
        ]
        for label, arguments in cases:
            with self.subTest(label=label):
                record = []
                registry = ToolRegistry()
                registry.register(_make_typed_tool(record))
                with self.assertRaises(ToolArgumentError):
                    registry.call("typed_tool", arguments)
                self.assertEqual(record, [])

    def test_non_mapping_arguments_are_rejected(self):
        record = []
        registry = ToolRegistry()
        registry.register(_make_typed_tool(record))
        with self.assertRaises(ToolArgumentError):
            registry.call("typed_tool", ["message"])
        self.assertEqual(record, [])

    def test_handler_exception_is_wrapped_as_execution_error(self):
        def handler(arguments):
            raise RuntimeError("upstream unavailable")

        registry = ToolRegistry()
        registry.register(
            ToolSpec(
                name="failing_tool",
                handler=handler,
                parameters={"type": "object", "properties": {}, "required": []},
            )
        )
        with self.assertRaises(ToolExecutionError) as ctx:
            registry.call("failing_tool", {})
        self.assertIsInstance(ctx.exception.__cause__, RuntimeError)

    def test_handler_non_mapping_result_is_execution_error(self):
        registry = ToolRegistry()
        registry.register(
            ToolSpec(
                name="list_tool",
                handler=lambda arguments: ["not", "a", "mapping"],
                parameters={"type": "object", "properties": {}, "required": []},
            )
        )
        with self.assertRaises(ToolExecutionError):
            registry.call("list_tool", {})

    def test_handler_non_serializable_result_is_execution_error(self):
        registry = ToolRegistry()
        registry.register(
            ToolSpec(
                name="object_tool",
                handler=lambda arguments: {"value": object()},
                parameters={"type": "object", "properties": {}, "required": []},
            )
        )
        with self.assertRaises(ToolExecutionError):
            registry.call("object_tool", {})

if __name__ == "__main__":
    unittest.main()


