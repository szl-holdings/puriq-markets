"""No live markets, model, secrets or proxy. Use the real async HTTP stack over a mock transport."""
import asyncio
import json
import sys
import time
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app  # noqa: E402

HOST = "compute.example.org"
TOKEN = "offline-test-value"
MARKET = {"state": "MEASURED", "price": 100, "vol_annualized_pct": 2, "candles": [{"c": 100}]}


@pytest.fixture(autouse=True)
def configure(monkeypatch):
    monkeypatch.setenv("PURIQ_COMPUTE_HOST", HOST)
    monkeypatch.setenv("PURIQ_COMPUTE_BEARER", TOKEN)
    monkeypatch.setenv("PURIQ_COMPUTE_PLANE_TIMEOUT_S", "3")
    monkeypatch.setattr(app, "market", lambda asset: dict(MARKET, ticker_time=time.time()))


@pytest.mark.parametrize("host,token", [
    ("", TOKEN), (HOST, ""), ("localhost", TOKEN), ("127.0.0.1", TOKEN),
    ("http://compute.example.org", TOKEN), ("name@other.example.org", TOKEN),
    (HOST + "/v1", TOKEN), (HOST + ":1234", TOKEN), (HOST + "?x=y", TOKEN),
    (HOST, "bad\r\nvalue"), (HOST, "two tokens"),
])
def test_no_client_without_operator_pair(host, token, monkeypatch):
    monkeypatch.setenv("PURIQ_COMPUTE_HOST", host)
    monkeypatch.setenv("PURIQ_COMPUTE_BEARER", token)
    with patch.object(app.httpx, "AsyncClient") as client:
        result = asyncio.run(app.puriq())
        client.assert_not_called()
    assert result["state"] == "PARTIAL"
    assert result["gates"][-1]["verdict"] == "UNAVAILABLE"


def reply(content="PROCEED", model=app.MODEL_ID):
    choice = {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": content}}
    return json.dumps({"model": model, "choices": [choice]}).encode()


def run(body, *, status=200, media="application/json", encoding="identity"):
    seen = []

    def handle(request):
        seen.append(request)
        return httpx.Response(status, headers={"Content-Type": media, "Content-Encoding": encoding,
                               "Location": "https://other.example.org/"},
                              stream=httpx.ByteStream(body))

    client = httpx.AsyncClient
    config = {}

    def factory(**kwargs):
        config.update(kwargs)
        return client(transport=httpx.MockTransport(handle), **kwargs)

    with patch.object(app.httpx, "AsyncClient", factory):
        result = asyncio.run(app.puriq())
    assert len(seen) == 1
    req = seen[0]
    assert config == {"timeout": 3.0, "trust_env": False, "follow_redirects": False}
    assert req.method == "POST" and str(req.url) == "https://compute.example.org/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer " + TOKEN
    assert json.loads(req.content)["model"] == app.MODEL_ID
    assert TOKEN not in str(req.url) + req.content.decode() + json.dumps(result)
    return result["state"], result["gates"][-1]["verdict"]


@pytest.mark.parametrize("answer,expected", [
    ("PROCEED", ("MEASURED", "PASS")), ("ABSTAIN", ("MEASURED", "FLAG")),
    ("Proceed", ("PARTIAL", "UNVERIFIED")), ("PROCEED only if ready", ("PARTIAL", "UNVERIFIED")),
])
def test_strict_positive(answer, expected):
    assert run(reply(answer), media="application/json; charset=utf-8") == expected


@pytest.mark.parametrize("status", [202, 301, 302, 307, 308, 401, 403, 429, 500])
def test_bad_status_never_admitted_or_retried(status):
    assert run(reply(), status=status) == ("PARTIAL", "UNAVAILABLE")


@pytest.mark.parametrize("body,options", [
    (reply(model="different"), {}), (reply(), {"media": "text/html"}),
    (reply(), {"encoding": "gzip"}), (b"not-json", {}),
    (reply() + b" " * app.RESPONSE_LIMIT, {}),
    (reply().replace(b'"content":', b'"content":"ABSTAIN", "content":'), {}),
])
def test_invalid_response(body, options):
    assert run(body, **options) == ("PARTIAL", "UNAVAILABLE")


def test_absolute_deadline_cancels_stalled_service():
    cancelled = []

    async def slow(request):
        try:
            await asyncio.sleep(10)
        finally:
            cancelled.append(True)

    client = httpx.AsyncClient
    with patch.object(app.httpx, "AsyncClient",
                      lambda **kw: client(transport=httpx.MockTransport(slow), **kw)):
        with pytest.raises(TimeoutError):
            asyncio.run(app._completion("test", timeout=0.2))
    assert cancelled == [True]


@pytest.mark.parametrize("target,field,value", [
    ("response", "error", {}), ("choice", "error", False), ("message", "error", {}),
    ("message", "refusal", {}), ("message", "function_call", {}),
    ("message", "tool_calls", False), ("choice", "index", False),
    ("response", "extra", float("nan")),
])
def test_malformed_metadata_cannot_yield_a_pass(target, field, value):
    data = json.loads(reply())
    choice = data["choices"][0]
    {"response": data, "choice": choice, "message": choice["message"]}[target][field] = value
    assert run(json.dumps(data).encode()) == ("PARTIAL", "UNAVAILABLE")


def test_expired_at_completion_discards_the_result(monkeypatch):
    source = dict(MARKET, ticker_time=time.time())
    monkeypatch.setattr(app, "market", lambda asset: source)

    async def delayed_completion(question, *, timeout):
        source["ticker_time"] -= 61
        return json.loads(reply())

    monkeypatch.setattr(app, "_completion", delayed_completion)
    result = asyncio.run(app.puriq())
    assert result["state"] == "UNAVAILABLE"
    assert all(g["verdict"] == "UNAVAILABLE" for g in result["gates"])
