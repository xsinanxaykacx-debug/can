"""
Excel dışa aktarım bütünlük testleri.
Çalıştırma: pytest tests/test_excel_export_integrity.py -vv
"""
import csv
import gc
import json
import os
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import exor_dk_server as srv  # noqa: E402

try:
    import openpyxl
    HAS_XLSX = True
except ImportError:
    HAS_XLSX = False

pytestmark = pytest.mark.skipif(not HAS_XLSX, reason="openpyxl kurulu değil")


def _make_rows():
    """133 dakika grubunun tamamı dolu tek satır + boş satır."""
    minute_keys = srv.FIXED_MINUTE_KEYS
    dk_full = {}
    for idx, mk in enumerate(minute_keys):
        dk_full[mk] = {
            "SK": f"{idx // 45}-{(idx // 15) % 3}",
            "MS1": f"{(idx % 50) / 10 + 1:.2f}".replace(".", ","),
            "MSX": "3,35",
            "MS2": "4,10",
            "KGV": "1,72",
            "KGY": "2,02",
            "0,5A": "1,10",
            "0,5Ü": "5,50",
            "1,5A": "1,50",
            "1,5Ü": "2,50",
            "2,5A": "1,88",
            "2,5Ü": "1,88",
            "3,5A": "2,80",
            "3,5Ü": "1,40",
            "ts": f"{(idx % 90) // 60:02d}:{(idx % 90) % 60:02d}",
            "MIN": "PEN." if mk == "PEN." else f"{mk}'",
        }

    row_full = {
        "date": "2026-12-19",
        "time": "17:00",
        "league": "Test Ligi",
        "home": "Ev Takımı",
        "away": "Deplasman",
        "last_score": "2-1",
        "minute": "65",
        "active": True,
        "event_id": "123",
        "dk": dk_full,
        "snapshots": [],
    }
    row_empty = {
        "date": "2026-12-20",
        "time": "19:00",
        "league": "Boş Lig",
        "home": "A",
        "away": "B",
        "last_score": "",
        "minute": None,
        "active": False,
        "event_id": "456",
        "dk": {},
        "snapshots": [],
    }
    return [row_full, row_empty]


def _save_json(tmp_path, rows):
    json_path = tmp_path / "matris.json"
    payload = {
        "updated_at": "2026-12-19T17:00:00",
        "poll_count": 1,
        "markets": srv.MARKETS,
        "dk_cols": srv.DK_COLS,
        "minute_keys": srv.FIXED_MINUTE_KEYS,
        "rows": rows,
    }
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False)
    return json_path


def _load_wb_safely(path, retries=3, delay=0.15):
    """Windows'ta dosya kilidi için birkaç kez dene."""
    last_exc = None
    for _ in range(retries):
        try:
            gc.collect()
            time.sleep(delay)
            wb = openpyxl.load_workbook(path, read_only=False, data_only=True)
            return wb
        except PermissionError as exc:
            last_exc = exc
            continue
    raise last_exc


