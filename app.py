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
import urllib.request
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


@app.get("/api/market")
def market(asset: str = "BTC-USD"):
    if asset not in ASSETS:
        return {"error": "unsupported asset", "allowed": ASSETS}
    try:
        cs = candles(asset)
        ticker = get(f"https://api.exchange.coinbase.com/products/{asset}/ticker")
        last = float(ticker["price"])
        closes = [c["c"] for c in cs][::-1]
        rets = [math.log(closes[i + 1] / closes[i]) for i in range(len(closes) - 1)]
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / max(len(rets) - 1, 1)
        vol_ann = var ** 0.5 * (24 * 365) ** 0.5 * 100
        return {"asset": asset, "state": "MEASURED", "price": last,
                "candles": cs, "vol_annualized_pct": round(vol_ann, 2),
                "source": "Coinbase public API (keyless)", "window": "168h hourly"}
    except Exception as e:
        return {"asset": asset, "state": "UNAVAILABLE", "reason": str(e)[:120]}


@app.get("/api/puriq")
def puriq():
    """The abstention layer: live gates on live data — when NOT to trade."""
    gates = []
    btc_ok = False
    try:
        btc = market("BTC-USD")
        btc_ok = btc.get("state") == "MEASURED"
        if btc.get("state") == "MEASURED":
            vol = btc["vol_annualized_pct"]
            gates.append({"gate": "volatility_regime",
                          "value": f"{vol}%",
                          "verdict": "FLAG" if vol > 80 else "PASS",
                          "note": "annualized hourly-realized vol; >80% = size only what you can hold through a drawdown"})
            cs = btc["candles"]
            if cs:
                drift = abs(btc["price"] - cs[0]["c"]) / cs[0]["c"] * 100
                gates.append({"gate": "tape_vs_candle_drift",
                              "value": f"{drift:.2f}%",
                              "verdict": "FLAG" if drift > 1.0 else "PASS",
                              "note": "live price vs last candle close; >1% = fast tape, widen stops or abstain"})
        else:
            gates.append({"gate": "feed", "verdict": "UNAVAILABLE",
                          "note": "market feed unreachable — no signal served, fail closed"})
    except Exception as e:
        gates.append({"gate": "feed", "verdict": "UNAVAILABLE", "note": str(e)[:100]})
    # THE SOVEREIGN GATE: the estate's own model (Nemotron on the A6000 mesh,
    # served at compute plane :8100) reads the live tape and rules on abstention.
    try:
        btc = market("BTC-USD") if not btc_ok else btc
    except Exception:
        btc = {}
    if btc.get("state") == "MEASURED":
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
            _m = d["choices"][0]["message"]
            ans = (_m.get("content") or _m.get("reasoning_content") or "")[:400]
            _verdict = classify_model_verdict(ans)
            gates.append({"gate": "estate_model_verdict",
                          "verdict": _verdict,
                          "note": f"sovereign gate — Nemotron-3-Nano-4B on the SZL A6000 mesh: {ans[:180]}"})
        except Exception as e:
            gates.append({"gate": "estate_model_verdict", "verdict": "UNAVAILABLE",
                          "note": f"estate compute plane unreachable — fail closed: {str(e)[:90]}"})
    return {"state": "MEASURED" if any(g["verdict"] != "UNAVAILABLE" for g in gates) else "UNAVAILABLE",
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
