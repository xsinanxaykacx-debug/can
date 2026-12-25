"""WebSocket reconnect and retry policy tests."""
import exor_dk_server as srv


def test_ws_retry_delay_uses_bounded_exponential_backoff():
    assert [srv._ws_retry_delay(n, random_value=lambda: 1.0) for n in range(1, 8)] == [
        1, 2, 4, 8, 16, 30, 30
    ]
    assert [srv._ws_retry_delay(n, random_value=lambda: 0.0) for n in range(1, 4)] == [
        0, 0, 0
    ]


def test_sportradar_response_capture_retries_after_startup_failure(monkeypatch):
    class StopSignal:
        def __init__(self):
            self.stopped = False
            self.waits = []

        def is_set(self):
            return self.stopped

        def set(self):
            self.stopped = True

        def wait(self, seconds):
            self.waits.append(seconds)
            return self.stopped

    stop = StopSignal()
    monkeypatch.setattr(srv, "WS_STOP", stop)
    monkeypatch.setattr(srv, "HAS_PLAYWRIGHT", True)
    monkeypatch.setattr(srv, "_ws_retry_delay", lambda failures: 0)

    class Page:
        def on(self, event, callback):
            pass

        def goto(self, *args, **kwargs):
            pass

        def wait_for_timeout(self, milliseconds):
            stop.set()

    class Context:
        def new_page(self):
            return Page()

        def close(self):
            pass

    class Browser:
        def new_context(self):
            return Context()

        def close(self):
            pass

    class Chromium:
        def __init__(self):
            self.launches = 0

        def launch(self, **kwargs):
            self.launches += 1
            if self.launches == 1:
                raise OSError("temporary browser startup failure")
            return Browser()

    chromium = Chromium()

    class Playwright:
        def __init__(self):
            self.chromium = chromium

    class PlaywrightManager:
        def __enter__(self):
            return Playwright()

        def __exit__(self, exc_type, exc, traceback):
            return False

    monkeypatch.setattr(srv, "sync_playwright", lambda: PlaywrightManager(), raising=False)

    srv.sportradar_capture_loop()

    assert chromium.launches == 2
    assert stop.stopped is True
    assert stop.waits == [0]
