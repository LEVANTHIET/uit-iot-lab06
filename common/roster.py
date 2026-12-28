"""Bộ nạp và kiểm tra hợp lệ cấu hình danh sách Phòng học & Sinh viên động."""

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from common.constants import (
    DEFAULT_COOLDOWN_SEC,
    DEFAULT_MAX_ATTEMPTS,
    DEFAULT_UNASSIGNED_TOKEN,
    DEVICE_TYPE_ATTENDANCE_GATE,
    DEVICE_TYPE_ATTENDANCE_ROOM,
    RoomSpec,
    UNASSIGNED_DEVICE_NAME,
    UNASSIGNED_ROOM_ID,
    UNKNOWN_STUDENT,
)

DEFAULT_ROSTER_PATH = Path(__file__).resolve().parents[1] / "config" / "roster.json"
DEFAULT_UNASSIGNED_GATE = RoomSpec(
    room_id=UNASSIGNED_DEVICE_NAME,
    label="Cổng Kiosk Chưa Phân Phòng",
    building="Kiosk Trung tâm",
    capacity=1,
    access_token=DEFAULT_UNASSIGNED_TOKEN,
)


@dataclass(frozen=True)
class RosterConfig:
    """Cấu hình danh sách Phòng học, Cổng cảnh báo và Sinh viên đã qua kiểm tra."""

    device_type: str
    default_cooldown_sec: int
    rooms: tuple[RoomSpec, ...]
    students: tuple[str, ...]
    label_map: tuple[tuple[str, str], ...] = ()
    student_rooms: tuple[tuple[str, str], ...] = ()
    gate_device_type: str = DEVICE_TYPE_ATTENDANCE_GATE
    unassigned_gate: RoomSpec = DEFAULT_UNASSIGNED_GATE
    max_attempts_per_window: int = DEFAULT_MAX_ATTEMPTS

    def label_map_dict(self) -> dict[str, str]:
        """Trả về ánh xạ nhãn mô hình sang tên sinh viên chuẩn dưới dạng dict."""
        return dict(self.label_map)

    def student_rooms_dict(self) -> dict[str, str]:
        """Trả về ánh xạ tên sinh viên sang room_id mặc định dưới dạng dict."""
        return dict(self.student_rooms)

    def all_storage_devices(self) -> tuple[RoomSpec, ...]:
        """Trả về toàn bộ thiết bị lưu trữ gồm các phòng học và cổng cảnh báo."""
        return (*self.rooms, self.unassigned_gate)

    def resolve_student_label(self, raw_label: str | None) -> str:
        """Ánh xạ nhãn thô không phân biệt hoa thường sang tên hiển thị có dấu."""
        if raw_label is None:
            return ""
        cleaned = str(raw_label).strip()
        if not cleaned:
            return ""
        return self.label_map_dict().get(cleaned.lower(), cleaned)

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

    def resolve_student_room_id(self, student_name: str | None) -> str:
        """Suy ra room_id từ tên sinh viên; trả về 'NULL' nếu rỗng hoặc Unknown."""
        resolved_name = self.resolve_student_label(student_name)
        if not resolved_name or resolved_name.lower() == UNKNOWN_STUDENT.lower():
            return UNASSIGNED_ROOM_ID
        lower_target = resolved_name.lower()
        for mapped_name, mapped_room in self.student_rooms:
            if mapped_name.lower() == lower_target:
                return mapped_room
        return self.rooms[0].room_id

    def resolve_attendance_target(
        self,
        student_name: str | None,
        explicit_room_id: str | None = None,
    ) -> tuple[RoomSpec, str]:
        """Xác định Device đích và room_id lưu trữ theo sinh viên hoặc header ghi đè."""
        resolved_name = self.resolve_student_label(student_name)
        if not resolved_name or resolved_name.lower() == UNKNOWN_STUDENT.lower():
            return self.unassigned_gate, UNASSIGNED_ROOM_ID
        if explicit_room_id:
            explicit = self.get_room(explicit_room_id)
            if explicit is not None:
                return explicit, explicit.room_id
        mapped_id = self.resolve_student_room_id(resolved_name)
        matched = self.get_room(mapped_id) or self.rooms[0]
        return matched, matched.room_id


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


