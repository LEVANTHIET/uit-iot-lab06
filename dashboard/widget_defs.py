"""Các hàm tạo định nghĩa Widget chuẩn cấu trúc JSON ThingsBoard 3.8.1 cho UIT Lab 06."""

from collections.abc import Sequence
from typing import Any

from common.constants import (
    KEY_CONFIDENCE,
    KEY_ROOM_ID,
    KEY_STATUS,
    KEY_STUDENT_NAME,
    KEY_TIMESTAMP,
    TELEMETRY_KEYS,
)

TELEMETRY_KEY_LABELS: dict[str, str] = {
    KEY_TIMESTAMP: "Thời gian (h:m:s d/m/y)",
    KEY_ROOM_ID: "Mã phòng (Room ID)",
    KEY_STUDENT_NAME: "Sinh viên (Student Name)",
    KEY_CONFIDENCE: "Độ tin cậy (%)",
    KEY_STATUS: "Trạng thái",
}


def make_data_key(
    name: str,
    label: str,
    key_type: str = "timeseries",
    units: str = "",
    color: str = "#2563eb",
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Tạo đối tượng dataKey cho datasource của widget ThingsBoard."""
    return {
        "name": name,
        "type": key_type,
        "label": label,
        "color": color,
        "units": units,
        "decimals": 2,
        "settings": settings or {},
    }


def make_rooms_overview_widget(widget_id: str, alias_id: str, fqn: str) -> dict[str, Any]:
    """Tạo widget bảng tổng quan trạng thái các Phòng học Điểm danh IoT."""
    return {
        "id": widget_id,
        "typeFullFqn": fqn,
        "type": "latest",
        "sizeX": 24,
        "sizeY": 5,
        "row": 0,
        "col": 0,
        "config": {
            "title": "Tổng Quan Phòng Học Điểm Danh IoT",
            "showTitle": True,
            "useDashboardTimewindow": False,
            "datasources": [
                {
                    "type": "entity",
                    "entityAliasId": alias_id,
                    "dataKeys": [
                        make_data_key("name", "Mã phòng", key_type="entityField"),
                        make_data_key("label", "Tên phòng học", key_type="entityField"),
                        make_data_key("building", "Tòa nhà", key_type="attribute"),
                        make_data_key(KEY_STUDENT_NAME, "Sinh viên vừa điểm danh", key_type="timeseries"),
                        make_data_key(KEY_TIMESTAMP, "Thời điểm ghi nhận", key_type="timeseries"),
                        make_data_key(KEY_STATUS, "Trạng thái", key_type="timeseries"),
                    ],
                }
            ],
            "settings": {
                "entitiesTitle": "Tổng Quan Phòng Học Điểm Danh IoT",
                "displayEntityName": False,
                "displayEntityType": False,
                "enableSearch": True,
                "displayPagination": False,
                "enableStickyHeader": True,
            },
        },
    }


def make_attendance_storage_widget(
    widget_id: str,
    alias_ids: str | Sequence[str],
    fqn: str,
) -> dict[str, Any]:
    """Tạo Custom Widget bảng lưu trữ, lọc và xuất báo cáo điểm danh đa phòng."""
    data_keys = [
        make_data_key(key, TELEMETRY_KEY_LABELS.get(key, key), key_type="timeseries")
        for key in TELEMETRY_KEYS
    ]
    resolved_aliases = (alias_ids,) if isinstance(alias_ids, str) else tuple(alias_ids)
    datasources = [
        {
            "type": "entity",
            "entityAliasId": alias_id,
            "dataKeys": [dict(dk) for dk in data_keys],
        }
        for alias_id in resolved_aliases
    ]
    return {
        "id": widget_id,
        "typeFullFqn": fqn,
        "type": "timeseries",
        "sizeX": 24,
        "sizeY": 11,
        "row": 5,
        "col": 0,
        "config": {
            "title": "Kho Lưu Trữ & Quản Lý Điểm Danh IoT",
            "showTitle": False,
            "useDashboardTimewindow": True,
            "datasources": datasources,
            "settings": {},
        },
    }
