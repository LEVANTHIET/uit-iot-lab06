"""Kiểm thử gom bản ghi lưu trữ, lọc đa điều kiện và xuất CSV/Excel."""

import csv
from pathlib import Path
import tempfile
import unittest

from hypothesis import given, strategies as st
from openpyxl import load_workbook

from common.constants import STATUS_UNKNOWN, STATUS_VERIFIED, UNKNOWN_STUDENT
from core.storage_records import (
    CSV_HEADERS,
    StorageRow,
    assemble_storage_rows,
    export_rows_to_csv,
    export_rows_to_xlsx,
    filter_storage_rows,
)


def _sample_rows() -> list[StorageRow]:
    """Tạo danh sách StorageRow mẫu phục vụ kiểm thử lọc và xuất báo cáo."""
    return [
        StorageRow(
            device_id="dev-1",
            device_name="Room-C101",
            ts_ms=1797304600000,
            timestamp="10:16:40 15/12/2026",
            room_id="Room-C101",
            student_name="Lê Văn Thiết",
            confidence=0.94,
            status=STATUS_VERIFIED,
        ),
        StorageRow(
            device_id="dev-2",
            device_name="Room-C102",
            ts_ms=1797304500000,
            timestamp="10:15:00 15/12/2026",
            room_id="Room-C102",
            student_name=UNKNOWN_STUDENT,
            confidence=0.38,
            status=STATUS_UNKNOWN,
        ),
        StorageRow(
            device_id="dev-3",
            device_name="Room-E301",
            ts_ms=1797304400000,
            timestamp="10:13:20 15/12/2026",
            room_id="Room-E301",
            student_name="Hồ Hoàng Tiến",
            confidence=0.89,
            status=STATUS_VERIFIED,
        ),
    ]


class TestAssembleAndFilterStorageRows(unittest.TestCase):
    """Kiểm chứng gom chuỗi điểm timeseries theo ts và bộ lọc đa điều kiện."""

    def test_assemble_storage_rows_groups_by_ts_and_sorts_desc(self) -> None:
        ts_old = 1797304500000
        ts_new = 1797304560000
        payload = {
            "timestamp": [
                {"ts": ts_old, "value": "10:15:00 15/12/2026"},
                {"ts": ts_new, "value": "10:16:00 15/12/2026"},
            ],
            "room_id": [
                {"ts": ts_old, "value": "Room-C101"},
                {"ts": ts_new, "value": "Room-C101"},
            ],
            "student_name": [
                {"ts": ts_old, "value": "Lê Văn Thiết"},
                {"ts": ts_new, "value": "Unknown"},
            ],
            "confidence": [
                {"ts": ts_old, "value": "0.95"},
                {"ts": ts_new, "value": "0.35"},
            ],
            "status": [
                {"ts": ts_old, "value": STATUS_VERIFIED},
                {"ts": ts_new, "value": STATUS_UNKNOWN},
            ],
        }
        rows = assemble_storage_rows("dev-1", "Room-C101", payload)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].ts_ms, ts_new)
        self.assertEqual(rows[0].student_name, UNKNOWN_STUDENT)
        self.assertEqual(rows[0].status, STATUS_UNKNOWN)
        self.assertEqual(rows[1].ts_ms, ts_old)
        self.assertEqual(rows[1].student_name, "Lê Văn Thiết")
        self.assertAlmostEqual(rows[1].confidence, 0.95, places=2)

    def test_assemble_storage_rows_handles_missing_optional_keys(self) -> None:
        ts_val = 1797304530000
        payload = {
            "student_name": [{"ts": ts_val, "value": "Nguyễn Võ Minh Trí"}],
            "confidence": [{"ts": ts_val, "value": "not-a-number"}],
        }
        rows = assemble_storage_rows("dev-2", "Room-C102", payload)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row.room_id, "Room-C102")
        self.assertEqual(row.student_name, "Nguyễn Võ Minh Trí")
        self.assertEqual(row.confidence, 0.0)
        self.assertEqual(row.status, STATUS_VERIFIED)
        self.assertRegex(row.timestamp, r"^\d{2}:\d{2}:\d{2} \d{2}/\d{2}/\d{4}$")

    @given(
        room_filter=st.sampled_from(["", "Room-C101", "Room-C102", "Room-E301"]),
        status_filter=st.sampled_from(["", STATUS_VERIFIED, STATUS_UNKNOWN]),
    )
    def test_filter_storage_rows_invariants(self, room_filter: str, status_filter: str) -> None:
        rows = _sample_rows()
        filtered = filter_storage_rows(rows, room_id=room_filter, status=status_filter)
        self.assertLessEqual(len(filtered), len(rows))
        for item in filtered:
            if room_filter:
                self.assertEqual(item.room_id, room_filter)
            if status_filter:
                self.assertEqual(item.status, status_filter)

    def test_filter_by_student_and_query(self) -> None:
        rows = _sample_rows()
        by_student = filter_storage_rows(rows, student_name="Lê Văn Thiết")
        self.assertEqual(len(by_student), 1)
        self.assertEqual(by_student[0].room_id, "Room-C101")

        by_query = filter_storage_rows(rows, query="e301")
        self.assertEqual(len(by_query), 1)
        self.assertEqual(by_query[0].student_name, "Hồ Hoàng Tiến")


class TestExportReports(unittest.TestCase):
    """Kiểm chứng xuất tệp CSV UTF-8 BOM và Excel (.xlsx) chuẩn tiếng Việt."""

    def test_export_rows_to_csv_utf8_bom(self) -> None:
        rows = _sample_rows()
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = export_rows_to_csv(rows, Path(tmp) / "reports" / "attendance.csv")
            raw_bytes = csv_path.read_bytes()
            self.assertTrue(raw_bytes.startswith(b"\xef\xbb\xbf"))
            text = raw_bytes.decode("utf-8-sig")
            parsed = list(csv.reader(text.splitlines()))
            self.assertEqual(tuple(parsed[0]), CSV_HEADERS)
            self.assertEqual(len(parsed), 4)
            self.assertEqual(parsed[1][2], "Lê Văn Thiết")
            self.assertEqual(parsed[1][3], "94.0")

    def test_export_rows_to_xlsx_matches_headers_and_rows(self) -> None:
        rows = _sample_rows()
        with tempfile.TemporaryDirectory() as tmp:
            xlsx_path = export_rows_to_xlsx(rows, Path(tmp) / "reports" / "attendance.xlsx")
            wb = load_workbook(xlsx_path)
            ws = wb.active
            sheet_rows = list(ws.iter_rows(values_only=True))
            self.assertEqual(tuple(sheet_rows[0]), CSV_HEADERS)
            self.assertEqual(len(sheet_rows), 4)
            self.assertEqual(sheet_rows[1][1], "Room-C101")
            self.assertEqual(sheet_rows[1][2], "Lê Văn Thiết")
            self.assertEqual(sheet_rows[2][4], STATUS_UNKNOWN)


if __name__ == "__main__":
    unittest.main()
