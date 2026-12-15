"""Gom bản ghi điểm danh từ ThingsBoard timeseries, lọc đa điều kiện và xuất báo cáo."""

from collections.abc import Sequence
import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import Workbook

from common.constants import (
    KEY_CONFIDENCE,
    KEY_ROOM_ID,
    KEY_STATUS,
    KEY_STUDENT_NAME,
    KEY_TIMESTAMP,
    STATUS_UNKNOWN,
    STATUS_VERIFIED,
    UNKNOWN_STUDENT,
)
from core.attendance import format_attendance_timestamp, normalize_student_name

CSV_HEADERS: tuple[str, ...] = (
    "Thời gian (h:m:s d/m/y)",
    "Mã phòng (Room ID)",
    "Sinh viên (Student Name)",
    "Độ tin cậy (%)",
    "Trạng thái",
    "Thiết bị ThingsBoard",
)


@dataclass(frozen=True)
class StorageRow:
    """Một dòng bản ghi điểm danh đã gom đầy đủ các trường theo mốc ts."""

    device_id: str
    device_name: str
    ts_ms: int
    timestamp: str
    room_id: str
    student_name: str
    confidence: float
    status: str


def _parse_confidence(raw_value: Any) -> float:
    """Chuyển đổi độ tin cậy sang float trong khoảng [0.0, 1.0]."""
    if raw_value is None:
        return 0.0
    try:
        parsed = float(raw_value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, parsed))


def _group_points_by_ts(
    timeseries_payload: dict[str, list[dict[str, Any]]],
) -> dict[int, dict[str, Any]]:
    """Gom các điểm dữ liệu timeseries theo khóa mốc thời gian int(ts)."""
    grouped: dict[int, dict[str, Any]] = {}
    for key, points in timeseries_payload.items():
        if not isinstance(points, list):
            continue
        for point in points:
            if "ts" not in point:
                continue
            ts_ms = int(point["ts"])
            bucket = grouped.setdefault(ts_ms, {})
            bucket[key] = point.get("value")
    return grouped


def _build_storage_row(
    device_id: str,
    device_name: str,
    ts_ms: int,
    values: dict[str, Any],
) -> StorageRow:
    """Tạo một StorageRow từ tập giá trị đã gom cho một mốc ts."""
    raw_room = str(values.get(KEY_ROOM_ID) or "").strip()
    room_id = raw_room or device_name
    raw_ts = str(values.get(KEY_TIMESTAMP) or "").strip()
    timestamp = raw_ts or format_attendance_timestamp(ts_ms)
    student_name = normalize_student_name(values.get(KEY_STUDENT_NAME))
    confidence = _parse_confidence(values.get(KEY_CONFIDENCE))
    raw_status = str(values.get(KEY_STATUS) or "").strip()
    default_status = STATUS_UNKNOWN if student_name == UNKNOWN_STUDENT else STATUS_VERIFIED
    return StorageRow(
        device_id=device_id,
        device_name=device_name,
        ts_ms=ts_ms,
        timestamp=timestamp,
        room_id=room_id,
        student_name=student_name,
        confidence=confidence,
        status=raw_status or default_status,
    )


def assemble_storage_rows(
    device_id: str,
    device_name: str,
    timeseries_payload: dict[str, list[dict[str, Any]]],
) -> list[StorageRow]:
    """Gom dữ liệu /values/timeseries thành danh sách StorageRow sắp xếp ts_ms giảm dần."""
    grouped = _group_points_by_ts(timeseries_payload)
    rows = [
        _build_storage_row(device_id, device_name, ts_ms, values)
        for ts_ms, values in grouped.items()
    ]
    rows.sort(key=lambda item: item.ts_ms, reverse=True)
    return rows


def _matches_filters(
    row: StorageRow,
    room_filter: str,
    student_filter: str,
    status_filter: str,
    query_filter: str,
) -> bool:
    """Kiểm tra một StorageRow có thỏa mãn toàn bộ điều kiện lọc hay không."""
    if room_filter and row.room_id != room_filter:
        return False
    if student_filter and row.student_name != student_filter:
        return False
    if status_filter and row.status != status_filter:
        return False
    if query_filter:
        searchable = " ".join(
            (row.timestamp, row.room_id, row.student_name, row.status, row.device_name)
        ).lower()
        return query_filter in searchable
    return True


def filter_storage_rows(
    rows: Sequence[StorageRow],
    room_id: str = "",
    student_name: str = "",
    status: str = "",
    query: str = "",
) -> list[StorageRow]:
    """Lọc danh sách bản ghi theo phòng, sinh viên, trạng thái và chuỗi tìm kiếm."""
    room_filter = room_id.strip()
    student_filter = student_name.strip()
    status_filter = status.strip()
    query_filter = query.strip().lower()
    return [
        row
        for row in rows
        if _matches_filters(row, room_filter, student_filter, status_filter, query_filter)
    ]


def _format_export_row(row: StorageRow) -> list[str]:
    """Chuyển một StorageRow thành danh sách cột văn bản để xuất tệp."""
    return [
        row.timestamp,
        row.room_id,
        row.student_name,
        f"{row.confidence * 100:.1f}",
        row.status,
        row.device_name,
    ]


def export_rows_to_csv(rows: Sequence[StorageRow], output_path: Path) -> Path:
    """Xuất danh sách StorageRow ra tệp CSV chuẩn UTF-8 có BOM."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CSV_HEADERS)
        for row in rows:
            writer.writerow(_format_export_row(row))
    return target


def export_rows_to_xlsx(rows: Sequence[StorageRow], output_path: Path) -> Path:
    """Xuất danh sách StorageRow ra tệp Excel (.xlsx) bằng openpyxl."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "AttendanceStorage"
    sheet.append(list(CSV_HEADERS))
    for row in rows:
        sheet.append(_format_export_row(row))
    workbook.save(target)
    return target
