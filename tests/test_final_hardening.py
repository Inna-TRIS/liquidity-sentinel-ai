"""Regression checks use synthetic data only, never evidence of a live AI run."""
import io
import json
import os
import unittest
from unittest.mock import Mock, patch
from app.agent.agent import ToolCallingAgent
from app.agent.market_agent import run_market_agent, verify_answer
from app.agent.tools import ToolRegistry, make_echo_check_tool, ToolArgumentError, UnknownToolError, MARKET_TOOL_DEFINITIONS
from app.agent.risk_tools import build_risk_registry
from app.api.coingecko import CoinGeckoClient
from app.api.openrouter import OpenRouterClient
from app.api._http import request_json, _read_bounded, MAX_RESPONSE_BYTES, _open_request, NoRedirect, default_transport
from app.api.budget import reserve_attempt
from app.data.normalize import normalize_onchain_token_price
from app.analytics import classify_price_change_24h
from app.errors import InvalidResponseError, ConfigurationError, ApiTimeoutError, LiquiditySentinelError
from app.runtime import deadline_scope, remaining_timeout, MAX_CONTEXT_BYTES
from tests.test_agent import StubClient, _tool_calls_response, _function_call, _final_response
from tests.test_market_agent import SOL, tool_call


def structured(fact=None, interpretations=None):
    return json.dumps({"facts": [fact or {"evidence_id": "E1", "path": "/price_usd"}],
                       "interpretations": interpretations or []})

class EvidenceHardeningTests(unittest.TestCase):
    def setUp(self):
        self.evidence = [{"id": "E1", "result": {"price_usd": 50.0, "address": SOL, "missing": None}}]

    def test_contradicting_number_rejected(self):
        with self.assertRaises(InvalidResponseError):
            verify_answer(structured({"evidence_id": "E1", "path": "/price_usd", "value": 999}), self.evidence)

    def test_contradicting_address_rejected(self):
        with self.assertRaises(InvalidResponseError):
            verify_answer(structured({"evidence_id": "E1", "path": "/address", "value": "wrong"}), self.evidence)

    def test_verified_values_are_copied_from_evidence(self):
        facts, _ = verify_answer(structured(), self.evidence)
        self.assertEqual(facts[0]["value"], 50.0)

    def test_non_json_final_rejected(self):
        with self.assertRaises(InvalidResponseError):
            verify_answer("The price is 999 USD", self.evidence)

    def test_unknown_reference_rejected(self):
        for fact in [{"evidence_id": "E9", "path": "/price_usd"}, {"evidence_id": "E1", "path": "/absent"}]:
            with self.subTest(fact=fact), self.assertRaises(InvalidResponseError):
                verify_answer(structured(fact), self.evidence)

    def test_numbers_and_addresses_not_allowed_in_interpretations(self):
        for text in ["Price is 999 USD", "Token " + SOL, "Value is ١٢"]:
            with self.subTest(text=text), self.assertRaises(InvalidResponseError):
                verify_answer(structured(interpretations=[{"text": text, "evidence_ids": ["E1"]}]), self.evidence)

    def test_interpretation_explicitly_unverified(self):
        _, opinions = verify_answer(structured(interpretations=[{"text": "Further research is needed.", "evidence_ids": ["E1"]}]), self.evidence)
        self.assertFalse(opinions[0]["verified"])

    def test_pointer_arrays_and_escaped_keys(self):
        ev = [{"id": "E1", "result": {"pools": [{"a/b": SOL}]}}]
        facts, _ = verify_answer(structured({"evidence_id": "E1", "path": "/pools/0/a~1b"}), ev)
        self.assertEqual(facts[0]["value"], SOL)

    def test_trace_preserves_actual_provider_metadata(self):
        ai=Mock(); market=Mock(spec=CoinGeckoClient)
        market.get_solana_token_price.return_value={"data":{"attributes":{"token_prices":{SOL:"50"}}}}
        first=tool_call(); first.update(model="actual-provider-model",usage={"completion_tokens":17})
        first["choices"][0]["finish_reason"]="tool_calls"
        final=_final_response(structured());final["choices"][0]["finish_reason"]="stop"
        ai.chat_completion.side_effect=[first, final]
        result=run_market_agent(ai,market,"Independent synthetic check")
        self.assertEqual(result["evidence"][0]["id"],"E1")
        self.assertEqual(result["agent_trace"][0]["model"],"actual-provider-model")
        self.assertEqual(result["agent_trace"][0]["usage"]["completion_tokens"],17)
        self.assertNotIn("model",result["agent_trace"][1])
        self.assertIn("E1/price_usd",result["analysis"])

