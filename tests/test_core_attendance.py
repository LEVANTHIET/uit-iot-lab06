"""Kiểm thử đơn vị và Property-Based Test (Hypothesis) cho core/attendance.py."""

import re
import unittest

from hypothesis import given, strategies as st

from common.constants import (
    STATUS_UNKNOWN,
    STATUS_VERIFIED,
    TELEMETRY_KEYS,
    UNKNOWN_STUDENT,
)
from core.attendance import (
    AttendanceDeduplicator,
    build_tb_telemetry_payload,
    create_attendance_event,
    format_attendance_timestamp,
    normalize_student_name,
)

TIMESTAMP_REGEX = re.compile(r"^\d{2}:\d{2}:\d{2} \d{2}/\d{2}/\d{4}$")


class TestAttendanceFormattingAndEvents(unittest.TestCase):
    """Kiểm chứng định dạng thời gian, chuẩn hóa sự kiện và payload Telemetry."""

    @given(
        ts_ms=st.integers(min_value=946684800000, max_value=4102444799000),
        tz_offset=st.integers(min_value=-12, max_value=14),
    )
    def test_format_timestamp_always_matches_pattern(self, ts_ms: int, tz_offset: int) -> None:
        formatted = format_attendance_timestamp(ts_ms, tz_offset_hours=tz_offset)
        self.assertRegex(formatted, TIMESTAMP_REGEX)

    def test_format_timestamp_known_value_utc7(self) -> None:
        # 2026-12-15 03:15:30 UTC -> 10:15:30 15/12/2026 UTC+7
        ts_ms = 1797304530000
        self.assertEqual(format_attendance_timestamp(ts_ms, tz_offset_hours=7), "10:15:30 15/12/2026")

    def test_normalize_student_name_variants(self) -> None:
        self.assertEqual(normalize_student_name(None), UNKNOWN_STUDENT)
        self.assertEqual(normalize_student_name("   "), UNKNOWN_STUDENT)
        self.assertEqual(normalize_student_name("unknown"), UNKNOWN_STUDENT)
        self.assertEqual(normalize_student_name("  UNKNOWN "), UNKNOWN_STUDENT)
        self.assertEqual(normalize_student_name("  Lê Văn Thiết  "), "Lê Văn Thiết")

    @given(confidence=st.floats(min_value=-10.0, max_value=10.0, allow_nan=False))
    def test_create_event_clamps_confidence_and_sets_status(self, confidence: float) -> None:
        ts_ms = 1797304530000
        ev_valid = create_attendance_event("Room-C101", "Lê Văn Thiết", confidence, ts_ms=ts_ms)
        self.assertEqual(ev_valid.status, STATUS_VERIFIED)
        self.assertGreaterEqual(ev_valid.confidence, 0.0)
        self.assertLessEqual(ev_valid.confidence, 1.0)

        ev_unknown = create_attendance_event("Room-C101", "unknown", confidence, ts_ms=ts_ms)
        self.assertEqual(ev_unknown.student_name, UNKNOWN_STUDENT)
        self.assertEqual(ev_unknown.status, STATUS_UNKNOWN)

    def test_build_tb_telemetry_payload_locks_ts_and_keys(self) -> None:
        ts_ms = 1797304530000
        event = create_attendance_event("Room-C102", "Hồ Hoàng Tiến", 0.94567, ts_ms=ts_ms)
        payload = build_tb_telemetry_payload(event)
        self.assertEqual(payload["ts"], ts_ms)
        self.assertEqual(set(payload["values"].keys()), set(TELEMETRY_KEYS))
        self.assertEqual(payload["values"]["room_id"], "Room-C102")
        self.assertEqual(payload["values"]["student_name"], "Hồ Hoàng Tiến")
        self.assertEqual(payload["values"]["status"], STATUS_VERIFIED)
        self.assertAlmostEqual(payload["values"]["confidence"], 0.9457, places=4)


class TestAttendanceDeduplicator(unittest.TestCase):
    """Kiểm chứng cổng giới hạn cửa sổ trượt 5 lần / 60s và chế độ cooldown đơn 30s."""

    @given(
        base_ts=st.integers(min_value=1700000000000, max_value=1900000000000),
        step_ms=st.integers(min_value=1, max_value=10000),
    )
    def test_sliding_window_five_attempts_in_60s(
        self,
        base_ts: int,
        step_ms: int,
    ) -> None:
        dedup = AttendanceDeduplicator()
        for idx in range(5):
            self.assertTrue(dedup.should_store("Room-C101", "Lê Văn Thiết", base_ts + idx * step_ms))
        self.assertFalse(dedup.should_store("Room-C101", "Lê Văn Thiết", base_ts + 5 * step_ms))
        self.assertTrue(dedup.should_store("Room-C101", "Lê Văn Thiết", base_ts + 60000))

    @given(
        base_ts=st.integers(min_value=1700000000000, max_value=1900000000000),
        delta_short=st.integers(min_value=0, max_value=29999),
        delta_long=st.integers(min_value=30000, max_value=120000),
    )
    def test_cooldown_window_same_room_and_student(
        self,
        base_ts: int,
        delta_short: int,
        delta_long: int,
    ) -> None:
        dedup = AttendanceDeduplicator(cooldown_sec=30.0, max_attempts=1)
        self.assertTrue(dedup.should_store("Room-C101", "Lê Văn Thiết", base_ts))
        self.assertFalse(dedup.should_store("Room-C101", "Lê Văn Thiết", base_ts + delta_short))
        self.assertTrue(dedup.should_store("Room-C101", "Lê Văn Thiết", base_ts + delta_long))

    def test_different_room_or_student_stored_immediately(self) -> None:
        dedup = AttendanceDeduplicator(cooldown_sec=30.0, max_attempts=1)
        base_ts = 1797304530000
        self.assertTrue(dedup.should_store("Room-C101", "Lê Văn Thiết", base_ts))
        self.assertTrue(dedup.should_store("Room-C102", "Lê Văn Thiết", base_ts + 1000))
        self.assertTrue(dedup.should_store("Room-C101", "Nguyễn Võ Minh Trí", base_ts + 2000))

    @given(
        base_ts=st.integers(min_value=1700000000000, max_value=1900000000000),
        delta_short=st.integers(min_value=0, max_value=29999),
    )
    def test_unknown_student_stored_first_then_deduplicated(
        self,
        base_ts: int,
        delta_short: int,
    ) -> None:
        dedup = AttendanceDeduplicator(cooldown_sec=30.0, max_attempts=1)
        self.assertTrue(dedup.should_store("Room-E301", "Unknown", base_ts))
        self.assertFalse(dedup.should_store("Room-E301", "  unknown ", base_ts + delta_short))
        self.assertTrue(dedup.should_store("Room-E301", None, base_ts + 30000))

    def test_negative_cooldown_rejected(self) -> None:
        with self.assertRaises(ValueError):
            AttendanceDeduplicator(cooldown_sec=-1.0)
        with self.assertRaises(ValueError):
            AttendanceDeduplicator(max_attempts=0)


if __name__ == "__main__":
    unittest.main()
