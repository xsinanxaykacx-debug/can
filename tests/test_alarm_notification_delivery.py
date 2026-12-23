"""Alarm bildirimlerinin SSE/poll ve sekmeler arasında tekilleştirilmesi."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import exor_dk_server as srv  # noqa: E402


def test_alarm_notifications_are_shared_across_browser_tabs():
    assert "localStorage.getItem(key)" in srv.HTML_PAGE
    assert "localStorage.setItem(key,JSON.stringify(ids.slice(-1000)))" in srv.HTML_PAGE
    assert "shared.includes(String(ev.id))" in srv.HTML_PAGE


def test_alarm_polling_is_only_a_fallback_when_sse_is_disconnected():
    assert (
        "setInterval(()=>{if(!SSE_SOURCE||SSE_SOURCE.readyState!==EventSource.OPEN)"
        "pollAlarms();},10000);"
    ) in srv.HTML_PAGE
    assert "setInterval(pollAlarms,10000);" not in srv.HTML_PAGE