class AgentHardeningTests(unittest.TestCase):
    def setUp(self):
        self.record=[]; self.registry=ToolRegistry();self.registry.register(make_echo_check_tool(self.record))

    def call(self, id="c1", name="echo_check", args=None):
        return _function_call(id,name,json.dumps(args if args is not None else {"message":"ping"}))

    def test_truncated_nonempty_final_rejected(self):
        response=_final_response("Partial answer");response["choices"][0]["finish_reason"]="length"
        with self.assertRaises(InvalidResponseError):
            ToolCallingAgent(StubClient([response]),self.registry).run("check")

    def test_truncated_tool_batch_not_executed(self):
        response=_tool_calls_response([self.call()]);response["choices"][0]["finish_reason"]="length"
        with self.assertRaises(InvalidResponseError):
            ToolCallingAgent(StubClient([response]),self.registry).run("check")
        self.assertEqual(self.record,[])

    def test_duplicate_ids_in_batch_not_executed(self):
        with self.assertRaises(InvalidResponseError):
            ToolCallingAgent(StubClient([_tool_calls_response([self.call(),self.call()])]),self.registry).run("check")
        self.assertEqual(self.record,[])

    def test_duplicate_id_across_rounds(self):
        with self.assertRaises(InvalidResponseError):
            ToolCallingAgent(StubClient([_tool_calls_response([self.call()]),_tool_calls_response([self.call()])]),self.registry).run("check")
        self.assertEqual(self.record,["ping"])

    def test_unknown_second_prevents_first(self):
        with self.assertRaises(UnknownToolError):
            ToolCallingAgent(StubClient([_tool_calls_response([self.call(),self.call("c2","unknown")])]),self.registry).run("check")
        self.assertEqual(self.record,[])

    def test_wrong_schema_second_prevents_first(self):
        with self.assertRaises(ToolArgumentError):
            ToolCallingAgent(StubClient([_tool_calls_response([self.call(),self.call("c2",args={"message":123})])]),self.registry).run("check")
        self.assertEqual(self.record,[])

    def test_last_round_tools_not_executed(self):
        with self.assertRaises(LiquiditySentinelError):
            ToolCallingAgent(StubClient([_tool_calls_response([self.call()])]),self.registry,max_steps=1).run("check")
        self.assertEqual(self.record,[])

    def test_context_limit_prevents_model_call(self):
        client=Mock()
        with self.assertRaises(InvalidResponseError):
            ToolCallingAgent(client,self.registry).run("x"*MAX_CONTEXT_BYTES)
        client.chat_completion.assert_not_called()

    def test_deadline_after_model_call_rejects_response(self):
        clock=[0.0]
        def reply(**kwargs):clock[0]=61;return _final_response("Too late")
        with patch("app.runtime.time.monotonic",side_effect=lambda:clock[0]):
            with self.assertRaises(ApiTimeoutError):
                ToolCallingAgent(Mock(chat_completion=Mock(side_effect=reply)),self.registry).run("check")

