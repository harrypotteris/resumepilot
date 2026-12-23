"""pytest tests for the retry and error handling in resumepilot_mcp_server.py

Run:  pip install pytest && pytest -q
No real backend is needed: httpx.MockTransport fakes the FastAPI server.
"""

import asyncio

import httpx
import pytest

from resumepilot_mcp_server import RetrievalError, post_with_retry

URL = "http://test/retrieve"
PAYLOAD = {"query": "skills", "top_k": 3}


def run(handler, **kwargs):
    """Call post_with_retry against a fake backend and return (result, number_of_calls)."""
    calls = {"n": 0}

    def counting_handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return handler(calls["n"], request)

    async def go():
        transport = httpx.MockTransport(counting_handler)
        async with httpx.AsyncClient(transport=transport) as client:
            return await post_with_retry(client, URL, PAYLOAD, base_delay=0, **kwargs)

    try:
        return asyncio.run(go()), calls["n"]
    except RetrievalError as exc:
        return exc, calls["n"]


def test_success_first_try():
    result, n = run(lambda i, r: httpx.Response(200, json=[{"text": "Python"}]), max_attempts=3)
    assert result == [{"text": "Python"}]
    assert n == 1


def test_recovers_after_transient_503s():
    def handler(i, request):
        return httpx.Response(503) if i < 3 else httpx.Response(200, json=[{"text": "C++"}])

    result, n = run(handler, max_attempts=3)
    assert result == [{"text": "C++"}]
    assert n == 3


def test_gives_up_after_max_attempts():
    result, n = run(lambda i, r: httpx.Response(500), max_attempts=3)
    assert isinstance(result, RetrievalError)
    assert "after 3 attempts" in str(result)
    assert n == 3


def test_retries_network_errors():
    def handler(i, request):
        if i < 2:
            raise httpx.ConnectError("connection refused")
        return httpx.Response(200, json=[])

    result, n = run(handler, max_attempts=3)
    assert result == []
    assert n == 2


def test_does_not_retry_client_errors():
    result, n = run(lambda i, r: httpx.Response(422, text="bad query"), max_attempts=3)
    assert isinstance(result, RetrievalError)
    assert "HTTP 422" in str(result)
    assert n == 1


def test_invalid_json_is_reported():
    result, n = run(lambda i, r: httpx.Response(200, text="not json"), max_attempts=3)
    assert isinstance(result, RetrievalError)
    assert "not valid JSON" in str(result)
    assert n == 1
