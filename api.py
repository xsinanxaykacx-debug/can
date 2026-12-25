"""HTTP API routes for EXOR DK."""
import json, os, threading, time, math, re
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, quote, urlparse

class _AppProxy:
    """Live view of one application module namespace (including importlib loads)."""
    def __init__(self, namespace):
        object.__setattr__(self, "_namespace", namespace)

    def __getattr__(self, name):
        return self._namespace[name]

    def __setattr__(self, name, value):
        self._namespace[name] = value

class Handler(BaseHTTPRequestHandler):

    def log_message(self, *args):
        pass

    def _send(self, code, content_type, body):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):

        app = self.app

        path = urlparse(self.path).path

        if path == "/":

            self._send(
                200,
                "text/html; charset=utf-8",
                app.HTML_PAGE.encode("utf-8")
            )

        elif path == "/stats":

            self._send(
                200,
                "text/html; charset=utf-8",
                app.STATS_PAGE.encode("utf-8")
            )

        elif path == "/api/auto-analysis":

            query = parse_qs(urlparse(self.path).query)
            match_key = (query.get("key") or [""])[0].strip()
            minute_key = (query.get("minute") or [""])[0].strip()
            market_keys = [
                item.strip() for item in (query.get("markets") or [""])[0].split("|")
                if item.strip()
            ]
            if not match_key or len(match_key) > 512 or not minute_key:
                self._send(400, "application/json; charset=utf-8",
                    json.dumps({"error": "Maç anahtarı ve dakika gerekli."}, ensure_ascii=False).encode("utf-8"))
                return
            if not app.HAS_DB:
                self._send(503, "application/json; charset=utf-8",
                    json.dumps({"error": "SQLite katmanı yüklü değil."}, ensure_ascii=False).encode("utf-8"))
                return
            conn = app._db_conn()
            if conn is None:
                self._send(503, "application/json; charset=utf-8",
                    json.dumps({"error": "SQLite bağlantısı kurulamadı."}, ensure_ascii=False).encode("utf-8"))
                return
            try:
                target_slot = app.dbmod.get_match_minute_slot(conn, match_key, minute_key)
                if target_slot is None:
                    self._send(404, "application/json; charset=utf-8",
                        json.dumps({"error": "Seçilen dakika için arşiv kaydı bulunamadı."}, ensure_ascii=False).encode("utf-8"))
                    return
                target_match = conn.execute(
                    "SELECT id FROM matches WHERE match_key=? LIMIT 1", (match_key,)
                ).fetchone()
                result = app.dbmod.run_auto_matching(
                    conn, match_key, minute_key, target_slot["odds"],
                    target_slot["sk"], market_keys=market_keys or None,
                )
                result["target_score"] = target_slot["sk"]
                result["target_markets_detail"] = target_slot["odds"]
                result["target_minute_context"] = app.dbmod.compare_adjacent_minute_odds(
                    conn, target_match["id"], minute_key, market_keys or None,
                ) if target_match else None
            except (ValueError, TypeError) as exc:
                self._send(400, "application/json; charset=utf-8",
                    json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8"))
                return
            except Exception as exc:
                self._send(500, "application/json; charset=utf-8",
                    json.dumps({"error": f"Otomatik analiz yapılamadı: {exc}"}, ensure_ascii=False).encode("utf-8"))
                return
            self._send(200, "application/json; charset=utf-8",
                json.dumps(result, ensure_ascii=False).encode("utf-8"))

        elif path == "/api/similar-matches":

            query = parse_qs(urlparse(self.path).query)
            match_key = (query.get("key") or [""])[0].strip()
            minute_key = (query.get("minute") or [""])[0].strip()
            tolerance_raw = (query.get("tolerance") or ["0.05"])[0].strip()
            market_keys = [
                item.strip() for item in (query.get("markets") or [""])[0].split("|")
                if item.strip()
            ]
            min_minute_raw = (query.get("min_dk") or [""])[0].strip()
            max_minute_raw = (query.get("max_dk") or [""])[0].strip()
            limit_raw = (query.get("limit") or ["500"])[0].strip()
            try:
                result_limit = int(limit_raw)
            except (TypeError, ValueError, OverflowError):
                result_limit = -1
            if result_limit < 0 or result_limit > 500:
                self._send(400, "application/json; charset=utf-8",
                    json.dumps({"error": "limit 0 (tümü) veya 1–500 arasında olmalı."}, ensure_ascii=False).encode("utf-8"))
                return
            if bool(min_minute_raw) != bool(max_minute_raw):
                self._send(
                    400, "application/json; charset=utf-8",
                    json.dumps({"error": "Min DK ve Max DK birlikte girilmeli."}, ensure_ascii=False).encode("utf-8")
                )
                return
            if not match_key or len(match_key) > 512 or not minute_key:
                self._send(
                    400,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "Maç anahtarı ve dakika gerekli."}, ensure_ascii=False).encode("utf-8")
                )
                return
            if not app.HAS_DB:
                self._send(
                    503,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "SQLite katmanı yüklü değil."}, ensure_ascii=False).encode("utf-8")
                )
                return
            conn = app._db_conn()
            if conn is None:
                self._send(
                    503,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "SQLite bağlantısı kurulamadı."}, ensure_ascii=False).encode("utf-8")
                )
                return
            try:
                target_slot = app.dbmod.get_match_minute_slot(conn, match_key, minute_key)
                if target_slot is None:
                    self._send(
                        404,
                        "application/json; charset=utf-8",
                        json.dumps({"error": "Seçilen dakika için arşiv kaydı bulunamadı."}, ensure_ascii=False).encode("utf-8")
                    )
                    return
                result = app.dbmod.find_similar_live_matches(
                    conn, match_key, minute_key, target_slot["odds"],
                    tolerance=tolerance_raw, limit=result_limit, market_keys=market_keys,
                    min_minute=min_minute_raw or None,
                    max_minute=max_minute_raw or None,
                    target_score=target_slot["sk"],
                )
                result["target_score"] = target_slot["sk"]
                result["target_markets_detail"] = target_slot["odds"]
            except ValueError as exc:
                self._send(
                    400,
                    "application/json; charset=utf-8",
                    json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8")
                )
                return
            except Exception as exc:
                self._send(
                    500,
                    "application/json; charset=utf-8",
                    json.dumps({"error": f"Benzer maç analizi yapılamadı: {exc}"}, ensure_ascii=False).encode("utf-8")
                )
                return
            self._send(
                200,
                "application/json; charset=utf-8",
                json.dumps(result, ensure_ascii=False).encode("utf-8")
            )

        elif path == "/api/match-history":

            query = parse_qs(urlparse(self.path).query)
            match_key = (query.get("key") or [""])[0].strip()
            if not match_key or len(match_key) > 512:
                self._send(
                    400,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "Geçerli maç anahtarı gerekli."}, ensure_ascii=False).encode("utf-8")
                )
                return

            if not app.HAS_DB:
                self._send(
                    503,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "SQLite katmanı yüklü değil."}, ensure_ascii=False).encode("utf-8")
                )
                return

            conn = app._db_conn()
            if conn is None:
                self._send(
                    503,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "SQLite bağlantısı kurulamadı."}, ensure_ascii=False).encode("utf-8")
                )
                return

            try:
                history = app.dbmod.get_match_history(conn, match_key)
            except Exception as exc:
                self._send(
                    500,
                    "application/json; charset=utf-8",
                    json.dumps({"error": f"Maç geçmişi okunamadı: {exc}"}, ensure_ascii=False).encode("utf-8")
                )
                return

            if history is None:
                self._send(
                    404,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "Maç SQLite arşivinde bulunamadı."}, ensure_ascii=False).encode("utf-8")
                )
                return

            self._send(
                200,
                "application/json; charset=utf-8",
                json.dumps(history, ensure_ascii=False).encode("utf-8")
            )

        elif path == "/api/ws-log":

            try:
                query = parse_qs(urlparse(self.path).query)
                limit_raw = (query.get("limit") or ["30"])[0]
                entries = app._read_ws_log_tail(limit_raw)
            except ValueError as exc:
                self._send(
                    400,
                    "application/json; charset=utf-8",
                    json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8")
                )
                return
            except OSError as exc:
                self._send(
                    500,
                    "application/json; charset=utf-8",
                    json.dumps({"error": f"WS log okunamadı: {exc}"}, ensure_ascii=False).encode("utf-8")
                )
                return

            payload = json.dumps(
                {"count": len(entries), "entries": entries},
                ensure_ascii=False
            )
            self._send(
                200,
                "application/json; charset=utf-8",
                payload.encode("utf-8")
            )

        elif path == "/api/stats":

            payload = json.dumps(app.stats_payload(), ensure_ascii=False)
            self._send(
                200,
                "application/json; charset=utf-8",
                payload.encode("utf-8")
            )

        elif path == "/api/state":

            with app.LOCK:
                payload = app.state_payload_locked()

            self._send(
                200,
                "application/json; charset=utf-8",
                payload.encode("utf-8")
            )

        elif path == "/api/stream":

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            q = app.BUS.subscribe()
            try:
                with app.LOCK:
                    initial = app.state_payload_locked()
                try:
                    self.wfile.write(
                        f"data: {json.dumps({'type': 'state', 'payload': json.loads(initial)}, ensure_ascii=False)}\n\n".encode("utf-8")
                    )
                    self.wfile.flush()
                except Exception:
                    pass

                last_keepalive = time.time()
                while True:
                    try:
                        msg = q.get(timeout=1.0)
                        self.wfile.write(f"data: {msg}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        last_keepalive = time.time()
                    except Exception:
                        if time.time() - last_keepalive > 25:
                            try:
                                self.wfile.write(b": keep-alive\n\n")
                                self.wfile.flush()
                                last_keepalive = time.time()
                            except Exception:
                                break
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                print(f"[SSE HATA] {exc}")
            finally:
                app.BUS.unsubscribe(q)
            return

        elif path == "/api/alarms":

            with app.LOCK:
                payload = json.dumps(
                    {"alarms": app.ALARMS},
                    ensure_ascii=False
                )

            self._send(
                200,
                "application/json; charset=utf-8",
                payload.encode("utf-8")
            )

        elif path == "/api/alarm-events":

            with app.LOCK:
                events = list(app.ALARM_EVENTS[-50:])

            payload = json.dumps(
                {"events": events},
                ensure_ascii=False
            )

            self._send(
                200,
                "application/json; charset=utf-8",
                payload.encode("utf-8")
            )

        elif path == "/debug":

            if not os.path.exists(app.DEBUG_PATH):
                self._send(
                    404,
                    "text/plain; charset=utf-8",
                    b"Debug dosyasi henuz olusturulmadi."
                )
                return

            with open(app.DEBUG_PATH, "rb") as f:
                self._send(
                    200,
                    "application/json; charset=utf-8",
                    f.read()
                )

        elif path == "/download":

            if not os.path.exists(app.JSON_PATH):
                self._send(
                    404,
                    "text/plain; charset=utf-8",
                    b"JSON henuz olusturulmadi."
                )
                return

            with open(app.JSON_PATH, "rb") as f:
                data = f.read()

            self.send_response(200)
            self.send_header(
                "Content-Type",
                "application/json; charset=utf-8"
            )
            self.send_header(
                "Content-Disposition",
                'attachment; filename="exor-dk-matris.json"'
            )
            self.send_header(
                "Content-Length",
                str(len(data))
            )
            self.end_headers()
            self.wfile.write(data)

        elif path == "/download-csv":

            try:
                query = parse_qs(urlparse(self.path).query)
                needle = (query.get("q") or [""])[0]
                hide_ended_raw = (query.get("hide_ended") or ["1"])[0].strip().lower()
                only_goal_raw = (query.get("only_goal") or ["0"])[0].strip().lower()
                if hide_ended_raw not in ("0", "1", "true", "false"):
                    raise ValueError("hide_ended 0 veya 1 olmalı")
                if only_goal_raw not in ("0", "1", "true", "false"):
                    raise ValueError("only_goal 0 veya 1 olmalı")
                hide_ended = hide_ended_raw in ("1", "true")
                only_goal = only_goal_raw in ("1", "true")
                with app.LOCK:
                    rows_snapshot = [dict(r) for r in app.MATRIX.values()]
                filtered_rows = app.filter_matrix_rows(
                    rows_snapshot, needle, hide_ended, only_goal
                )
                data = app.export_matrix_csv(filtered_rows)
            except Exception as exc:
                self._send(500, "text/plain; charset=utf-8", str(exc).encode("utf-8"))
                return

            self.send_response(200)
            self.send_header(
                "Content-Type",
                "text/csv; charset=utf-8"
            )
            self.send_header(
                "Content-Disposition",
                'attachment; filename="exor-dk-matris.csv"'
            )
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-EXOR-Export-Rows", str(len(filtered_rows)))
            self.send_header("X-EXOR-Filter-Hide-Ended", "1" if hide_ended else "0")
            self.send_header("X-EXOR-Filter-Only-Goal", "1" if only_goal else "0")
            self.send_header("X-EXOR-Filter-Query", app.csv_filter_query_header(needle))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        elif path in ("/download-xlsx", "/download-current-xlsx"):

            try:
                if path == "/download-current-xlsx":
                    if not os.path.exists(app.XLSX_PATH):
                        self._send(404, "text/plain; charset=utf-8", b"Excel dosyasi henuz olusturulmadi.")
                        return
                    with open(app.XLSX_PATH, "rb") as f:
                        data = f.read()
                    download_name = "exor-dk-matris.xlsx"
                else:
                    query = parse_qs(urlparse(self.path).query)
                    def parse_filter_datetime(value):
                        if not value:
                            return None
                        try:
                            return datetime.strptime(value, "%Y-%m-%dT%H:%M")
                        except ValueError as exc:
                            raise ValueError("Tarih/saat biçimi geçersiz.") from exc

                    from_value = (query.get("from") or [""])[0]
                    to_value = (query.get("to") or [""])[0]
                    if not from_value or not to_value:
                        raise ValueError("Filtre uygulanmadı: Başlangıç ve bitiş tarih/saatini birlikte gönder.")
                    start_datetime = parse_filter_datetime(from_value)
                    end_datetime = parse_filter_datetime(to_value)
                    if start_datetime > end_datetime:
                        raise ValueError("Başlangıç tarih/saat bitişten sonra olamaz.")
                    output_path = os.path.join(app.OUT_DIR, "exor-saatlik-arsiv.xlsx")
                    _, backup_count, row_count = app.export_hourly_backups_to_xlsx(
                        output_path, start_datetime, end_datetime
                    )
                    with open(output_path, "rb") as f:
                        data = f.read()
                    download_name = "exor-saatlik-arsiv.xlsx"
            except FileNotFoundError as exc:
                self._send(404, "text/plain; charset=utf-8", str(exc).encode("utf-8"))
                return
            except ValueError as exc:
                self._send(400, "text/plain; charset=utf-8", str(exc).encode("utf-8"))
                return
            except Exception as exc:
                self._send(500, "text/plain; charset=utf-8", str(exc).encode("utf-8"))
                return

            self.send_response(200)
            self.send_header(
                "Content-Type",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
            self.send_header(
                "Content-Disposition",
                f'attachment; filename="{download_name}"'
            )
            self.send_header("Content-Length", str(len(data)))
            if path == "/download-xlsx":
                self.send_header("X-EXOR-Filter-From", start_datetime.strftime("%Y-%m-%dT%H:%M"))
                self.send_header("X-EXOR-Filter-To", end_datetime.strftime("%Y-%m-%dT%H:%M"))
                self.send_header("X-EXOR-Export-Rows", str(row_count))
                self.send_header("X-EXOR-Backup-Snapshots", str(backup_count))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        else:

            self._send(
                404,
                "text/plain; charset=utf-8",
                b"Not found"
            )

    def do_POST(self):

        app = self.app




        length = int(
            self.headers.get("Content-Length") or 0
        )

        raw_body = (
            self.rfile.read(length).decode("utf-8")
            if length else "{}"
        )

        try:
            body = json.loads(raw_body or "{}")
        except json.JSONDecodeError:
            body = {}

        path = urlparse(self.path).path

        mode = body.get("mode", "iddaa")
        url = (body.get("url") or "").strip()

        try:
            interval = max(
                5,
                min(300, int(body.get("interval") or app.DEFAULT_POLL_INTERVAL))
            )
        except (ValueError, TypeError):
            interval = app.DEFAULT_POLL_INTERVAL

        if path == "/api/start":
            started = app.start_polling(mode, url, interval)
            app.start_sportradar_capture()
            with app.LOCK:
                if started:
                    app.LAST_LOG = "Veri toplama başlatıldı. Tek İddaa dakika/oran hattı aktif."
                else:
                    app.LAST_LOG = "Veri toplama zaten çalışıyor veya durdurma işlemi tamamlanıyor."
        elif path == "/api/stop":

            app.POLL_STOP.set()

            with app.LOCK:
                app.LAST_LOG = "Veri toplama durduruldu."

        elif path == "/api/once":

            try:
                app.fetch_once(mode, url)

            except Exception as exc:

                with app.LOCK:
                    app.LAST_LOG = (
                        f"{datetime.now().strftime('%H:%M:%S')} "
                        f"· Hata: {exc}"
                    )

        elif path == "/api/clear":

            with app.LOCK:

                app.MATRIX.clear()
                app.WS_MINUTES.clear()
                app.ALARM_EVENTS.clear()
                app.MOCK_DK = 1
                app.POLL_COUNT = 0

                try:
                    tmp = app.WS_STATE_PATH + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump({}, f, ensure_ascii=False, indent=2)
                    os.replace(tmp, app.WS_STATE_PATH)
                except Exception as exc:
                    print(f"[WS STATE SIFIRLA HATA] {exc}")

                app.save_json_locked()

                # SQLite tarihsel arşiv kalıcıdır. Bu işlem yalnızca canlı
                # çalışma görünümünü sıfırlar; hiçbir arşiv tablosuna DELETE uygulanmaz.
                app.LAST_LOG = (
                    "Canlı görünüm sıfırlandı. SQLite maç, dakika ve oran arşivi korundu."
                )

        elif path == "/api/export":

            try:

                app.export_json_to_xlsx()

                with app.LOCK:
                    app.LAST_LOG = (
                        f"Excel oluşturuldu: {app.XLSX_PATH}"
                    )

            except Exception as exc:

                with app.LOCK:
                    app.LAST_LOG = f"Excel hatası: {exc}"

        elif path == "/api/alarms":

            try:
                alarm_data = app._normalize_alarm_payload(body)
            except ValueError as exc:
                payload = json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8")
                self._send(400, "application/json; charset=utf-8", payload)
                return

            with app.LOCK:
                new_signature = app._alarm_rule_signature(alarm_data)
                duplicate = next(
                    (
                        existing for existing in app.ALARMS.values()
                        if app._alarm_rule_signature(existing) == new_signature
                    ),
                    None,
                )
                if duplicate is not None:
                    payload = json.dumps({
                        "error": "Aynı alarm kuralı zaten kayıtlı.",
                        "alarms": app.ALARMS,
                    }, ensure_ascii=False).encode("utf-8")
                    self._send(409, "application/json; charset=utf-8", payload)
                    return

                alarm_id = app._alarm_id()
                alarm_data.update({
                    "id": alarm_id,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "last_fired_ts": 0,
                    "last_fired_at": "",
                })
                app.ALARMS[alarm_id] = alarm_data
                app.save_alarms_locked()
                payload = json.dumps(
                    {"alarms": app.ALARMS, "id": alarm_id}, ensure_ascii=False
                )

            self._send(200, "application/json; charset=utf-8", payload.encode("utf-8"))
            return

        else:

            self._send(
                404,
                "application/json; charset=utf-8",
                b'{"error":"Not found"}'
            )
            return

        with app.LOCK:
            payload = app.state_payload_locked()

        self._send(
            200,
            "application/json; charset=utf-8",
            payload.encode("utf-8")
        )

    def do_DELETE(self):

        app = self.app
        path = urlparse(self.path).path

        if path.startswith("/api/alarms/"):

            alarm_id = path[len("/api/alarms/"):]

            with app.LOCK:
                if alarm_id in app.ALARMS:
                    del app.ALARMS[alarm_id]
                    app.save_alarms_locked()
                payload = json.dumps(
                    {"alarms": app.ALARMS},
                    ensure_ascii=False
                )

            self._send(
                200,
                "application/json; charset=utf-8",
                payload.encode("utf-8")
            )
            return

        self._send(
            404,
            "application/json; charset=utf-8",
            b'{"error":"Not found"}'
        )





def create_handler(namespace):
    """Create a request handler bound to this exact application instance."""
    class BoundHandler(Handler):
        app = _AppProxy(namespace)

    return BoundHandler