class TransportHardeningTests(unittest.TestCase):
    def test_token_cap_independent_of_database(self):
        client=OpenRouterClient("synthetic")
        with patch.dict(os.environ,{"LIQUIDITY_API_BUDGET_DB":""}), patch.object(client,"_request",return_value={"choices":[{}]}) as request:
            client.chat_completion([])
            self.assertEqual(request.call_args.args[2]["max_tokens"],2048)
            for value in [True,0,2049]:
                with self.assertRaises(ConfigurationError):client.chat_completion([],max_tokens=value)

    def test_paid_model_rejected_without_database(self):
        with patch.dict(os.environ,{"LIQUIDITY_API_BUDGET_DB":""}), self.assertRaises(ConfigurationError):
            OpenRouterClient("synthetic").chat_completion([],model="paid-model")

    def test_post_never_retried(self):
        transport=Mock(side_effect=TimeoutError)
        with self.assertRaises(ApiTimeoutError):
            request_json(transport,"POST","https://openrouter.ai/api/v1/chat/completions",{},max_retries=99,retry_delay_seconds=0)
        self.assertEqual(transport.call_count,1)

    def test_oversized_transport_response(self):
        with self.assertRaises(InvalidResponseError):
            request_json(Mock(return_value=(200,b"x"*(MAX_RESPONSE_BYTES+1))),"GET","https://pro-api.coingecko.com/api/v3/ping",{})

    def test_declared_oversized_body_not_read(self):
        response=Mock(headers={"Content-Length":str(MAX_RESPONSE_BYTES+1)})
        with self.assertRaises(InvalidResponseError):_read_bounded(response,1)
        response.read.assert_not_called()

    def test_streamed_oversized_body_rejected(self):
        response=io.BytesIO(b"x"*(MAX_RESPONSE_BYTES+1));response.headers={}
        with self.assertRaises(InvalidResponseError):_read_bounded(response,1)

    def test_redirect_protection_without_database(self):
        with patch.dict(os.environ,{"LIQUIDITY_API_BUDGET_DB":""}),patch("app.api._http.urllib.request.build_opener") as builder:
            response=_open_request(None,1)
            response._liquidity_timer.cancel()
            self.assertTrue(any(isinstance(handler,NoRedirect) for handler in builder.call_args.args))

    def test_nonofficial_origin_rejected_before_connection(self):
        with patch("app.api._http._open_request") as opener, self.assertRaises(ConfigurationError):
            default_transport("GET","https://invalid.example/path",{},None,1)
        opener.assert_not_called()

    def test_budget_cannot_be_disabled_by_empty_path(self):
        with patch.dict(os.environ,{"LIQUIDITY_API_BUDGET_DB":""}),self.assertRaises(ConfigurationError):
            reserve_attempt("https://invalid.example/path")

    def test_remaining_timeout_decreases(self):
        clock=[100.0]
        with patch("app.runtime.time.monotonic",side_effect=lambda:clock[0]):
            with deadline_scope(5):
                clock[0]=103
                self.assertEqual(remaining_timeout(30),2)
                clock[0]=104

    def test_deadline_during_transport_prevents_retry(self):
        from urllib.error import URLError
        for method, error in [("GET", TimeoutError), ("POST", OSError), ("POST", lambda: URLError("Synthetic closure"))]:
            clock=[0.0]
            def slow(*args):
                clock[0]=20
                raise error()
            transport=Mock(side_effect=slow)
            with self.subTest(method=method,error=error), patch("app.runtime.time.monotonic",side_effect=lambda:clock[0]), self.assertRaises(ApiTimeoutError):
                request_json(transport,method,"https://pro-api.coingecko.com/api/v3/ping",{},timeout=5,retry_delay_seconds=0)
            self.assertEqual(transport.call_count,1)


class AnalyticsHardeningTests(unittest.TestCase):
    def test_boolean_price_rejected(self):
        with self.assertRaises(ValueError):
            normalize_onchain_token_price({"data":{"attributes":{"token_prices":{SOL:True}}}},network="solana",address=SOL)

    def test_six_definitions_match_production(self):
        self.assertEqual(MARKET_TOOL_DEFINITIONS,build_risk_registry(None).definitions())
        self.assertEqual(len(MARKET_TOOL_DEFINITIONS),6)

    def test_single_day_drop_is_not_volatility(self):
        self.assertEqual(classify_price_change_24h(-10),"significant_drop")

    def test_exact_pool_endpoint_and_address_check(self):
        market=Mock(spec=CoinGeckoClient)
        market.get_pool.return_value={"data":{"attributes":{"address":SOL,"reserve_in_usd":"10","volume_usd":{"h24":"50"}}}}
        result=build_risk_registry(market).call("analyze_pool_liquidity",{"pool_address":SOL})
        self.assertEqual(result["volume_to_reserve_24h"],5)
        self.assertEqual(result["scope"],"exact pool address")
        market.get_trending_pools.assert_not_called()
        market.get_pool.assert_called_once_with(SOL,network="solana")

    def test_invalid_metadata_score_rejected(self):
        market=Mock(spec=CoinGeckoClient)
        for value in [True,"nan",101,-1]:
            market.get_token_info.return_value={"data":{"attributes":{"address":SOL,"gt_score":value}}}
            with self.subTest(value=value),self.assertRaises(LiquiditySentinelError):
                build_risk_registry(market).call("get_solana_token_info",{"token_address":SOL})

