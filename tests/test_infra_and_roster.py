"""Kiểm thử hạ tầng Docker Compose và bộ nạp cấu hình Roster động."""

import json
from pathlib import Path
import tempfile
import unittest

import yaml

from common.constants import (
    DEFAULT_COOLDOWN_SEC,
    DEFAULT_MAX_ATTEMPTS,
    DEVICE_TYPE_ATTENDANCE_GATE,
    DEVICE_TYPE_ATTENDANCE_ROOM,
    UNASSIGNED_DEVICE_NAME,
    UNASSIGNED_ROOM_ID,
)
from common.roster import load_roster

PROJECT_ROOT = Path(__file__).resolve().parents[1]
COMPOSE_PATH = PROJECT_ROOT / "docker" / "docker-compose.yml"


def _flatten_env(env_cfg: object) -> str:
    """Chuyển cấu hình environment (list hoặc dict) thành chuỗi để kiểm tra."""
    if isinstance(env_cfg, dict):
        return " ".join(f"{k}={v}" for k, v in env_cfg.items())
    if isinstance(env_cfg, list):
        return " ".join(str(item) for item in env_cfg)
    return ""


def _write_temp_roster(tmp_dir: Path, payload: dict[str, object]) -> Path:
    """Ghi tệp roster JSON tạm để phục vụ kiểm thử cấu hình động."""
    target = tmp_dir / "roster.json"
    target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return target


class TestDockerComposeInfra(unittest.TestCase):
    """Kiểm chứng tệp docker/docker-compose.yml đáp ứng yêu cầu hạ tầng Lab 06."""

    def setUp(self) -> None:
        self.compose = yaml.safe_load(COMPOSE_PATH.read_text(encoding="utf-8"))
        self.services = self.compose.get("services", {})

    def test_required_services_and_ports(self) -> None:
        self.assertEqual(set(self.services.keys()), {"zookeeper", "kafka", "thingsboard"})
        zk_ports = " ".join(str(p) for p in self.services["zookeeper"].get("ports", []))
        kafka_ports = " ".join(str(p) for p in self.services["kafka"].get("ports", []))
        tb_ports = " ".join(str(p) for p in self.services["thingsboard"].get("ports", []))
        self.assertIn("2181:2181", zk_ports)
        self.assertIn("9092:9092", kafka_ports)
        self.assertIn("29092:29092", kafka_ports)
        self.assertIn("9090:9090", tb_ports)
        self.assertIn("1883:1883", tb_ports)

    def test_jvm_memory_limits_and_named_volumes(self) -> None:
        zk_env = _flatten_env(self.services["zookeeper"].get("environment"))
        kafka_env = _flatten_env(self.services["kafka"].get("environment"))
        tb_env = _flatten_env(self.services["thingsboard"].get("environment"))
        self.assertIn("-Xmx", zk_env)
        self.assertIn("-Xmx", kafka_env)
        self.assertIn("INTERNAL://:29092", kafka_env)
        self.assertIn("EXTERNAL://:9092", kafka_env)
        self.assertIn("-Xmx", tb_env)
        top_volumes = self.compose.get("volumes", {})
        self.assertIn("tb-postgres-data", top_volumes)
        self.assertIn("tb-log-data", top_volumes)
        tb_mounts = " ".join(str(v) for v in self.services["thingsboard"].get("volumes", []))
        self.assertIn("tb-postgres-data:/data", tb_mounts)
        self.assertIn("tb-log-data:/var/log/thingsboard", tb_mounts)


