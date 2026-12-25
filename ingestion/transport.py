"""Bounded HTTP JSON transport with retry/backoff for live providers."""
import gzip
import json
import random
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


RETRYABLE_HTTP = {429, 500, 502, 503, 504}


def _retry_after_seconds(value):
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        try:
            when = parsedate_to_datetime(raw)
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def request_json(
    url,
    *,
    headers=None,
    timeout=15,
    opener=urlopen,
    sleep=time.sleep,
    random_value=random.random,
    max_attempts=4,
    base_delay=0.5,
    max_delay=15.0,
):
    """Fetch JSON; retry transient HTTP/network failures with capped jitter.

    Authentication/client errors (including 401/403) and malformed JSON are
    surfaced immediately. Retry-After is honored for 429/503 responses.
    """
    attempts = max(1, int(max_attempts))
    for attempt in range(1, attempts + 1):
        try:
            request = Request(url, headers=dict(headers or {}))
            with opener(request, timeout=timeout) as response:
                status = getattr(response, "status", None)
                if status in RETRYABLE_HTTP:
                    raise HTTPError(url, status, "retryable HTTP status", response.headers, None)
                raw = response.read()
                response_headers = getattr(response, "headers", {})
                if (
                    str(response_headers.get("Content-Encoding", "")).lower() == "gzip"
                    or raw[:2] == b"\\x1f\\x8b"
                ):
                    raw = gzip.decompress(raw)
            return json.loads(raw.decode("utf-8", errors="replace"))
        except HTTPError as exc:
            if exc.code not in RETRYABLE_HTTP or attempt >= attempts:
                raise
            retry_after = _retry_after_seconds(exc.headers.get("Retry-After"))
        except (URLError, TimeoutError, OSError) as exc:
            if attempt >= attempts:
                raise
            retry_after = None

        ceiling = min(float(max_delay), float(base_delay) * (2 ** (attempt - 1)))
        jitter = max(0.0, min(1.0, float(random_value()))) * ceiling
        delay = max(retry_after or 0.0, jitter)
        sleep(min(float(max_delay), delay))

    raise RuntimeError("HTTP retry loop exited unexpectedly")
