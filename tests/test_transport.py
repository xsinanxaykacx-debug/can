"""Deterministic tests for HTTP retry, backoff and auth failure behavior."""
import io
from email.message import Message
from urllib.error import HTTPError, URLError

import pytest

from ingestion.transport import request_json


class Response:
    status = 200

    def __init__(self, payload=b'{"ok":true}', headers=None):
        self.payload = payload
        self.headers = headers or Message()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.payload


def http_error(code, retry_after=None):
    headers = Message()
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    return HTTPError("https://provider.invalid/feed", code, "test", headers, io.BytesIO())


def test_retries_429_and_honors_retry_after():
    calls, sleeps = [], []

    def opener(request, timeout):
        calls.append((request.full_url, timeout))
        if len(calls) == 1:
            raise http_error(429, "2")
        return Response()

    result = request_json(
        "https://provider.invalid/feed", opener=opener,
        sleep=sleeps.append, random_value=lambda: 0.0,
    )
    assert result == {"ok": True}
    assert len(calls) == 2
    assert sleeps == [2.0]


@pytest.mark.parametrize("failure", [
    http_error(500), http_error(502), http_error(503), http_error(504),
    URLError("connection reset"), TimeoutError("read timed out"),
])
def test_retries_transient_server_and_network_failures(failure):
    calls, sleeps = [], []

    def opener(request, timeout):
        calls.append(1)
        if len(calls) < 3:
            raise failure
        return Response()

    result = request_json(
        "https://provider.invalid/feed", opener=opener,
        sleep=sleeps.append, random_value=lambda: 0.5,
    )
    assert result == {"ok": True}
    assert len(calls) == 3
    assert sleeps == [0.25, 0.5]


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_does_not_retry_client_or_auth_failures(status):
    calls = []

    def opener(request, timeout):
        calls.append(1)
        raise http_error(status)

    with pytest.raises(HTTPError):
        request_json(
            "https://provider.invalid/feed", opener=opener,
            sleep=lambda _: pytest.fail("non-retryable response slept"),
        )
    assert len(calls) == 1


def test_caps_attempts_and_never_returns_partial_data():
    calls, sleeps = [], []

    def opener(request, timeout):
        calls.append(1)
        raise http_error(503)

    with pytest.raises(HTTPError):
        request_json(
            "https://provider.invalid/feed", opener=opener,
            max_attempts=3, sleep=sleeps.append,
            random_value=lambda: 1.0,
        )
    assert len(calls) == 3
    assert sleeps == [0.5, 1.0]


def test_invalid_json_is_not_retried():
    calls = []

    def opener(request, timeout):
        calls.append(1)
        return Response(b"not-json")

    with pytest.raises(ValueError):
        request_json(
            "https://provider.invalid/feed", opener=opener,
            sleep=lambda _: pytest.fail("invalid JSON must not retry"),
        )
    assert len(calls) == 1
