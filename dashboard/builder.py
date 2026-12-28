"""Đóng gói Custom Widget Bundle và cấu hình Dashboard chuẩn ThingsBoard CE 3.8.1."""

import json
from pathlib import Path
from typing import Any

from common.constants import DEVICE_TYPE_ATTENDANCE_GATE, DEVICE_TYPE_ATTENDANCE_ROOM
from dashboard.widget_defs import (
    make_attendance_storage_widget,
    make_rooms_overview_widget,
)


WIDGETS_DIR = Path(__file__).resolve().parent / "widgets"
ALIAS_ATTENDANCE_ROOMS = "alias_attendance_rooms"
ALIAS_UNASSIGNED_GATE = "alias_unassigned_gate"
BUNDLE_ALIAS = "uit_lab06"
CUSTOM_WIDGET_ALIAS = "uit_lab06_attendance_storage"
DASHBOARD_TITLE = "UIT Lab 06 - Nền Tảng Lưu Trữ & Quản Lý Điểm Danh IoT"

DEFAULT_WIDGET_FQNS: dict[str, str] = {
    "entities_table": "system.cards.entities_table",
    "attendance_storage": f"tenant.{CUSTOM_WIDGET_ALIAS}",
}


def _read_widget_asset(filename: str) -> str:
    """Đọc tệp HTML/CSS/JS của Custom Widget từ thư mục widgets."""
    return (WIDGETS_DIR / filename).read_text(encoding="utf-8")


def build_widget_bundle_payload(bundle_alias: str = BUNDLE_ALIAS) -> dict[str, Any]:
    """Tạo cấu hình Widgets Bundle chứa Custom Widget của Lab 06."""
    return {
        "alias": bundle_alias,
        "title": "UIT Lab 06 Attendance Storage Widgets",
        "description": "Bộ widget quản lý lưu trữ, lọc đa điều kiện và xuất báo cáo điểm danh IoT.",
    }


def build_custom_widget_payload(bundle_alias: str = BUNDLE_ALIAS) -> dict[str, Any]:
    """Tạo payload đăng ký Custom Widget Type lên API /api/widgetType của ThingsBoard."""
    default_config = {
        "datasources": [],
        "timewindow": {
            "realtime": {
                "realtimeType": 1,
                "interval": 1000,
                "timewindowMs": 86400000,
                "quickInterval": "CURRENT_DAY",
            },
            "aggregation": {"type": "NONE", "limit": 1000},
        },
        "showTitle": False,
        "title": "Kho Lưu Trữ Điểm Danh IoT",
    }
    descriptor = {
        "type": "timeseries",
        "sizeX": 24,
        "sizeY": 11,
        "resources": [],
        "templateHtml": _read_widget_asset("attendance_storage_widget.html"),
        "templateCss": _read_widget_asset("attendance_storage_widget.css"),
        "controllerScript": _read_widget_asset("attendance_storage_widget.js"),
        "settingsSchema": "{}",
        "dataKeySettingsSchema": "{}",
        "defaultConfig": json.dumps(default_config, ensure_ascii=False),
    }
    return {
        "fqn": CUSTOM_WIDGET_ALIAS,
        "bundleAlias": bundle_alias,
        "name": "UIT Lab 06 Attendance Storage & Export Table",
        "deprecated": False,
        "descriptor": descriptor,
    }


def _normalize_system_fqn(item: dict[str, Any]) -> str:
    """Chuẩn hóa FQN hệ thống với tiền tố system. theo chuẩn Dashboard TB 3.8."""
    fqn = str(item.get("fqn", ""))
    tenant_id = str((item.get("tenantId") or {}).get("id", ""))
    if tenant_id == "13814000-1dd2-11b2-8080-808080808080" and not fqn.startswith("system."):
        return f"system.{fqn}"
    return fqn


def _find_matching_fqn(infos: list[dict[str, Any]], candidates: tuple[str, ...]) -> str | None:
    """Tìm FQN widget khớp nhất từ danh sách widgetTypes của ThingsBoard."""
    fqns = [_normalize_system_fqn(item) for item in infos if item.get("fqn")]
    for candidate in candidates:
        for fqn in fqns:
            if fqn == candidate or fqn.endswith(f".{candidate}"):
                return fqn
    return None


def resolve_widget_fqns(widget_infos: list[dict[str, Any]]) -> dict[str, str]:
    """Ánh xạ các widget gốc đang có sẵn trên phiên bản ThingsBoard thực tế."""
    resolved = dict(DEFAULT_WIDGET_FQNS)
    candidates_map: dict[str, tuple[str, ...]] = {
        "entities_table": ("system.cards.entities_table", "cards.entities_table", "entities_table"),
    }
    for key, candidates in candidates_map.items():
        match = _find_matching_fqn(widget_infos, candidates)
        if match:
            resolved[key] = match
    return resolved


