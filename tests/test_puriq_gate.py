"""Fail-closed tests for the PURIQ estate model gate (verdict parser and latency cap)."""
import io
import json
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app  # noqa: E402

MEASURED = {"state": "MEASURED", "price": 100000.0, "vol_annualized_pct": 40.0,
            "candles": [{"c": 100000.0}]}


@pytest.mark.parametrize("answer,expected", [
    ("ABSTAIN, do not proceed: volatility exceeds the mandate.", "FLAG"),
    ("ABSTAIN. Proceeding now would breach the mandate.", "FLAG"),
    ("**ABSTAIN** - the tape is too fast.", "FLAG"),
    ("Do not proceed; the regime is outside the mandate.", "FLAG"),
    ("You should not proceed right now.", "FLAG"),
    ("PROCEED, but abstain if drift exceeds 1%.", "FLAG"),
    ("PROCEED - volatility is within mandate and the tape is calm.", "PASS"),
    ("Proceed: conditions are inside the mandate.", "PASS"),
    ("I think it may be fine to proceed.", "UNVERIFIED"),
    ("It depends on your risk appetite.", "UNVERIFIED"),
    ("", "UNVERIFIED"),
    (None, "UNVERIFIED"),
])
def test_classify_model_verdict_fails_closed(answer, expected):
    assert app.classify_model_verdict(answer) == expected


def test_original_bug_case_is_never_pass():
    assert app.classify_model_verdict("ABSTAIN, do not proceed") != "PASS"


@pytest.mark.parametrize("raw,expected", [
    (None, 3.0), ("", 3.0), ("2.5", 2.5), ("abc", 3.0), ("nan", 3.0),
    ("inf", 3.0), ("0", 0.5), ("-4", 0.5), ("120", 45.0),
])
def test_compute_plane_timeout_is_bounded(monkeypatch, raw, expected):
    if raw is None:
        monkeypatch.delenv("PURIQ_COMPUTE_PLANE_TIMEOUT_S", raising=False)
    else:
        monkeypatch.setenv("PURIQ_COMPUTE_PLANE_TIMEOUT_S", raw)
    assert app.compute_plane_timeout_s() == expected


def _gate(result):
    return [g for g in result["gates"] if g["gate"] == "estate_model_verdict"]


def test_timeout_keeps_gate_unavailable_and_uses_cap(monkeypatch):
    monkeypatch.delenv("PURIQ_COMPUTE_PLANE_TIMEOUT_S", raising=False)
    monkeypatch.setattr(app, "market", lambda asset="BTC-USD": dict(MEASURED))
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["timeout"] = timeout
        raise socket.timeout("timed out")

    monkeypatch.setattr(app.urllib.request, "urlopen", fake_urlopen)
    gate = _gate(app.puriq())
    assert seen["timeout"] == 3.0
    assert len(gate) == 1 and gate[0]["verdict"] == "UNAVAILABLE"
    assert "fail closed" in gate[0]["note"]


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_model_abstain_with_proceed_word_is_flag_end_to_end(monkeypatch):
    monkeypatch.setattr(app, "market", lambda asset="BTC-USD": dict(MEASURED))
    body = {"choices": [{"message": {"content": "ABSTAIN, do not proceed: regime too hot."}}]}
    monkeypatch.setattr(app.urllib.request, "urlopen",
                        lambda req, timeout=None: _Resp(json.dumps(body).encode()))
    gate = _gate(app.puriq())
    assert gate[0]["verdict"] == "FLAG"
