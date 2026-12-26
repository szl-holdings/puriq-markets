#!/usr/bin/env python3
"""puriq-markets — the receipted trading console.

Two layers, honestly separated:
1. THE TRADER SURFACE — live public market data (Coinbase keyless API):
   candles, prices, volatility. Real data, fetched at request time, never cached.
2. THE PURIQ LAYER — abstention math applied to that live data: staleness
   gates, volatility flags, and the frozen assurance cases. The console's
   edge is telling you when NOT to trade.

Fail closed: unreachable feed = UNAVAILABLE, never zero, never stale-cached.
"""
from __future__ import annotations
import json
import math
import os
import time
import urllib.request
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

HERE = Path(__file__).resolve().parent
ASSETS = ["BTC-USD", "ETH-USD", "SOL-USD"]

app = FastAPI()


# UX latency cap for the estate compute-plane call. This only bounds how long
# /api/puriq waits; it does not change what the model gate decides. On timeout
# the gate stays UNAVAILABLE (fail closed), exactly as before, only sooner.
COMPUTE_PLANE_TIMEOUT_DEFAULT_S = 3.0
COMPUTE_PLANE_TIMEOUT_MIN_S = 0.5
COMPUTE_PLANE_TIMEOUT_MAX_S = 45.0


def compute_plane_timeout_s() -> float:
    """Return the compute-plane timeout from PURIQ_COMPUTE_PLANE_TIMEOUT_S.

    Unset, unparsable or non-finite values use the default; values are clamped
    to [0.5, 45] seconds so a typo cannot disable the bound.
    """
    raw = os.environ.get("PURIQ_COMPUTE_PLANE_TIMEOUT_S", "").strip()
    try:
        value = float(raw) if raw else COMPUTE_PLANE_TIMEOUT_DEFAULT_S
    except ValueError:
        value = COMPUTE_PLANE_TIMEOUT_DEFAULT_S
    if not math.isfinite(value):
        value = COMPUTE_PLANE_TIMEOUT_DEFAULT_S
    return min(max(value, COMPUTE_PLANE_TIMEOUT_MIN_S), COMPUTE_PLANE_TIMEOUT_MAX_S)


_NEGATED_PROCEED = ("not proceed", "n't proceed", "no proceed", "never proceed",
                    "cannot proceed", "should not proceed", "avoid proceeding")


def classify_model_verdict(answer: str) -> str:
    """Map the model's free-text answer to FLAG, PASS or UNVERIFIED, failing closed.

    PASS needs an unambiguous PROCEED: the first word is PROCEED, the answer never
    mentions abstaining and never negates proceeding. Any mention of abstaining,
    or a negated proceed ("do not proceed"), is FLAG. Everything else, including
    an empty answer, is UNVERIFIED. "ABSTAIN, do not proceed" is FLAG, never PASS.
    """
    text = (answer or "").strip()
    if not text:
        return "UNVERIFIED"
    low = text.lower()
    words = low.replace("*", " ").replace("_", " ").replace("#", " ").split()
    first = words[0].strip(".,:;!?-—–\"'()[]") if words else ""
    if first == "abstain" or "abstain" in low or any(n in low for n in _NEGATED_PROCEED):
        return "FLAG"
    if first == "proceed":
        return "PASS"
    return "UNVERIFIED"


def get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "puriq/2.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def candles(asset: str, granularity: int = 3600):
    """Live candles from Coinbase's public API (keyless, honest)."""
    d = get(f"https://api.exchange.coinbase.com/products/{asset}/candles"
            f"?granularity={granularity}")
    return [{"t": c[0], "lo": c[1], "hi": c[2], "o": c[3], "c": c[4], "v": c[5]}
            for c in d[:168]]  # one week of hourly candles


