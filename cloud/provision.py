"""Script khởi tạo đồng bộ thiết bị phòng học, Custom Widget và Dashboard trên ThingsBoard."""

import argparse
import json
from pathlib import Path
import time
from typing import Any

import requests

from cloud.tb_client import ThingsBoardClient
from common.constants import DEFAULT_TB_URL
from common.roster import RosterConfig, load_roster
from dashboard.builder import (
    build_custom_widget_payload,
    build_dashboard_payload,
    build_widget_bundle_payload,
    resolve_widget_fqns,
)

DEFAULT_DASHBOARD_DIR = Path(__file__).resolve().parents[1] / "dashboard"


def wait_for_thingsboard(base_url: str, timeout_sec: int = 300) -> None:
    """Chờ dịch vụ ThingsBoard CE sẵn sàng trả về JSON 200 tại endpoint chính sách mật khẩu."""
    url = f"{base_url.rstrip('/')}/api/noauth/userPasswordPolicy"
    deadline = time.monotonic() + max(1, int(timeout_sec))
    while time.monotonic() < deadline:
        try:
            response = requests.get(url, timeout=5)
            if response.status_code == 200 and isinstance(response.json(), dict):
                return
        except (requests.RequestException, ValueError):
            pass
        time.sleep(2)
    raise TimeoutError(f"ThingsBoard tại {base_url} không phản hồi sau {timeout_sec} giây.")


def _provision_single_device(
    client: ThingsBoardClient,
    spec: Any,
    device_type: str,
) -> str:
    """Khởi tạo một thiết bị ThingsBoard và lưu thuộc tính SERVER_SCOPE, CLIENT_SCOPE."""
    device = client.ensure_device(
        name=spec.room_id,
        label=spec.label,
        access_token=spec.access_token,
        device_type=device_type,
    )
    device_id = str(device["id"]["id"])
    client.save_device_attributes(
        device_id,
        {"room_id": spec.room_id, "building": spec.building, "capacity": spec.capacity},
        scope="SERVER_SCOPE",
    )
    client.send_client_attributes(
        spec.access_token,
        {"building": spec.building, "room_label": spec.label},
    )
    return device_id


def _provision_rooms(client: ThingsBoardClient, roster: RosterConfig) -> dict[str, str]:
    """Khởi tạo thiết bị phòng học theo danh sách roster.rooms."""
    return {
        room.room_id: _provision_single_device(client, room, roster.device_type)
        for room in roster.rooms
    }


def _resolve_custom_fqn(widget: dict[str, Any], fqns: dict[str, str]) -> str:
    """Chuẩn hóa FQN của custom widget đảm bảo có tiền tố tenant."""
    raw_fqn = str(widget.get("fqn") or fqns.get("attendance_storage") or "attendance_storage")
    if "." in raw_fqn:
        return raw_fqn
    return f"tenant.{raw_fqn}"


def provision_all(
    client: ThingsBoardClient,
    username: str,
    password: str,
    roster: RosterConfig | None = None,
    save_dir: Path | None = None,
) -> dict[str, Any]:
    """Đăng nhập và đồng bộ toàn bộ phòng học, Custom Widget và Dashboard lên ThingsBoard."""
    active_roster = roster or load_roster()
    client.login(username, password)
    room_ids_map = _provision_rooms(client, active_roster)
    gate_device_id = _provision_single_device(
        client,
        active_roster.unassigned_gate,
        active_roster.gate_device_type,
    )

    bundle = client.ensure_widgets_bundle(build_widget_bundle_payload())
    widget = client.ensure_widget_type(build_custom_widget_payload())
    client.link_widget_types_to_bundle(str(bundle["id"]["id"]), [str(widget["id"]["id"])])

    fqns = resolve_widget_fqns(client.list_widget_types())
    fqns["attendance_storage"] = _resolve_custom_fqn(widget, fqns)

    dashboard_payload = build_dashboard_payload(
        room_device_ids=room_ids_map,
        device_type=active_roster.device_type,
        widget_fqns=fqns,
        gate_device_type=active_roster.gate_device_type,
    )
    dashboard = client.ensure_dashboard(dashboard_payload)
    dash_id = str(dashboard["id"]["id"])

    target_dir = Path(save_dir) if save_dir is not None else DEFAULT_DASHBOARD_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    output_file = target_dir / "thingsboard_dashboard.json"
    output_file.write_text(
        json.dumps(dashboard_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {
        "room_device_ids": room_ids_map,
        "unassigned_gate_id": gate_device_id,
        "dashboard_id": dash_id,
    }


def _build_parser() -> argparse.ArgumentParser:
    """Xây dựng bộ phân tích tham số dòng lệnh cho provision."""
    parser = argparse.ArgumentParser(description="Khởi tạo thiết bị & Dashboard ThingsBoard Lab 06")
    parser.add_argument("--url", default=DEFAULT_TB_URL, help="Địa chỉ ThingsBoard CE")
    parser.add_argument("--user", default="tenant@thingsboard.org", help="Tài khoản Tenant Admin")
    parser.add_argument("--password", default="tenant", help="Mật khẩu Tenant Admin")
    parser.add_argument("--roster", default=None, help="Đường dẫn tệp roster.json")
    parser.add_argument("--wait", action="store_true", help="Chờ ThingsBoard sẵn sàng trước khi nạp")
    parser.add_argument("--wait-timeout", type=int, default=300, help="Thời gian chờ tối đa (giây)")
    return parser


def main() -> None:
    """Điểm vào CLI cho script provisioning ThingsBoard."""
    args = _build_parser().parse_args()
    if args.wait:
        wait_for_thingsboard(args.url, timeout_sec=args.wait_timeout)
    roster = load_roster(Path(args.roster)) if args.roster else load_roster()
    client = ThingsBoardClient(base_url=args.url)
    summary = provision_all(client, args.user, args.password, roster=roster)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
