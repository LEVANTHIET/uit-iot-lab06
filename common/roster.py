"""Bộ nạp và kiểm tra hợp lệ cấu hình danh sách Phòng học & Sinh viên động."""

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from common.constants import (
    DEFAULT_COOLDOWN_SEC,
    DEVICE_TYPE_ATTENDANCE_ROOM,
    RoomSpec,
)

DEFAULT_ROSTER_PATH = Path(__file__).resolve().parents[1] / "config" / "roster.json"


@dataclass(frozen=True)
class RosterConfig:
    """Cấu hình danh sách Phòng học và Sinh viên đã qua kiểm tra hợp lệ."""

    device_type: str
    default_cooldown_sec: int
    rooms: tuple[RoomSpec, ...]
    students: tuple[str, ...]

    def room_ids(self) -> tuple[str, ...]:
        """Trả về danh sách mã phòng hiện có theo thứ tự cấu hình."""
        return tuple(room.room_id for room in self.rooms)

    def get_room(self, room_id: str) -> RoomSpec | None:
        """Tìm thông tin cấu hình phòng theo room_id chính xác."""
        target = room_id.strip()
        for room in self.rooms:
            if room.room_id == target:
                return room
        return None

    def resolve_room(self, room_id: str | None) -> RoomSpec:
        """Tìm phòng theo room_id hoặc trả về phòng mặc định đầu tiên nếu không khớp."""
        if room_id:
            matched = self.get_room(room_id)
            if matched is not None:
                return matched
        return self.rooms[0]


def _parse_room_item(raw: dict[str, Any]) -> RoomSpec:
    """Chuyển đổi và kiểm tra một mục cấu hình phòng học từ JSON."""
    room_id = str(raw.get("room_id", "")).strip()
    access_token = str(raw.get("access_token", "")).strip()
    if not room_id:
        raise ValueError("Mỗi phòng học trong roster.json bắt buộc có room_id không rỗng.")
    if not access_token:
        raise ValueError(f"Phòng '{room_id}' bắt buộc có access_token không rỗng.")
    label = str(raw.get("label", room_id)).strip() or room_id
    building = str(raw.get("building", "UIT")).strip() or "UIT"
    capacity = int(raw.get("capacity", 40))
    if capacity <= 0:
        raise ValueError(f"Sức chứa capacity của phòng '{room_id}' phải lớn hơn 0.")
    return RoomSpec(
        room_id=room_id,
        label=label,
        building=building,
        capacity=capacity,
        access_token=access_token,
    )


def _validate_unique_rooms(rooms: list[RoomSpec]) -> None:
    """Đảm bảo không có hai phòng trùng room_id hoặc trùng access_token."""
    if not rooms:
        raise ValueError("Danh sách rooms trong cấu hình không được để trống.")
    seen_ids: set[str] = set()
    seen_tokens: set[str] = set()
    for room in rooms:
        if room.room_id in seen_ids:
            raise ValueError(f"Phát hiện trùng lặp room_id: '{room.room_id}'.")
        if room.access_token in seen_tokens:
            raise ValueError(f"Phát hiện trùng lặp access_token tại phòng '{room.room_id}'.")
        seen_ids.add(room.room_id)
        seen_tokens.add(room.access_token)


def _parse_students(raw_students: Any) -> tuple[str, ...]:
    """Chuẩn hóa danh sách tên sinh viên không rỗng và không trùng lặp."""
    if not isinstance(raw_students, list):
        raise ValueError("Trường 'students' trong roster.json phải là danh sách chuỗi.")
    cleaned: list[str] = []
    for item in raw_students:
        name = str(item).strip()
        if name and name not in cleaned:
            cleaned.append(name)
    if not cleaned:
        raise ValueError("Danh sách sinh viên 'students' không được để trống.")
    return tuple(cleaned)


def load_roster(path: Path | None = None) -> RosterConfig:
    """Đọc và kiểm tra tệp cấu hình JSON chứa danh sách Phòng học và Sinh viên."""
    target = path or DEFAULT_ROSTER_PATH
    data = json.loads(target.read_text(encoding="utf-8"))
    device_type = str(data.get("device_type", DEVICE_TYPE_ATTENDANCE_ROOM)).strip()
    if not device_type:
        device_type = DEVICE_TYPE_ATTENDANCE_ROOM
    cooldown_sec = int(data.get("default_cooldown_sec", DEFAULT_COOLDOWN_SEC))
    if cooldown_sec <= 0:
        raise ValueError("Giá trị default_cooldown_sec phải là số nguyên dương.")
    raw_rooms = data.get("rooms", [])
    if not isinstance(raw_rooms, list):
        raise ValueError("Trường 'rooms' trong roster.json phải là một mảng.")
    rooms = [_parse_room_item(item) for item in raw_rooms]
    _validate_unique_rooms(rooms)
    students = _parse_students(data.get("students", []))
    return RosterConfig(
        device_type=device_type,
        default_cooldown_sec=cooldown_sec,
        rooms=tuple(rooms),
        students=students,
    )