def _check_recency(ticker, cs, now):
    """Use one UI polling interval and the two most recent hourly buckets."""
    timestamp = datetime.fromisoformat(ticker["time"].replace("Z", "+00:00"))
    if timestamp.tzinfo is None or not 0 <= now - timestamp.timestamp() <= 60:
        raise ValueError("Ticker outside the current refresh interval")
    bucket = cs[0]["t"]
    if (type(bucket) is not int or bucket % 3600 or
            int(now // 3600) - bucket // 3600 not in (0, 1)):
        raise ValueError("Expected the current or last completed hourly bucket")


@app.get("/api/market")
def market(asset: str = "BTC-USD"):
    if asset not in ASSETS:
        return {"error": "unsupported asset", "allowed": ASSETS}
    try:
        cs = candles(asset)
        ticker = get(f"https://api.exchange.coinbase.com/products/{asset}/ticker")
        _check_recency(ticker, cs, time.time())
        last = float(ticker["price"])
        closes = [c["c"] for c in cs][::-1]
        if (len(closes) < 2 or not math.isfinite(last) or last <= 0 or
                not all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in closes)):
            raise ValueError("Invalid market observation")
        rets = [math.log(closes[i + 1] / closes[i]) for i in range(len(closes) - 1)]
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / max(len(rets) - 1, 1)
        vol_ann = var ** 0.5 * (24 * 365) ** 0.5 * 100
        return {"asset": asset, "state": "MEASURED", "price": last,
                "candles": cs, "vol_annualized_pct": round(vol_ann, 2),
                "source": "Coinbase public API (keyless)", "window": "168h hourly"}
    except Exception:
        return {"asset": asset, "state": "UNAVAILABLE", "reason": "No valid current feed"}


@app.get("/api/puriq")
def puriq():
    """The abstention layer: live gates on live data — when NOT to trade."""
    # Use one feed observation for all gates. Never retry the model on a
    # different market snapshot after feed validation has failed.
    try:
        btc = market("BTC-USD")
        if btc.get("state") != "MEASURED":
            raise ValueError("no feed")
        vol, last, close = btc["vol_annualized_pct"], btc["price"], btc["candles"][0]["c"]
        if (not all(type(x) in (int, float) and math.isfinite(x) for x in (vol, last, close))
                or min(last, close) <= 0 or vol < 0):
            raise ValueError("invalid feed")
        drift = abs(last - close) / close * 100
        if not math.isfinite(drift):
            raise ValueError("invalid drift")
    except (KeyError, ValueError, IndexError, TypeError, ArithmeticError, OSError, AttributeError):
        gates = [
            {"gate": "feed", "verdict": "UNAVAILABLE", "note": "Market feed unavailable."},
            {"gate": "estate_model_verdict", "verdict": "UNAVAILABLE",
             "note": "No valid feed. Model call skipped."},
        ]
        state = "UNAVAILABLE"
    else:
        gates = [
            {"gate": "volatility_regime", "value": f"{vol}%",
             "verdict": "FLAG" if vol > 80 else "PASS", "note": "Annualized realized volatility."},
            {"gate": "tape_vs_candle_drift", "value": f"{drift:.2f}%",
             "verdict": "FLAG" if drift > 1.0 else "PASS", "note": "Ticker vs last candle close."},
        ]
        complete = False
        try:
            q = (f"You are the PURIQ abstention layer of an estate trading console. "
                 f"BTC trades at ${btc['price']:.0f} with {btc['vol_annualized_pct']}% annualized "
                 f"realized volatility. In one sentence: should a mandate-limited trader "
                 f"ABSTAIN or PROCEED right now, and why? Start your answer with ABSTAIN or PROCEED.")
            body = json.dumps({"model": "nemotron3-nano-4b", "max_tokens": 160,
                               "messages": [{"role": "user", "content": q}]}).encode()
            req = urllib.request.Request("http://216.81.248.145:8100/v1/chat/completions",
                data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=compute_plane_timeout_s()) as r:
                d = json.loads(r.read())
            choices = d["choices"]
            if not isinstance(choices, list) or len(choices) != 1 or d.get("error"):
                raise ValueError("Expected one completion")
            choice = choices[0]
            message = choice["message"]
            if (message.get("role") not in (None, "assistant") or message.get("tool_calls")
                    or message.get("function_call") or message.get("refusal")
                    or choice.get("index", 0) != 0):
                raise ValueError("Expected an assistant message")
            complete = choice.get("finish_reason") == "stop" and message.get("role") == "assistant"
            answer = message.get("content")
            # Private reasoning and truncated responses are never final verdicts.
            if (not isinstance(answer, str) or choice.get("finish_reason") not in (None, "stop")
                    or "<think" in answer.lower() or "</think>" in answer.lower()):
                answer = ""
            verdict = classify_model_verdict(answer)
            # Older adapters may omit a stop marker. Keep a conservative FLAG,
            # but never accept a positive answer without a complete response.
            if verdict == "PASS" and not complete:
                verdict = "UNVERIFIED"
            note = ("No verified final model verdict." if verdict == "UNVERIFIED" or not complete
                    else "Estate model verdict from the final response.")
        except Exception:
            verdict = "UNAVAILABLE"
            note = "Model service unavailable — fail closed."
        gates.append({"gate": "estate_model_verdict", "verdict": verdict, "note": note})
        # Measurement completeness is independent of whether the model flagged risk.
        state = "MEASURED" if complete and verdict in ("PASS", "FLAG") else "PARTIAL"
    return {"state": state,
            "gates": gates,
            "doctrine": "PURIQ abstains when the data is stale, the tape drifts, or the regime exceeds your mandate — the edge is knowing when NOT to trade."}


@app.get("/api/cases")
def cases():
    """The frozen assurance cases — the kernel's abstention battery."""
    try:
        return {"state": "MEASURED",
                "cases": json.loads((HERE / "cases.json").read_text())[:8]}
    except Exception:
        return {"state": "UNAVAILABLE", "cases": []}


@app.get("/healthz")
def healthz():
    return {"ok": True, "service": "puriq-markets"}


app.mount("/", StaticFiles(directory=str(HERE / "static"), html=True), name="static")
