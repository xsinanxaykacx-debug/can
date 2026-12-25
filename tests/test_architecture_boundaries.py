"""Architecture boundaries and single-worker ingestion regression tests."""
import threading


def test_legacy_imports_resolve_to_domain_modules():
    import db
    import sportradar
    from storage import sqlite
    from ingestion import sportradar as sr_ingestion

    assert db is sqlite
    assert sportradar is sr_ingestion
    assert callable(db.connect)
    assert callable(db.find_similar_live_matches)
    assert callable(db.stats_summary)
    assert callable(sportradar.capture_response)


def test_pipeline_routes_all_modes_through_one_ingest_callback():
    from ingestion.pipeline import fetch_once

    writes = []
    fetch_calls = []

    def fetch_live(url=""):
        fetch_calls.append(url)
        return [{"event_id": "42"}]

    def ingest(events, source_label):
        writes.append((events, source_label))

    def mock_events():
        return [{"event_id": "mock-1"}]

    fetch_once("iddaa", "", fetch_live=fetch_live, ingest=ingest, mock_events=mock_events)
    fetch_once("url", "https://example.test/feed", fetch_live=fetch_live, ingest=ingest, mock_events=mock_events)
    fetch_once("mock", "", fetch_live=fetch_live, ingest=ingest, mock_events=mock_events)

    assert [label for _, label in writes] == ["iddaa", "url", "mock"]
    assert fetch_calls == ["", "https://example.test/feed"]
    assert [events[0]["event_id"] for events, _ in writes] == ["42", "42", "mock-1"]


def test_poll_loop_has_one_stop_aware_wait_per_cycle():
    from ingestion.pipeline import poll_loop

    class StopAfterFirstWait:
        def __init__(self):
            self.stopped = False
            self.waits = []

        def is_set(self):
            return self.stopped

        def wait(self, seconds):
            self.waits.append(seconds)
            self.stopped = True
            return True

    stop = StopAfterFirstWait()
    calls = []
    poll_loop(stop, "iddaa", "", 15, lambda mode, url: calls.append((mode, url)), lambda exc: None)

    assert calls == [("iddaa", "")]
    assert stop.waits == [15]


def test_start_polling_refuses_a_second_live_worker(monkeypatch):
    import exor_dk_server as srv

    release = threading.Event()
    monkeypatch.setattr(srv, "POLL_THREAD", None)
    monkeypatch.setattr(srv, "POLL_STOP", threading.Event())

    def blocking_loop(mode, url, interval):
        release.wait(2)

    monkeypatch.setattr(srv, "poll_loop", blocking_loop)
    assert srv.start_polling("iddaa", "", 15) is True
    first = srv.POLL_THREAD
    assert first is not None and first.is_alive()
    assert srv.start_polling("iddaa", "", 15) is False
    release.set()
    first.join(timeout=2)
    assert not first.is_alive()



def test_api_resolves_the_loaded_application_module():
    import api
    import exor_dk_server as srv

    assert api._get_app() is srv


def test_api_uses_main_module_when_server_is_started_as_script(monkeypatch):
    import api
    import sys
    from types import SimpleNamespace

    main_app = SimpleNamespace(POLL_STOP=object(), ingest=object())
    monkeypatch.delitem(sys.modules, "exor_dk_server", raising=False)
    monkeypatch.setitem(sys.modules, "__main__", main_app)

    assert api._get_app() is main_app



def test_provider_feed_is_dispatched_through_ingestion_boundary():
    from ingestion.pipeline import capture_provider_response

    calls = []
    connection = object()

    class Adapter:
        def classify_feed_url(self, url):
            return ("match_info", "provider-7")

        def capture_response(self, conn, url, status, payload, captured_at):
            calls.append(("capture", conn, url, status, payload))
            return {"captured": True, "match_saved": True}

        def record_feed_error(self, *args, **kwargs):
            calls.append(("error", args, kwargs))

    class Response:
        url = "https://provider.test/match_info/7"
        status = 200

        def json(self):
            return {"match": {"_id": 7}}

    pending = []
    result = capture_provider_response(
        Response(), enabled=True, adapter=Adapter(),
        get_connection=lambda: connection,
        on_match_info=lambda *args: pending.append(args),
    )

    assert result == {"captured": True, "match_saved": True}
    assert calls[0][0] == "capture"
    assert calls[0][1] is connection
    assert pending and pending[0][0] == "provider-7"


def test_provider_feed_does_not_open_database_when_disabled():
    from ingestion.pipeline import capture_provider_response

    class NeverUsed:
        def classify_feed_url(self, url):
            raise AssertionError("disabled feed must not be classified")

    result = capture_provider_response(
        object(), enabled=False, adapter=NeverUsed(),
        get_connection=lambda: (_ for _ in ()).throw(AssertionError("DB opened")),
    )
    assert result is None



def test_api_handler_binds_live_application_namespace():
    from api import create_handler

    namespace = {"OUT_DIR": "initial"}
    handler = create_handler(namespace)
    assert handler.app.OUT_DIR == "initial"

    handler.app.OUT_DIR = "updated"
    assert namespace["OUT_DIR"] == "updated"