class AdditionalHardeningTests(unittest.TestCase):
    def test_huge_integer_is_schema_error(self):
        from tests.test_agent import _make_typed_tool
        registry = ToolRegistry(); registry.register(_make_typed_tool([]))
        with self.assertRaises(ToolArgumentError):
            registry.call("typed_tool", {"message": "test", "ratio": 10 ** 1000})

    def test_bool_and_huge_price_rejected(self):
        from app.analytics import pct_change, simple_returns
        for function in [lambda: pct_change(True, 2), lambda: simple_returns([1, True]), lambda: classify_price_change_24h(True),
                         lambda: normalize_onchain_token_price({"data":{"attributes":{"token_prices":{SOL:10**1000}}}},network="solana",address=SOL)]:
            with self.assertRaises(ValueError): function()

    def test_range_error_in_second_call_prevents_first(self):
        market=Mock(spec=CoinGeckoClient);registry=build_risk_registry(market)
        calls=[_function_call("a","get_solana_token_price",json.dumps({"token_address":SOL})),
               _function_call("b","stress_test_pool",json.dumps({"pool_address":SOL,"liquidity_drop_pct":101}))]
        with self.assertRaises(ToolArgumentError):
            ToolCallingAgent(StubClient([_tool_calls_response(calls)]),registry).run("check")
        market.get_solana_token_price.assert_not_called()

    def test_failed_tool_is_in_trace(self):
        market=Mock(spec=CoinGeckoClient); market.get_solana_token_price.side_effect=RuntimeError("Synthetic failure")
        with self.assertRaises(LiquiditySentinelError) as caught:
            run_market_agent(StubClient([tool_call()]),market,"Check")
        self.assertEqual(caught.exception.agent_trace[0]["executions"][0]["status"],"failed")
        self.assertEqual(caught.exception.evidence,[])

    def test_exact_pool_http_path(self):
        transport=Mock(return_value=(200,b'{"data":{}}'))
        CoinGeckoClient("synthetic",transport=transport).get_pool(SOL)
        self.assertTrue(transport.call_args.args[1].endswith("/onchain/networks/solana/pools/"+SOL))

    def test_https_handler_constructs_connection_on_current_python(self):
        import urllib.request
        import http.client
        request = urllib.request.Request("https://pro-api.coingecko.com/api/v3/ping")
        built = []
        def do_open(handler, connection_class, req, **kwargs):
            connection = connection_class("pro-api.coingecko.com", **kwargs)
            built.append(connection)
            return Mock(code=200, status=200)
        # Exercise our actual HTTPS handler and constructor, but never connect.
        with patch.object(urllib.request.HTTPSHandler, "do_open", new=do_open):
            response = _open_request(request, 1)
            response._liquidity_timer.cancel()
        self.assertEqual(len(built), 1)
        self.assertIsInstance(built[0], http.client.HTTPSConnection)
        self.assertTrue(built[0]._context.check_hostname)

    def test_socket_watchdog_aborts_header_wait(self):
        import urllib.request
        import threading
        request = urllib.request.Request("https://pro-api.coingecko.com/api/v3/ping")
        aborted = threading.Event()
        raw = Mock(); tls = Mock(); tls.shutdown.side_effect=lambda how: aborted.set()
        def tcp_connect(connection): connection.sock = raw
        def do_open(handler, connection_class, req, **kwargs):
            connection = connection_class("pro-api.coingecko.com", **kwargs)
            connection._context = Mock(wrap_socket=Mock(return_value=tls))
            connection.connect()
            self.assertTrue(aborted.wait(1))
            return Mock(code=200, status=200)
        with patch("http.client.HTTPConnection.connect", new=tcp_connect), patch.object(urllib.request.HTTPSHandler,"do_open",new=do_open):
            response = _open_request(request, 0.03)
            response._liquidity_timer.cancel()
        tls.shutdown.assert_called_once()

    def test_shock_rejects_bool_and_nonfinite_result(self):
        from app.stress import apply_shock
        for args in [(True,-20),(100,False),(1e308,1e308)]:
            with self.subTest(args=args),self.assertRaises(ValueError):apply_shock(*args)

    def test_recursive_redaction_preserves_json(self):
        from app.logging_setup import redact_data
        result = redact_data({"agent_trace": [{"message": "Bearer synthetic-token"}]})
        self.assertNotIn("synthetic-token",json.dumps(result))
        self.assertEqual(json.loads(json.dumps(result)),result)
