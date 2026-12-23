import importlib.util
import json
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("exor_dk_server", ROOT / "exor_dk_server.py")
server = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(server)


@unittest.skipUnless(server.HAS_XLSX, "openpyxl is not installed")
class HourlyArchiveExportTests(unittest.TestCase):
    def test_filtered_hourly_snapshots_merge_into_one_sheet_without_duplicate_matches(self):
        from openpyxl import load_workbook

        with tempfile.TemporaryDirectory() as tmp:
            original_out_dir = server.OUT_DIR
            original_archive_path = server.ARCHIVE_JSON_PATH
            server.OUT_DIR = tmp
            server.ARCHIVE_JSON_PATH = str(Path(tmp, "hourly-archive.json"))
            try:
                match_20 = {
                    "date": "2026-12-19", "time": "20:00",
                    "league": "Test League", "home": "Same Home", "away": "Same Away",
                    "last_score": "0-0", "minute": "20",
                    "dk": {"20": {"SK": "0-0", "MS1": "2.10"}},
                }
                match_21 = {
                    **match_20,
                    "last_score": "1-0", "minute": "35",
                    "dk": {"20": {"SK": "0-0", "MS1": "2.10"},
                           "35": {"SK": "1-0", "MS1": "1.85"}},
                }
                snapshots = [
                    {"captured_at": "2026-12-19T19:00", "rows": [{"date": "2026-12-19", "time": "19:00", "home": "Before", "away": "Range", "dk": {}}]},
                    {"captured_at": "2026-12-19T20:00", "rows": [match_20]},
                    {"captured_at": "2026-12-19T21:00", "rows": [match_21, {"date": "2026-12-19", "time": "21:00", "home": "Other", "away": "Match", "dk": {}}]},
                    {"captured_at": "2026-12-19T22:00", "rows": [match_21]},
                    {"captured_at": "2026-12-19T23:00", "rows": [{"date": "2026-12-19", "time": "23:00", "home": "After", "away": "Range", "dk": {}}]},
                ]
                Path(server.ARCHIVE_JSON_PATH).write_text(
                    json.dumps({"format": "exor-hourly-archive-v1", "snapshots": snapshots}),
                    encoding="utf-8",
                )

                output = Path(tmp, "selected.xlsx")
                _, backup_count, row_count = server.export_hourly_backups_to_xlsx(
                    str(output),
                    datetime(2026, 12, 19, 20, 0),
                    datetime(2026, 12, 19, 22, 0),
                )

                self.assertEqual(backup_count, 5)
                self.assertEqual(row_count, 2)
                workbook = load_workbook(output, read_only=True, data_only=True)
                self.assertEqual(workbook.sheetnames, ["Saatlik_Arsiv"])
                ws = workbook["Saatlik_Arsiv"]
                self.assertEqual(ws.max_row, 4)
                self.assertEqual(ws["D3"].value, "Same Home")
                self.assertEqual(ws["F3"].value, "1-0")
                self.assertEqual(ws["D4"].value, "Other")
                dk20_col = 8 + server.FIXED_MINUTE_KEYS.index("20") * len(server.DK_COLS[:-1])
                self.assertEqual(ws.cell(3, dk20_col).value, "0-0")
                self.assertEqual(ws.cell(3, dk20_col + 1).value, 2.1)
                dk35_col = 8 + server.FIXED_MINUTE_KEYS.index("35") * len(server.DK_COLS[:-1])
                self.assertEqual(ws.cell(3, dk35_col).value, "1-0")
                self.assertEqual(ws.cell(3, dk35_col + 1).value, 1.85)
                workbook.close()
            finally:
                server.OUT_DIR = original_out_dir
                server.ARCHIVE_JSON_PATH = original_archive_path

    def test_missing_hourly_archive_range_returns_clear_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            original_out_dir = server.OUT_DIR
            original_archive_path = server.ARCHIVE_JSON_PATH
            server.OUT_DIR = tmp
            server.ARCHIVE_JSON_PATH = str(Path(tmp, "hourly-archive.json"))
            try:
                with self.assertRaises(FileNotFoundError):
                    server.export_hourly_backups_to_xlsx(
                        str(Path(tmp, "empty.xlsx")),
                        datetime(2026, 12, 19, 20, 0),
                        datetime(2026, 12, 19, 22, 0),
                    )
            finally:
                server.OUT_DIR = original_out_dir
                server.ARCHIVE_JSON_PATH = original_archive_path

    def test_legacy_hourly_json_files_migrate_into_one_archive_and_are_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            original_out_dir = server.OUT_DIR
            original_archive_path = server.ARCHIVE_JSON_PATH
            original_key = server.LAST_BACKUP_KEY
            original_file = server.LAST_BACKUP_FILE
            server.OUT_DIR = tmp
            server.ARCHIVE_JSON_PATH = str(Path(tmp, "exor-dk-saatlik-arsiv.json"))
            server.LAST_BACKUP_KEY = ""
            server.LAST_BACKUP_FILE = ""
            try:
                legacy_path = Path(tmp, "exor-dk-matris_20261219_2000.json")
                legacy_path.write_text(
                    json.dumps({"rows": [{"home": "Migrated", "away": "Match"}]}),
                    encoding="utf-8",
                )
                server.migrate_hourly_backups_to_single_archive()
                archive = json.loads(Path(server.ARCHIVE_JSON_PATH).read_text(encoding="utf-8"))
                self.assertEqual(len(archive["snapshots"]), 1)
                self.assertEqual(archive["snapshots"][0]["captured_at"], "2026-12-19T20:00")
                self.assertEqual(archive["snapshots"][0]["rows"][0]["home"], "Migrated")
                self.assertFalse(legacy_path.exists())
            finally:
                server.OUT_DIR = original_out_dir
                server.ARCHIVE_JSON_PATH = original_archive_path
                server.LAST_BACKUP_KEY = original_key
                server.LAST_BACKUP_FILE = original_file

    def test_http_download_applies_date_time_filters_and_reports_row_count(self):
        from openpyxl import load_workbook

        with tempfile.TemporaryDirectory() as tmp:
            original_out_dir = server.OUT_DIR
            original_archive_path = server.ARCHIVE_JSON_PATH
            server.OUT_DIR = tmp
            server.ARCHIVE_JSON_PATH = str(Path(tmp, "hourly-archive.json"))
            try:
                rows = [
                    {"date": "2026-12-19", "time": "19:00", "home": "Before", "away": "Range", "dk": {}},
                    {"date": "2026-12-19", "time": "20:00", "home": "Inside", "away": "Range", "dk": {}},
                    {"date": "2026-12-19", "time": "21:00", "home": "After", "away": "Range", "dk": {}},
                ]
                Path(server.ARCHIVE_JSON_PATH).write_text(
                    json.dumps({
                        "format": "exor-hourly-archive-v1",
                        "snapshots": [
                            {"captured_at": "2026-12-19T21:00", "rows": rows}
                        ],
                    }),
                    encoding="utf-8",
                )

                httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                try:
                    query = urlencode({
                        "from": "2026-12-19T20:00",
                        "to": "2026-12-19T20:00",
                    })
                    with urlopen(f"http://127.0.0.1:{httpd.server_port}/download-xlsx?{query}") as response:
                        self.assertEqual(response.headers["X-EXOR-Filter-From"], "2026-12-19T20:00")
                        self.assertEqual(response.headers["X-EXOR-Filter-To"], "2026-12-19T20:00")
                        self.assertEqual(response.headers["X-EXOR-Export-Rows"], "1")
                        workbook_path = Path(tmp, "http-result.xlsx")
                        workbook_path.write_bytes(response.read())

                    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
                    ws = workbook["Saatlik_Arsiv"]
                    self.assertEqual(ws.max_row, 3)
                    self.assertEqual(ws["D3"].value, "Inside")
                    workbook.close()

                    with self.assertRaises(HTTPError) as error:
                        urlopen(f"http://127.0.0.1:{httpd.server_port}/download-xlsx")
                    self.assertEqual(error.exception.code, 400)
                finally:
                    httpd.shutdown()
                    httpd.server_close()
                    thread.join(timeout=2)
            finally:
                server.OUT_DIR = original_out_dir
                server.ARCHIVE_JSON_PATH = original_archive_path

    def test_reversed_date_time_range_is_rejected(self):
        with self.assertRaises(ValueError):
            server.find_hourly_json_backups(
                datetime(2026, 12, 19, 22, 0),
                datetime(2026, 12, 19, 20, 0),
            )


if __name__ == "__main__":
    unittest.main(verbosity=2)