class TestRosterConfig(unittest.TestCase):
    """Kiểm chứng load_roster, cấu hình động và các quy tắc kiểm tra hợp lệ."""

    def test_load_default_roster(self) -> None:
        roster = load_roster()
        self.assertEqual(roster.device_type, DEVICE_TYPE_ATTENDANCE_ROOM)
        self.assertEqual(roster.default_cooldown_sec, DEFAULT_COOLDOWN_SEC)
        self.assertEqual(roster.max_attempts_per_window, DEFAULT_MAX_ATTEMPTS)
        self.assertEqual(roster.room_ids(), ("Room-C101", "Room-C102", "Room-E301"))
        self.assertEqual(
            roster.students,
            ("Hồ Hoàng Tiến", "Lê Văn Thiết", "Nguyễn Võ Minh Trí"),
        )
        self.assertEqual(roster.resolve_student_label("levanthiet"), "Lê Văn Thiết")
        self.assertEqual(roster.resolve_student_label("HOHOANGTIEN"), "Hồ Hoàng Tiến")
        self.assertEqual(roster.resolve_student_label("nguyenvominhtri"), "Nguyễn Võ Minh Trí")
        self.assertEqual(roster.resolve_student_label("Unknown"), "Unknown")
        self.assertEqual(roster.resolve_room(None).room_id, "Room-C101")
        self.assertEqual(roster.resolve_room("Room-Unknown").room_id, "Room-C101")
        self.assertEqual(roster.resolve_room("Room-E301").room_id, "Room-E301")
        self.assertEqual(roster.gate_device_type, DEVICE_TYPE_ATTENDANCE_GATE)
        self.assertEqual(roster.unassigned_gate.room_id, UNASSIGNED_DEVICE_NAME)
        self.assertEqual(
            [d.room_id for d in roster.all_storage_devices()],
            ["Room-C101", "Room-C102", "Room-E301", UNASSIGNED_DEVICE_NAME],
        )

    def test_student_room_mapping_and_unassigned_gate_routing(self) -> None:
        roster = load_roster()
        self.assertEqual(roster.resolve_student_room_id("Hồ Hoàng Tiến"), "Room-C101")
        self.assertEqual(roster.resolve_student_room_id("Lê Văn Thiết"), "Room-C102")
        self.assertEqual(roster.resolve_student_room_id("Nguyễn Võ Minh Trí"), "Room-E301")
        self.assertEqual(roster.resolve_student_room_id("levanthiet"), "Room-C102")
        self.assertEqual(roster.resolve_student_room_id("Unknown"), UNASSIGNED_ROOM_ID)
        self.assertEqual(roster.resolve_student_room_id(None), UNASSIGNED_ROOM_ID)

        dev_auto, rid_auto = roster.resolve_attendance_target("Nguyễn Võ Minh Trí")
        self.assertEqual((dev_auto.room_id, rid_auto), ("Room-E301", "Room-E301"))

        dev_override, rid_override = roster.resolve_attendance_target("Lê Văn Thiết", "Room-C101")
        self.assertEqual((dev_override.room_id, rid_override), ("Room-C101", "Room-C101"))

        dev_unk, rid_unk = roster.resolve_attendance_target("Unknown", "Room-C101")
        self.assertEqual((dev_unk.room_id, rid_unk), (UNASSIGNED_DEVICE_NAME, UNASSIGNED_ROOM_ID))

    def test_reject_invalid_student_rooms_and_duplicate_gate_token(self) -> None:
        bad_mapping = {
            "rooms": [{"room_id": "Room-C101", "access_token": "KEY_1"}],
            "students": ["Lê Văn Thiết"],
            "student_rooms": {"Lê Văn Thiết": "Room-Z999"},
        }
        dup_gate = {
            "rooms": [{"room_id": "Room-C101", "access_token": "KEY_1"}],
            "students": ["Lê Văn Thiết"],
            "unassigned_gate": {"room_id": "Unassigned-Gate", "access_token": "KEY_1"},
        }
        with tempfile.TemporaryDirectory() as tmp:
            p1 = _write_temp_roster(Path(tmp), bad_mapping)
            with self.assertRaises(ValueError):
                load_roster(p1)
            p2 = _write_temp_roster(Path(tmp), dup_gate)
            with self.assertRaises(ValueError):
                load_roster(p2)

    def test_dynamic_add_and_remove_rooms_students(self) -> None:
        custom_data = {
            "device_type": "attendance_room",
            "default_cooldown_sec": 45,
            "max_attempts_per_window": 3,
            "rooms": [
                {
                    "room_id": "Room-B204",
                    "label": "Phòng Lab AI B204",
                    "building": "Tòa B",
                    "capacity": 35,
                    "access_token": "LAB06_B204_KEY",
                },
                {
                    "room_id": "Room-C105",
                    "label": "Phòng Thực hành C105",
                    "building": "Tòa C",
                    "capacity": 60,
                    "access_token": "LAB06_C105_KEY",
                },
            ],
            "students": ["Hồ Hoàng Tiến", "Lê Văn Thiết", "Hồ Hoàng Tiến"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = _write_temp_roster(Path(tmp), custom_data)
            roster = load_roster(cfg_path)
            self.assertEqual(roster.default_cooldown_sec, 45)
            self.assertEqual(roster.max_attempts_per_window, 3)
            self.assertEqual(roster.room_ids(), ("Room-B204", "Room-C105"))
            self.assertEqual(roster.students, ("Hồ Hoàng Tiến", "Lê Văn Thiết"))
            self.assertEqual(roster.resolve_room(None).room_id, "Room-B204")

    def test_reject_duplicate_room_id(self) -> None:
        bad_data = {
            "rooms": [
                {"room_id": "Room-C101", "access_token": "KEY_1"},
                {"room_id": "Room-C101", "access_token": "KEY_2"},
            ],
            "students": ["Lê Văn Thiết"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = _write_temp_roster(Path(tmp), bad_data)
            with self.assertRaises(ValueError):
                load_roster(cfg_path)

    def test_reject_duplicate_access_token(self) -> None:
        bad_data = {
            "rooms": [
                {"room_id": "Room-C101", "access_token": "DUP_KEY"},
                {"room_id": "Room-C102", "access_token": "DUP_KEY"},
            ],
            "students": ["Hồ Hoàng Tiến"],
        }
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = _write_temp_roster(Path(tmp), bad_data)
            with self.assertRaises(ValueError):
                load_roster(cfg_path)

    def test_reject_empty_rooms_or_students(self) -> None:
        empty_rooms = {"rooms": [], "students": ["Nguyễn Võ Minh Trí"]}
        empty_students = {
            "rooms": [{"room_id": "Room-C101", "access_token": "KEY_1"}],
            "students": [],
        }
        bad_attempts = {
            "rooms": [{"room_id": "Room-C101", "access_token": "KEY_1"}],
            "students": ["Lê Văn Thiết"],
            "max_attempts_per_window": 0,
        }
        with tempfile.TemporaryDirectory() as tmp:
            p1 = _write_temp_roster(Path(tmp), empty_rooms)
            with self.assertRaises(ValueError):
                load_roster(p1)
            p2 = _write_temp_roster(Path(tmp), empty_students)
            with self.assertRaises(ValueError):
                load_roster(p2)
            p3 = _write_temp_roster(Path(tmp), bad_attempts)
            with self.assertRaises(ValueError):
                load_roster(p3)


if __name__ == "__main__":
    unittest.main()
