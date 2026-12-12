"""Offline verifier for a separately authorized real SOL price agent run.

This script reads a saved result only. It never contacts an API or loads keys.
A missing provider field is an explicit verification failure, never inferred data.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.agent.market_agent import verify_answer
from app.api.openrouter import extract_text_content

SOL_MINT = "So11111111111111111111111111111111111111112"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_result(result):
    require(isinstance(result, dict) and result.get("status") == "completed",
            "Agent did not complete successfully")
    require(result.get("model_requested") == "openrouter/free", "Unexpected requested route")
    evidence = result.get("evidence")
    require(isinstance(evidence, list) and len(evidence) == 1,
            "Minimal SOL test requires exactly one evidence entry")
    require(type(result.get("tool_calls_count")) is int and result["tool_calls_count"] == 1,
            "Expected exactly one executed tool")
    entry = evidence[0]
    require(isinstance(entry, dict) and entry.get("id") == "E1", "Invalid evidence identity")
    require(entry.get("tool") == "get_solana_token_price", "Unexpected tool")
    require(entry.get("arguments") == {"token_address": SOL_MINT}, "Wrong requested SOL mint")
    data = entry.get("result")
    require(isinstance(data, dict) and data.get("network") == "solana"
            and data.get("address") == SOL_MINT, "Wrong network or returned mint")
    require(data.get("source") == "CoinGecko API" and result.get("source") == "CoinGecko API",
            "Missing CoinGecko attribution")
    price = data.get("price_usd")
    require(type(price) in (int, float) and math.isfinite(price) and price > 0,
            "SOL price must be a finite positive number")
    try:
        retrieved = datetime.fromisoformat(data["retrieved_at_utc"].replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError, AttributeError):
        raise ValueError("Missing or invalid retrieval timestamp") from None
    require(retrieved.tzinfo is not None and retrieved.utcoffset() == timedelta(0),
            "Retrieval timestamp must identify UTC")
    facts, opinions = verify_answer(result.get("model_output"), evidence)
    require(facts == result.get("facts") and opinions == result.get("interpretations"),
            "Saved facts or interpretations differ from verified model output")
    require(not opinions, "This minimal test requests no interpretations")
    require({"/address", "/price_usd"}.issubset({fact["path"] for fact in facts}),
            "Final answer must reference both SOL address and price")

    trace = result.get("agent_trace")
    require(isinstance(trace, list) and len(trace) == 2,
            "Expected one tool-selection request and one final model request")
    metadata = []
    for index, step in enumerate(trace, 1):
        require(isinstance(step, dict) and step.get("round") == index, "Invalid round sequence")
        model = step.get("model")
        require(isinstance(model, str) and bool(model.strip()) and model != "openrouter/free",
                "Actual backend model identity was not provided")
        usage = step.get("usage")
        require(isinstance(usage, dict), "Provider usage was not provided")
        for name in ("prompt_tokens", "completion_tokens", "total_tokens"):
            require(type(usage.get(name)) is int and usage[name] >= 0,
                    "Provider token counters are missing or invalid")
        require(usage["total_tokens"] >= usage["prompt_tokens"] + usage["completion_tokens"],
                "Inconsistent provider token counters")
        reason = step.get("finish_reason")
        require(reason in ("tool_calls", "function_call") if index == 1 else reason == "stop",
                "Missing or abnormal provider finish_reason")
        metadata.append({key: step[key] for key in ("round", "model", "usage", "finish_reason")})

    first = trace[0]
    message = first.get("assistant_message")
    require(isinstance(message, dict), "Missing tool-selection message")
    calls = message.get("tool_calls")
    require(isinstance(calls, list) and len(calls) == 1 and isinstance(calls[0], dict),
            "Expected exactly one proposed tool call")
    call = calls[0]
    function = call.get("function")
    require(isinstance(function, dict) and function.get("name") == "get_solana_token_price",
            "Wrong proposed function")
    arguments = function.get("arguments")
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            raise ValueError("Invalid proposed arguments") from None
    require(arguments == {"token_address": SOL_MINT}, "Wrong proposed mint")
    executed = first.get("executions")
    require(isinstance(executed, list) and len(executed) == 1 and isinstance(executed[0], dict),
            "Missing execution record")
    execution = executed[0]
    require(isinstance(call.get("id"), str) and bool(call["id"].strip())
            and execution.get("id") == call["id"]
            and execution.get("tool") == "get_solana_token_price"
            and execution.get("arguments") == arguments and execution.get("status") == "completed",
            "Execution record does not match proposed call")
    final = trace[1].get("assistant_message")
    require(isinstance(final, dict) and not final.get("tool_calls")
            and extract_text_content(final.get("content")) == result["model_output"],
            "Final model message does not match the saved answer")
    require(not trace[1].get("executions"), "Unexpected tools in final round")
    return {"verification": "passed", "sol_mint": SOL_MINT, "price_usd": price,
            "retrieved_at_utc": data["retrieved_at_utc"], "provider_metadata": metadata}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result", type=Path, help="Saved JSON from the one-shot SOL agent run")
    args = parser.parse_args()
    try:
        result = json.loads(args.result.read_text(encoding="utf-8-sig"))
        summary = validate_result(result)
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        print("Verification FAILED: " + str(exc), file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
