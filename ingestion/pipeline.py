"""One stop-aware polling worker and canonical ingest dispatch."""


def fetch_once(mode, url, *, fetch_live, ingest, mock_events):
    if mode == "mock":
        ingest(mock_events(), source_label="mock")
    elif mode == "url" and url:
        ingest(fetch_live(url), source_label="url")
    else:
        ingest(fetch_live(), source_label="iddaa")


def poll_loop(stop_event, mode, url, interval, fetch_once_callback, on_error):
    while not stop_event.is_set():
        try:
            fetch_once_callback(mode, url)
        except Exception as exc:
            on_error(exc)
        stop_event.wait(interval)
