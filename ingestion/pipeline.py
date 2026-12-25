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



def capture_provider_response(
    response, *, enabled, adapter, get_connection, on_match_info=None
):
    """Route supplementary provider responses through the ingestion boundary."""
    from datetime import datetime

    if not enabled:
        return None
    response_url = str(getattr(response, "url", "") or "")
    target = adapter.classify_feed_url(response_url)
    if not target:
        return None

    feed, match_id = target
    captured_at = datetime.now().isoformat(timespec="milliseconds")
    status = getattr(response, "status", None)
    conn = get_connection()
    if conn is None:
        print(f"[SPORTRADAR DB] {feed} maç={match_id}: SQLite bağlantısı yok.")
        return None

    payload = None
    try:
        if int(status or 0) != 200:
            result = adapter.capture_response(
                conn, response_url, status, None, captured_at
            )
        else:
            try:
                payload = response.json()
            except Exception as exc:
                adapter.record_feed_error(
                    conn, response_url, f"JSON okunamadı: {exc}",
                    captured_at, http_status=status,
                )
                print(
                    f"[SPORTRADAR HATA] {feed} maç={match_id}: "
                    f"JSON okunamadı ({type(exc).__name__})."
                )
                return None
            result = adapter.capture_response(
                conn, response_url, status, payload, captured_at
            )

        if (
            feed == "match_info" and payload is not None and result
            and result.get("captured") and on_match_info is not None
        ):
            on_match_info(match_id, payload, captured_at, result)

        if result and result.get("captured"):
            detail = (
                f"istatistik_kaydedildi={result.get('stats_saved')}"
                if feed == "match_detailsextended"
                else (
                    f"değişen_olay={result.get('events_changed')}"
                    if feed == "match_timelinedelta"
                    else "maç_bilgisi_güncellendi"
                )
            )
            print(f"[SPORTRADAR] {feed} maç={match_id} {detail}")
        elif result:
            print(
                f"[SPORTRADAR HTTP] {feed} maç={match_id} "
                f"durum={result.get('reason')}"
            )
        return result
    except Exception as exc:
        try:
            adapter.record_feed_error(
                conn, response_url, f"{type(exc).__name__}: {exc}",
                captured_at, http_status=status,
            )
        except Exception:
            pass
        print(
            f"[SPORTRADAR HATA] {feed} maç={match_id}: "
            f"{type(exc).__name__}: {str(exc)[:300]}"
        )
        return None