class ExcelExportIntegrityTests:
    def test_all_rows_and_all_133_minute_groups_round_trip(self, tmp_path):
        """
        2 satır (biri tam 133 dakika dolu, biri boş) JSON'a yazılır,
        export_json_to_xlsx ile XLSX'e çevrilir, geri okunur.
        - Satır sayısı 2
        - Grup sayısı 133
        - İlk satırın tüm dakika gruplarında değerler var
        - İkinci satır boş
        """
        rows = _make_rows()
        json_path = _save_json(tmp_path, rows)
        xlsx_path = tmp_path / "matris.xlsx"

        srv.export_json_to_xlsx(str(json_path), str(xlsx_path))

        assert xlsx_path.exists(), "XLSX dosyası oluşmadı"

        wb = _load_wb_safely(str(xlsx_path))
        try:
            ws = wb.active

            # Veri satırları: 3. satırdan itibaren
            data_rows = list(ws.iter_rows(min_row=3, values_only=True))
            assert len(data_rows) == 2, (
                f"Beklenen 2 veri satırı, gelen {len(data_rows)}"
            )

            # İlk satır: 7 meta sütun + 133*14 değer sütunu
            expected_cols = 7 + len(srv.FIXED_MINUTE_KEYS) * (len(srv.MARKETS) + 1)
            assert len(data_rows[0]) == expected_cols, (
                f"Beklenen {expected_cols} sütun, gelen {len(data_rows[0])}"
            )

            # Başlık satırı 2: ilk 7 meta + her dakika grubu için market başlıkları
            header_row = [c.value for c in ws[2]]
            assert header_row[:7] == [
                "Tarih", "Saat", "Lig", "Ev", "Dep", "Son_Skor", "DK"
            ]

            # 133 dakika grubu var mı? (1. satırdaki merged hücreler)
            # Her grup 14 sütun: SK + 13 market
            group_count = (len(header_row) - 7) // 14
            assert group_count == len(srv.FIXED_MINUTE_KEYS), (
                f"Beklenen {len(srv.FIXED_MINUTE_KEYS)} grup, gelen {group_count}"
            )

            # İlk satırın ilk dakika grubunun SK ve MS1 değeri dolu mu?
            first_row = data_rows[0]
            # 7 meta + 0. grup SK (index 7)
            assert first_row[7] is not None and first_row[7] != ""
            # 7 meta + 0. grup MS1 (index 8)
            assert first_row[8] is not None

            # İkinci satır: meta dolu, dakika grupları boş
            second_row = data_rows[1]
            assert second_row[0] == "20.12.2026"
            assert second_row[1] == "19:00"
            # Dakika grubu hücreleri boş
            for idx in range(7, expected_cols):
                assert second_row[idx] in (None, ""), (
                    f"Boş satırın {idx}. sütunu dolu: {second_row[idx]!r}"
                )

        finally:
            try:
                wb.close()
            except Exception:
                pass

    def test_empty_dk_sheet_has_correct_header(self, tmp_path):
        """Hiç satır yokken bile 133 gruplu başlık yazılmalı."""
        json_path = _save_json(tmp_path, [])
        xlsx_path = tmp_path / "empty.xlsx"

        srv.export_json_to_xlsx(str(json_path), str(xlsx_path))

        wb = _load_wb_safely(str(xlsx_path))
        try:
            ws = wb.active
            header_row = [c.value for c in ws[2]]
            expected_cols = 7 + len(srv.FIXED_MINUTE_KEYS) * 14
            assert len(header_row) == expected_cols
            assert header_row[:7] == [
                "Tarih", "Saat", "Lig", "Ev", "Dep", "Son_Skor", "DK"
            ]
        finally:
            try:
                wb.close()
            except Exception:
                pass

    def test_csv_export_round_trip(self, tmp_path):
        """CSV export da aynı şemayı izler; BOM + başlık + 133 grup."""
        rows = _make_rows()
        data = srv.export_matrix_csv(rows)
        text = data.decode("utf-8")
        assert text.startswith("\ufeff")

        lines = text.strip().split("\n")
        assert len(lines) == 3  # başlık + 2 satır

        header = lines[0].lstrip("\ufeff").split(",")
        expected_cols = 7 + len(srv.FIXED_MINUTE_KEYS) * 14
        assert len(header) == expected_cols
        assert header[:7] == [
            "Tarih", "Saat", "Lig", "Ev", "Dep", "Son_Skor", "DK"
        ]
        # İlk grup etiketi
        assert header[7] == "DK1_SK"
        assert header[8] == "DK1_MS1"

        # İlk veri satırı dolu
        first = lines[1].split(",")
        assert len(first) == expected_cols
        assert first[0] == "19.12.2026"
        assert first[6] == "65'"

    def test_boundary_minute_slots_export_to_exact_excel_columns(self, tmp_path):
        boundary_keys = ["90+1", "90+2", "91", "120", "120+1", "120+2", "PEN."]
        dk = {}
        expected = {}
        for idx, minute_key in enumerate(boundary_keys, 1):
            score = f"{idx}-0"
            odd = f"{idx + 1},50"
            dk[minute_key] = {"SK": score, "MS1": odd}
            expected[minute_key] = (score, float(odd.replace(",", ".")))

        rows = [{
            "date": "2026-12-23",
            "time": "20:00",
            "league": "Sinir Testi",
            "home": "Ev",
            "away": "Dep",
            "last_score": "7-0",
            "minute": "PEN.",
            "active": True,
            "event_id": "boundary-1",
            "dk": dk,
            "snapshots": [],
        }]
        json_path = _save_json(tmp_path, rows)
        xlsx_path = tmp_path / "boundary.xlsx"
        srv.export_json_to_xlsx(str(json_path), str(xlsx_path))

        wb = _load_wb_safely(str(xlsx_path))
        try:
            ws = wb.active
            for minute_key, (score, odd) in expected.items():
                minute_index = srv.FIXED_MINUTE_KEYS.index(minute_key)
                score_col = 8 + minute_index * 14
                odd_col = score_col + 1
                label = "PEN." if minute_key == "PEN." else f"DK{minute_key}"
                assert ws.cell(1, score_col).value == label
                assert ws.cell(3, score_col).value == score
                assert ws.cell(3, odd_col).value == odd
                # Kaynakta bulunmayan market hücreleri boş kalmalı.
                assert ws.cell(3, score_col + 2).value is None
            assert ws.cell(3, 7).value == "PEN."
        finally:
            wb.close()

    def test_boundary_minute_slots_export_to_exact_csv_columns(self, tmp_path):
        boundary_keys = ["90+1", "90+2", "91", "120", "120+1", "120+2", "PEN."]
        dk = {}
        expected = {}
        for idx, minute_key in enumerate(boundary_keys, 1):
            score = f"{idx}-0"
            odd = f"{idx + 1},50"
            dk[minute_key] = {"SK": score, "MS1": odd}
            expected[minute_key] = (score, odd)

        rows = [{
            "date": "2026-12-23",
            "time": "20:00",
            "league": "Sinir Testi",
            "home": "Ev",
            "away": "Dep",
            "last_score": "7-0",
            "minute": "PEN.",
            "active": True,
            "event_id": "boundary-2",
            "dk": dk,
            "snapshots": [],
        }]
        exported = srv.export_matrix_csv(rows).decode("utf-8-sig").splitlines()
        parsed = list(csv.reader(exported))
        header, data = parsed[0], parsed[1]

        for minute_key, (score, odd) in expected.items():
            minute_index = srv.FIXED_MINUTE_KEYS.index(minute_key)
            score_col = 7 + minute_index * 14
            assert header[score_col] == (
                f"PEN._SK" if minute_key == "PEN." else f"DK{minute_key}_SK"
            )
            assert data[score_col] == score
            assert data[score_col + 1] == odd
            assert data[score_col + 2] == ""
        assert data[6] == "PEN."

