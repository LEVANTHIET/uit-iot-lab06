"""Công cụ dòng lệnh trích xuất lịch sử điểm danh đa phòng từ ThingsBoard ra CSV/Excel."""

import argparse
from pathlib import Path
import time

from cloud.tb_client import ThingsBoardClient
from common.constants import DEFAULT_TB_URL, TELEMETRY_KEYS
from common.roster import RosterConfig, load_roster
from core.storage_records import (
    StorageRow,
    assemble_storage_rows,
    export_rows_to_csv,
    export_rows_to_xlsx,
    filter_storage_rows,
)


def collect_and_export(
    client: ThingsBoardClient,
    roster: RosterConfig,
    hours: int = 24,
    room_id: str = "",
    student_name: str = "",
    status: str = "",
    query: str = "",
    csv_path: Path | None = None,
    xlsx_path: Path | None = None,
) -> list[StorageRow]:
    """Thu thập dữ liệu timeseries từ mọi phòng trong roster, lọc và xuất tệp báo cáo."""
    end_ts = int(time.time() * 1000)
    start_ts = end_ts - max(1, int(hours)) * 3600 * 1000
    all_rows: list[StorageRow] = []

    for room in roster.all_storage_devices():
        device = client.get_device_by_name(room.room_id)
        if device is None:
            continue
        device_id = str(device["id"]["id"])
        timeseries = client.fetch_device_timeseries(
            device_id=device_id,
            keys=TELEMETRY_KEYS,
            start_ts=start_ts,
            end_ts=end_ts,
        )
        all_rows.extend(assemble_storage_rows(device_id, room.room_id, timeseries))

    all_rows.sort(key=lambda item: item.ts_ms, reverse=True)
    filtered = filter_storage_rows(
        all_rows,
        room_id=room_id,
        student_name=student_name,
        status=status,
        query=query,
    )
    if csv_path is not None:
        export_rows_to_csv(filtered, Path(csv_path))
    if xlsx_path is not None:
        export_rows_to_xlsx(filtered, Path(xlsx_path))
    return filtered


def _build_parser() -> argparse.ArgumentParser:
    """Tạo bộ phân tích tham số dòng lệnh cho export_cli."""
    parser = argparse.ArgumentParser(description="Trích xuất báo cáo điểm danh từ ThingsBoard")
    parser.add_argument("--url", default=DEFAULT_TB_URL, help="Địa chỉ ThingsBoard CE")
    parser.add_argument("--user", default="tenant@thingsboard.org", help="Tài khoản Tenant Admin")
    parser.add_argument("--password", default="tenant", help="Mật khẩu Tenant Admin")
    parser.add_argument("--roster", default=None, help="Đường dẫn tệp roster.json")
    parser.add_argument("--hours", type=int, default=24, help="Số giờ truy vấn ngược")
    parser.add_argument("--room", default="", help="Lọc chính xác theo mã phòng")
    parser.add_argument("--student", default="", help="Lọc chính xác theo tên sinh viên")
    parser.add_argument("--status", default="", help="Lọc theo trạng thái VERIFIED/UNKNOWN")
    parser.add_argument("--query", default="", help="Từ khóa tìm kiếm tự do")
    parser.add_argument("--csv", default=None, help="Đường dẫn tệp CSV đầu ra")
    parser.add_argument("--xlsx", default=None, help="Đường dẫn tệp Excel (.xlsx) đầu ra")
    return parser


def main() -> None:
    """Điểm vào CLI trích xuất lịch sử điểm danh."""
    args = _build_parser().parse_args()
    roster = load_roster(Path(args.roster)) if args.roster else load_roster()
    client = ThingsBoardClient(base_url=args.url)
    client.login(args.user, args.password)
    rows = collect_and_export(
        client=client,
        roster=roster,
        hours=args.hours,
        room_id=args.room,
        student_name=args.student,
        status=args.status,
        query=args.query,
        csv_path=Path(args.csv) if args.csv else None,
        xlsx_path=Path(args.xlsx) if args.xlsx else None,
    )
    print(f"Đã thu thập và lọc {len(rows)} bản ghi điểm danh.")


if __name__ == "__main__":
    main()
