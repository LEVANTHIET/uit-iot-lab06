"""Chuẩn hóa sự kiện điểm danh, định dạng mốc thời gian và cổng chống ghi trùng."""

from datetime import datetime, timedelta, timezone
import time
from typing import Any

from common.constants import (
    AttendanceEvent,
    DEFAULT_COOLDOWN_SEC,
    DEFAULT_MAX_ATTEMPTS,
    KEY_CONFIDENCE,
    KEY_ROOM_ID,
    KEY_STATUS,
    KEY_STUDENT_NAME,
    KEY_TIMESTAMP,
    STATUS_UNKNOWN,
    STATUS_VERIFIED,
    UNKNOWN_STUDENT,
)


def format_attendance_timestamp(ts_ms: int, tz_offset_hours: int = 7) -> str:
    """Chuyển đổi epoch milliseconds sang chuỗi 'HH:MM:SS DD/MM/YYYY'."""
    tz = timezone(timedelta(hours=tz_offset_hours))
    dt = datetime.fromtimestamp(ts_ms / 1000.0, tz=tz)
    return dt.strftime("%H:%M:%S %d/%m/%Y")


def normalize_student_name(name: str | None) -> str:
    """Chuẩn hóa tên sinh viên, đưa chuỗi rỗng hoặc 'unknown' về UNKNOWN_STUDENT."""
    if name is None:
        return UNKNOWN_STUDENT
    cleaned = str(name).strip()
    if not cleaned:
        return UNKNOWN_STUDENT
    if cleaned.lower() == UNKNOWN_STUDENT.lower():
        return UNKNOWN_STUDENT
    return cleaned


def create_attendance_event(
    room_id: str,
    student_name: str | None,
    confidence: float,
    ts_ms: int | None = None,
    tz_offset_hours: int = 7,
) -> AttendanceEvent:
    """Tạo đối tượng AttendanceEvent hợp lệ với độ tin cậy giới hạn trong [0.0, 1.0]."""
    resolved_ts = int(time.time() * 1000) if ts_ms is None else int(ts_ms)
    resolved_room = str(room_id).strip()
    resolved_name = normalize_student_name(student_name)
    clamped_confidence = max(0.0, min(1.0, float(confidence)))
    status = STATUS_UNKNOWN if resolved_name == UNKNOWN_STUDENT else STATUS_VERIFIED
    timestamp = format_attendance_timestamp(resolved_ts, tz_offset_hours=tz_offset_hours)
    return AttendanceEvent(
        ts_ms=resolved_ts,
        timestamp=timestamp,
        room_id=resolved_room,
        student_name=resolved_name,
        confidence=clamped_confidence,
        status=status,
    )


def build_tb_telemetry_payload(event: AttendanceEvent) -> dict[str, Any]:
    """Đóng gói sự kiện điểm danh thành payload Telemetry khóa cứng mốc ts."""
    return {
        "ts": event.ts_ms,
        "values": {
            KEY_TIMESTAMP: event.timestamp,
            KEY_ROOM_ID: event.room_id,
            KEY_STUDENT_NAME: event.student_name,
            KEY_CONFIDENCE: round(event.confidence, 4),
            KEY_STATUS: event.status,
        },
    }


class AttendanceDeduplicator:
    """Cổng giới hạn tần suất lưu điểm danh theo cửa sổ trượt cho từng (room_id, student_name)."""

    def __init__(
        self,
        cooldown_sec: float = float(DEFAULT_COOLDOWN_SEC),
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> None:
        if cooldown_sec < 0:
            raise ValueError("cooldown_sec không được là số âm.")
        if int(max_attempts) <= 0:
            raise ValueError("max_attempts phải là số nguyên dương.")
        self._window_ms = int(cooldown_sec * 1000)
        self._max_attempts = int(max_attempts)
        self._history: dict[tuple[str, str], list[int]] = {}

    def should_store(self, room_id: str, student_name: str | None, ts_ms: int) -> bool:
        """Cho phép lưu tối đa max_attempts lần trong cửa sổ cooldown_sec cho mỗi người."""
        key = (room_id.strip(), normalize_student_name(student_name))
        if self._window_ms == 0:
            self._history[key] = [ts_ms]
            return True
        recent = [
            prev_ts
            for prev_ts in self._history.get(key, ())
            if (ts_ms - prev_ts) < self._window_ms
        ]
        if len(recent) >= self._max_attempts:
            self._history[key] = recent
            return False
        recent.append(ts_ms)
        self._history[key] = recent
        return True
