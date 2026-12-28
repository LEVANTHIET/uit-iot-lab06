"""Hằng số hệ thống, tên topic Kafka, khóa Telemetry và cấu trúc dữ liệu dùng chung."""

from dataclasses import dataclass

DEFAULT_KAFKA_BOOTSTRAP = "127.0.0.1:9092"
DEFAULT_TB_URL = "http://localhost:9090"

TOPIC_TEST = "TEST"
TOPIC_SEND_IMAGE = "send_image"
TOPIC_RECEIVE_RESULT = "receive_result"

DEVICE_TYPE_ATTENDANCE_ROOM = "attendance_room"
DEVICE_TYPE_ATTENDANCE_GATE = "attendance_gate"
UNASSIGNED_ROOM_ID = "NULL"
UNASSIGNED_DEVICE_NAME = "Unassigned-Gate"
DEFAULT_UNASSIGNED_TOKEN = "UIT_LAB06_UNASSIGNED_GATE_TOKEN"
DEFAULT_COOLDOWN_SEC = 60
DEFAULT_MAX_ATTEMPTS = 5

KEY_TIMESTAMP = "timestamp"
KEY_ROOM_ID = "room_id"
KEY_STUDENT_NAME = "student_name"
KEY_CONFIDENCE = "confidence"
KEY_STATUS = "status"

TELEMETRY_KEYS: tuple[str, ...] = (
    KEY_TIMESTAMP,
    KEY_ROOM_ID,
    KEY_STUDENT_NAME,
    KEY_CONFIDENCE,
    KEY_STATUS,
)

STATUS_VERIFIED = "VERIFIED"
STATUS_UNKNOWN = "UNKNOWN"
UNKNOWN_STUDENT = "Unknown"


@dataclass(frozen=True)
class RoomSpec:
    """Thông tin cấu hình một Phòng học tương ứng một Device trên ThingsBoard."""

    room_id: str
    label: str
    building: str
    capacity: int
    access_token: str


@dataclass(frozen=True)
class AttendanceEvent:
    """Sự kiện điểm danh chuẩn hóa trước khi đẩy lưu trữ lên ThingsBoard."""

    ts_ms: int
    timestamp: str
    room_id: str
    student_name: str
    confidence: float
    status: str