def _build_entity_aliases(
    device_type: str,
    gate_device_type: str = DEVICE_TYPE_ATTENDANCE_GATE,
) -> dict[str, Any]:
    """Tạo 2 Entity Alias động cho Phòng học thực và Cổng cảnh báo chưa phân phòng."""
    return {
        ALIAS_ATTENDANCE_ROOMS: {
            "id": ALIAS_ATTENDANCE_ROOMS,
            "alias": "Danh sách Phòng học Điểm danh IoT",
            "filter": {
                "type": "deviceType",
                "resolveMultiple": True,
                "deviceType": device_type,
                "deviceNameFilter": "",
            },
        },
        ALIAS_UNASSIGNED_GATE: {
            "id": ALIAS_UNASSIGNED_GATE,
            "alias": "Cổng Cảnh Báo Chưa Phân Phòng (NULL)",
            "filter": {
                "type": "deviceType",
                "resolveMultiple": True,
                "deviceType": gate_device_type,
                "deviceNameFilter": "",
            },
        },
    }


def _build_layout_positions() -> dict[str, dict[str, int]]:
    """Định vị lưới 24 cột cho các widget trên Dashboard điểm danh."""
    return {
        "w_rooms_overview": {"col": 0, "row": 0, "sizeX": 24, "sizeY": 5},
        "w_attendance_storage": {"col": 0, "row": 5, "sizeX": 24, "sizeY": 11},
    }


def _build_timewindow() -> dict[str, Any]:
    """Cấu hình khung thời gian Realtime trong ngày (CURRENT_DAY) cho Dashboard."""
    return {
        "displayValue": "",
        "hideInterval": False,
        "hideAggregation": False,
        "hideAggInterval": False,
        "hideTimezone": False,
        "selectedTab": 0,
        "realtime": {
            "realtimeType": 1,
            "interval": 1000,
            "timewindowMs": 86400000,
            "quickInterval": "CURRENT_DAY",
        },
        "history": {
            "historyType": 0,
            "interval": 1000,
            "timewindowMs": 86400000,
            "fixedTimewindow": {"startTimeMs": 1700000000000, "endTimeMs": 1700086400000},
        },
        "aggregation": {"type": "NONE", "limit": 1000},
    }


def build_dashboard_payload(
    room_device_ids: dict[str, str] | None = None,
    device_type: str = DEVICE_TYPE_ATTENDANCE_ROOM,
    widget_fqns: dict[str, str] | None = None,
    gate_device_type: str = DEVICE_TYPE_ATTENDANCE_GATE,
) -> dict[str, Any]:
    """Tạo JSON Dashboard hoàn chỉnh quản lý lưu trữ điểm danh đa phòng trên ThingsBoard."""
    _ = room_device_ids
    fqns = widget_fqns or DEFAULT_WIDGET_FQNS
    widgets = {
        "w_rooms_overview": make_rooms_overview_widget(
            "w_rooms_overview",
            ALIAS_ATTENDANCE_ROOMS,
            fqns["entities_table"],
        ),
        "w_attendance_storage": make_attendance_storage_widget(
            "w_attendance_storage",
            (ALIAS_ATTENDANCE_ROOMS, ALIAS_UNASSIGNED_GATE),
            fqns["attendance_storage"],
        ),
    }
    return {
        "title": DASHBOARD_TITLE,
        "configuration": {
            "description": "Dashboard ThingsBoard CE nền tảng lưu trữ và quản lý điểm danh IoT UIT Lab 06.",
            "widgets": widgets,
            "entityAliases": _build_entity_aliases(device_type, gate_device_type),
            "timewindow": _build_timewindow(),
            "states": {
                "default": {
                    "name": "Màn hình chính",
                    "root": True,
                    "layouts": {
                        "main": {
                            "widgets": _build_layout_positions(),
                            "gridSettings": {"columns": 24, "margin": 10},
                        }
                    },
                }
            },
        },
    }


def export_static_artifacts(output_dir: Path | None = None) -> tuple[Path, Path]:
    """Xuất tệp JSON tĩnh cho Widget Bundle và Dashboard phục vụ lưu trữ và import."""
    target_dir = output_dir or Path(__file__).resolve().parent
    bundle_data = {
        "widgetsBundle": build_widget_bundle_payload(),
        "widgetTypes": [build_custom_widget_payload()],
    }
    dash_data = build_dashboard_payload()
    bundle_path = target_dir / "thingsboard_widget_bundle.json"
    dash_path = target_dir / "thingsboard_dashboard.json"
    bundle_path.write_text(json.dumps(bundle_data, indent=2, ensure_ascii=False), encoding="utf-8")
    dash_path.write_text(json.dumps(dash_data, indent=2, ensure_ascii=False), encoding="utf-8")
    return bundle_path, dash_path


if __name__ == "__main__":
    export_static_artifacts()
