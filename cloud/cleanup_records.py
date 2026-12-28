"""Công cụ dọn dẹp các bản ghi điểm danh trên ThingsBoard không thuộc danh sách Lab 05."""

import argparse
from pathlib import Path
import time

from cloud.tb_client import ThingsBoardClient
from common.constants import DEFAULT_TB_URL, RoomSpec, TELEMETRY_KEYS, UNKNOWN_STUDENT
from common.roster import RosterConfig, load_roster
from core.storage_records import assemble_storage_rows


def _prune_room_records(
    client: ThingsBoardClient,
    room: RoomSpec,
    allowed: set[str],
    start_ts: int,
    end_ts: int,
) -> tuple[int, int, int]:
    """Dọn bản ghi ngoài danh sách cho một phòng học và đồng bộ thuộc tính gần nhất."""
    device = client.get_device_by_name(room.room_id)
    if device is None:
        return 0, 0, 0
    device_id = str(device["id"]["id"])
    timeseries = client.fetch_device_timeseries(
        device_id=device_id,
        keys=TELEMETRY_KEYS,
        start_ts=start_ts,
        end_ts=end_ts,
        limit=1000,
    )
    rows = assemble_storage_rows(device_id, room.room_id, timeseries)
    to_delete = [row for row in rows if row.student_name not in allowed]
    kept = [row for row in rows if row.student_name in allowed]
    for row in to_delete:
        client.delete_device_timeseries_range(
            device_id=device_id,
            keys=TELEMETRY_KEYS,
            start_ts=row.ts_ms,
            end_ts=row.ts_ms + 1,
            rewrite_latest=True,
        )
    if kept:
        client.send_client_attributes(
            room.access_token,
            {
                "building": room.building,
                "last_student": kept[0].student_name,
                "last_timestamp": kept[0].timestamp,
            },
        )
    return len(rows), len(to_delete), len(kept)


def prune_non_roster_records(
    client: ThingsBoardClient,
    roster: RosterConfig,
    hours: int = 720,
    keep_unknown: bool = False,
) -> dict[str, int]:
    """Xóa bản ghi ngoài danh sách; trên Unassigned-Gate chỉ giữ Unknown khi keep_unknown=True."""
    room_allowed = set(roster.students)
    gate_allowed = {UNKNOWN_STUDENT} if keep_unknown else set()
    end_ts = int(time.time() * 1000)
    start_ts = end_ts - max(1, int(hours)) * 3600 * 1000
    checked, deleted, remaining = 0, 0, 0
    for room in roster.rooms:
        c_cnt, d_cnt, k_cnt = _prune_room_records(client, room, room_allowed, start_ts, end_ts)
        checked += c_cnt
        deleted += d_cnt
        remaining += k_cnt
    g_cnt, gd_cnt, gk_cnt = _prune_room_records(
        client, roster.unassigned_gate, gate_allowed, start_ts, end_ts
    )
    return {
        "checked": checked + g_cnt,
        "deleted": deleted + gd_cnt,
        "remaining": remaining + gk_cnt,
    }


def _build_parser() -> argparse.ArgumentParser:
    """Tạo bộ phân tích tham số dòng lệnh cho cleanup_records."""
    parser = argparse.ArgumentParser(description="Dọn bản ghi điểm danh ngoài danh sách Lab 05")
    parser.add_argument("--url", default=DEFAULT_TB_URL, help="Địa chỉ ThingsBoard CE")
    parser.add_argument("--user", default="tenant@thingsboard.org", help="Tài khoản Tenant Admin")
    parser.add_argument("--password", default="tenant", help="Mật khẩu Tenant Admin")
    parser.add_argument("--roster", default=None, help="Đường dẫn tệp roster.json")
    parser.add_argument("--hours", type=int, default=720, help="Khoảng thời gian rà soát ngược (giờ)")
    parser.add_argument("--keep-unknown", action="store_true", help="Giữ lại bản ghi Unknown")
    return parser


def main() -> None:
    """Điểm vào CLI dọn dữ liệu điểm danh ngoài roster trên ThingsBoard."""
    args = _build_parser().parse_args()
    roster = load_roster(Path(args.roster)) if args.roster else load_roster()
    client = ThingsBoardClient(base_url=args.url)
    client.login(args.user, args.password)
    summary = prune_non_roster_records(
        client=client,
        roster=roster,
        hours=args.hours,
        keep_unknown=args.keep_unknown,
    )
    print(f"[CLEANUP] Kết quả dọn bản ghi ThingsBoard: {summary}")


if __name__ == "__main__":
    main()
