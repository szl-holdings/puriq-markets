"""Offline route checks. The model and feed are never contacted."""
import asyncio
import json
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app  # noqa: E402


class GateCoverageTest(unittest.TestCase):
    def setUp(self):
        self.market = self.enterContext(patch.object(app, "market"))
        self.market.return_value = {
            "state": "MEASURED", "price": 1, "ticker_time": time.time(), "vol_annualized_pct": 2, "candles": [{"c": 1}]
        }
        self.upstream = self.enterContext(patch.object(app, "_completion"))

    def evaluate(self, message, finish_reason="stop"):
        result = {"choices": [{"message": {"role": "assistant", **message}, "finish_reason": finish_reason}]}
        self.upstream.return_value = result
        return asyncio.run(app.puriq())

    def require_model_gate(self, result, expected):
        gates = [g for g in result["gates"] if g["gate"] == "estate_model_verdict"]
        self.assertEqual(len(gates), 1)
        self.assertEqual(gates[0]["verdict"], expected)

    def test_unavailable_market_has_no_retry_or_model_call(self):
        self.market.return_value = {"state": "UNAVAILABLE"}
        result = asyncio.run(app.puriq())
        self.market.assert_called_once_with("BTC-USD")
        self.upstream.assert_not_called()
        self.assertEqual(result["state"], "UNAVAILABLE")
        self.require_model_gate(result, "UNAVAILABLE")

    def test_missing_input_has_no_model_call(self):
        for field, value in (("price", float("nan")), ("candles", []), ("candles", [{"c": 0}])):
            with self.subTest(field=field, value=value):
                with patch.dict(self.market.return_value, {field: value}):
                    result = asyncio.run(app.puriq())
                self.upstream.assert_not_called()
                self.assertEqual(result["state"], "UNAVAILABLE")
                self.require_model_gate(result, "UNAVAILABLE")

    def test_timeout_leaves_feed_explicitly_partial(self):
        self.upstream.side_effect = TimeoutError("provider detail")
        result = asyncio.run(app.puriq())
        self.assertEqual(result["state"], "PARTIAL")
        self.require_model_gate(result, "UNAVAILABLE")
        self.assertNotIn("provider detail", json.dumps(result))
        self.assertEqual(self.upstream.call_args.kwargs["timeout"], app.compute_plane_timeout_s())

    def test_nonfinal_text_cannot_be_admitted_or_displayed(self):
        for message, end in [
            ({"content": "", "reasoning_content": "PROCEED hidden"}, "stop"),
            ({"content": "PROCEED hidden"}, None),
            ({"content": "PROCEED hidden"}, "length"),
            ({"content": "PROCEED hidden"}, "content_filter"),
            ({"content": ["PROCEED hidden"]}, "stop"),
            ({"content": "<think>hidden</think> PROCEED"}, "stop"),
        ]:
            with self.subTest(end=end):
                result = self.evaluate(message, end)
                self.assertEqual(result["state"], "PARTIAL")
                self.require_model_gate(result, "UNVERIFIED")
                self.assertNotIn("hidden", json.dumps(result))

    def test_truncation_for_display_cannot_hide_a_contradiction(self):
        result = self.evaluate({"content": "PROCEED " + "a" * 410 + " ABSTAIN"})
        self.require_model_gate(result, "FLAG")

    def test_measured_is_coverage_not_a_positive_verdict(self):
        for answer, expected in (("PROCEED.", "PASS"), ("ABSTAIN.", "FLAG")):
            with self.subTest(expected=expected):
                result = self.evaluate({"content": answer, "reasoning_content": "hidden"})
                self.require_model_gate(result, expected)
                self.assertEqual(result["state"], "MEASURED")
                self.assertNotIn("hidden", json.dumps(result))

    def test_stopless_negative_is_conservative_but_incomplete(self):
        result = self.evaluate({"content": "ABSTAIN"}, None)
        self.require_model_gate(result, "FLAG")
        self.assertEqual(result["state"], "PARTIAL")

    def test_malformed_provider_is_unavailable(self):
        self.upstream.return_value = {"choices": []}
        result = asyncio.run(app.puriq())
        self.assertEqual(result["state"], "PARTIAL")
        self.require_model_gate(result, "UNAVAILABLE")

    def test_reject_ambiguous_or_wrong_role(self):
        for message in ({"role": "user"}, {"role": None}, {"tool_calls": [{}]}, {"refusal": "stop"}):
            result = self.evaluate({**message, "content": "PROCEED"})
            self.assertEqual(result["state"], "PARTIAL")
            self.assertNotEqual(result["gates"][-1]["verdict"], "PASS")
        choice = {"message": {"role": "assistant", "content": "PROCEED"}, "finish_reason": "stop"}
        self.upstream.return_value = {"choices": [choice, choice]}
        self.require_model_gate(asyncio.run(app.puriq()), "UNAVAILABLE")


class RecencyTest(unittest.TestCase):
    def test_refresh_and_bucket_boundaries(self):
        from datetime import datetime, timezone
        now = 1800000000
        for age, hours, valid in [(0, 0, True), (60, 1, True), (61, 0, False),
                                  (-1, 0, False), (1, 2, False), (1, -1, False)]:
            tick = {"time": datetime.fromtimestamp(now - age, timezone.utc).isoformat()}
            rows = [{"t": now - hours * 3600}]
            if valid:
                app._check_recency(tick, rows, now)
            else:
                with self.assertRaises(ValueError):
                    app._check_recency(tick, rows, now)

    def test_stale_ticker_does_not_call_inference(self):
        with patch.object(app, "get", return_value={"time": "2001-01-01T01:00:00Z", "price": "1"}), \
                patch.object(app, "candles", return_value=[{"t": 0, "c": 1}]), \
                patch.object(app, "_completion") as upstream:
            result = asyncio.run(app.puriq())
            upstream.assert_not_called()
            self.assertEqual(result["state"], "UNAVAILABLE")