def _validate_unassigned_gate(gate: RoomSpec, rooms: list[RoomSpec]) -> None:
    """Đảm bảo cổng Unassigned-Gate không trùng room_id hoặc access_token với phòng học."""
    for room in rooms:
        if gate.room_id == room.room_id:
            raise ValueError(f"unassigned_gate trùng room_id với phòng '{room.room_id}'.")
        if gate.access_token == room.access_token:
            raise ValueError(f"unassigned_gate trùng access_token với phòng '{room.room_id}'.")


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


def _parse_label_map(raw_map: Any) -> tuple[tuple[str, str], ...]:
    """Chuẩn hóa bảng ánh xạ nhãn mô hình sang tên hiển thị có dấu."""
    if raw_map is None:
        return ()
    if not isinstance(raw_map, dict):
        raise ValueError("Trường 'label_map' trong roster.json phải là đối tượng JSON.")
    pairs: list[tuple[str, str]] = []
    for raw_key, raw_val in raw_map.items():
        key = str(raw_key).strip().lower()
        val = str(raw_val).strip()
        if key and val:
            pairs.append((key, val))
    return tuple(pairs)


def _parse_student_rooms(
    raw_map: Any,
    label_map: dict[str, str],
    valid_room_ids: set[str],
) -> tuple[tuple[str, str], ...]:
    """Đọc và kiểm tra ánh xạ student_rooms đảm bảo mọi phòng đích đều hợp lệ."""
    if raw_map is None:
        return ()
    if not isinstance(raw_map, dict):
        raise ValueError("Trường 'student_rooms' trong roster.json phải là đối tượng JSON.")
    pairs: list[tuple[str, str]] = []
    for raw_name, raw_room in raw_map.items():
        key = str(raw_name).strip()
        room_id = str(raw_room).strip()
        if not key or not room_id:
            continue
        if room_id not in valid_room_ids:
            raise ValueError(f"student_rooms trỏ tới phòng không tồn tại: '{room_id}'.")
        canonical = label_map.get(key.lower(), key)
        pairs.append((canonical, room_id))
    return tuple(pairs)


def _parse_unassigned_gate(raw_gate: Any) -> RoomSpec:
    """Đọc cấu hình cổng cảnh báo chưa phân phòng hoặc dùng giá trị mặc định."""
    if raw_gate is None:
        return DEFAULT_UNASSIGNED_GATE
    if not isinstance(raw_gate, dict):
        raise ValueError("Trường 'unassigned_gate' trong roster.json phải là đối tượng JSON.")
    return _parse_room_item(raw_gate)


def load_roster(path: Path | None = None) -> RosterConfig:
    """Đọc và kiểm tra tệp cấu hình JSON chứa danh sách Phòng học và Sinh viên."""
    target = path or DEFAULT_ROSTER_PATH
    data = json.loads(target.read_text(encoding="utf-8"))
    device_type = str(data.get("device_type", DEVICE_TYPE_ATTENDANCE_ROOM)).strip()
    gate_type = str(data.get("gate_device_type", DEVICE_TYPE_ATTENDANCE_GATE)).strip()
    cooldown_sec = int(data.get("default_cooldown_sec", DEFAULT_COOLDOWN_SEC))
    if cooldown_sec <= 0:
        raise ValueError("Giá trị default_cooldown_sec phải là số nguyên dương.")
    max_attempts = int(data.get("max_attempts_per_window", DEFAULT_MAX_ATTEMPTS))
    if max_attempts <= 0:
        raise ValueError("Giá trị max_attempts_per_window phải là số nguyên dương.")
    raw_rooms = data.get("rooms", [])
    if not isinstance(raw_rooms, list):
        raise ValueError("Trường 'rooms' trong roster.json phải là một mảng.")
    rooms = [_parse_room_item(item) for item in raw_rooms]
    _validate_unique_rooms(rooms)
    unassigned_gate = _parse_unassigned_gate(data.get("unassigned_gate"))
    _validate_unassigned_gate(unassigned_gate, rooms)
    students = _parse_students(data.get("students", []))
    label_map = _parse_label_map(data.get("label_map"))
    student_rooms = _parse_student_rooms(
        data.get("student_rooms"),
        dict(label_map),
        {room.room_id for room in rooms},
    )
    return RosterConfig(
        device_type=device_type or DEVICE_TYPE_ATTENDANCE_ROOM,
        default_cooldown_sec=cooldown_sec,
        rooms=tuple(rooms),
        students=students,
        label_map=label_map,
        student_rooms=student_rooms,
        gate_device_type=gate_type or DEVICE_TYPE_ATTENDANCE_GATE,
        unassigned_gate=unassigned_gate,
        max_attempts_per_window=max_attempts,
    )