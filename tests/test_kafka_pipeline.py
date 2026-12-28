"""Kiểm thử ranh giới kiến trúc edge/, nhận diện ảnh và pipeline AttendanceProcessor."""

import io
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import MagicMock

from PIL import Image
import numpy as np

from cloud.recognition_server import AttendanceProcessor
from cloud.tb_client import ThingsBoardClient
from common.constants import (
    STATUS_UNKNOWN,
    STATUS_VERIFIED,
    UNASSIGNED_ROOM_ID,
    UNKNOWN_STUDENT,
)
from common.roster import load_roster
from core.recognizer import MockRecognizer, annotate_image
from edge.camera_client import generate_sample_frame, prepare_image_bytes, resolve_image_paths
from edge.usb_camera import UsbCameraCapture, encode_bgr_frame_jpeg

PROJECT_ROOT = Path(__file__).resolve().parents[1]
EDGE_DIR = PROJECT_ROOT / "edge"
IMPORT_PATTERN = re.compile(r"^\s*(?:from\s+([a-zA-Z0-9_\.]+)\s+import|import\s+([a-zA-Z0-9_\.]+))")


def _extract_root_imports(py_file: Path) -> set[str]:
    """Quét các dòng import tĩnh để lấy tập tên package gốc trong tệp Python."""
    roots: set[str] = set()
    for line in py_file.read_text(encoding="utf-8").splitlines():
        match = IMPORT_PATTERN.match(line)
        if match:
            module_name = match.group(1) or match.group(2)
            roots.add(module_name.split(".")[0])
    return roots


def _assert_valid_jpeg(test_case: unittest.TestCase, data: bytes) -> None:
    """Xác minh bytes đầu ra là ảnh JPEG hợp lệ đọc được bằng Pillow."""
    test_case.assertGreater(len(data), 100)
    with Image.open(io.BytesIO(data)) as img:
        test_case.assertEqual(img.format, "JPEG")
        test_case.assertGreater(img.width, 0)
        test_case.assertGreater(img.height, 0)


class TestArchitectureBoundaryAndMedia(unittest.TestCase):
    """Kiểm chứng ranh giới thư mục edge/ và các hàm sinh/nhận diện/đóng dấu ảnh."""

    def test_edge_never_imports_cloud_or_dashboard(self) -> None:
        edge_files = list(EDGE_DIR.glob("*.py"))
        self.assertGreaterEqual(len(edge_files), 2)
        for py_file in edge_files:
            imports = _extract_root_imports(py_file)
            self.assertNotIn("cloud", imports, f"{py_file.name} vi phạm import cloud")
            self.assertNotIn("dashboard", imports, f"{py_file.name} vi phạm import dashboard")

    def test_generate_sample_frame_and_annotate_image(self) -> None:
        frame = generate_sample_frame("Room-C101", label="Lê Văn Thiết")
        _assert_valid_jpeg(self, frame)
        annotated = annotate_image(frame, "Room-C101 | Lê Văn Thiết | 10:15:30 15/12/2026")
        _assert_valid_jpeg(self, annotated)

    def test_mock_recognizer_and_corrupted_bytes_rejected(self) -> None:
        frame = generate_sample_frame("Room-C101")
        recognizer = MockRecognizer(["Lê Văn Thiết", "Hồ Hoàng Tiến"], unknown_every=3)

        hinted = recognizer.recognize(frame, student_hint="Nguyễn Võ Minh Trí")
        self.assertEqual(hinted.student_name, "Nguyễn Võ Minh Trí")
        self.assertGreater(hinted.confidence, 0.8)

        r1 = recognizer.recognize(frame)
        r2 = recognizer.recognize(frame)
        r3 = recognizer.recognize(frame)
        self.assertEqual(r1.student_name, "Lê Văn Thiết")
        self.assertEqual(r2.student_name, "Hồ Hoàng Tiến")
        self.assertEqual(r3.student_name, UNKNOWN_STUDENT)

        with self.assertRaises(ValueError):
            recognizer.recognize(b"not-a-valid-jpeg")
        with self.assertRaises(ValueError):
            annotate_image(b"", "label")

    def test_prepare_image_bytes_resizes_and_resolves_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            img_dir = Path(tmp) / "imgs"
            img_dir.mkdir()
            large_path = img_dir / "b_large.png"
            small_path = img_dir / "a_small.jpg"
            Image.new("RGB", (1600, 1200), (10, 20, 30)).save(large_path)
            Image.new("RGB", (320, 240), (40, 50, 60)).save(small_path)

            resolved_dir = resolve_image_paths(None, str(img_dir))
            self.assertEqual([p.name for p in resolved_dir], ["a_small.jpg", "b_large.png"])

            resolved_csv = resolve_image_paths(str(small_path), str(large_path))
            self.assertEqual([p.name for p in resolved_csv], ["a_small.jpg", "b_large.png"])

            resized_bytes = prepare_image_bytes(large_path, max_dim=800)
            _assert_valid_jpeg(self, resized_bytes)
            with Image.open(io.BytesIO(resized_bytes)) as img:
                self.assertLessEqual(max(img.size), 800)

    def test_usb_camera_capture_flushes_warmup_and_handles_missing_device(self) -> None:
        fake_cap = MagicMock()
        fake_cap.isOpened.return_value = True
        fake_frame = np.zeros((960, 1280, 3), dtype=np.uint8)
        fake_cap.read.return_value = (True, fake_frame)

        with UsbCameraCapture(camera_index=0, warmup_frames=5, max_dim=640, capture_factory=lambda _i: fake_cap) as cam:
            jpeg_bytes = cam.capture_jpeg()
            _assert_valid_jpeg(self, jpeg_bytes)
            with Image.open(io.BytesIO(jpeg_bytes)) as img:
                self.assertLessEqual(max(img.size), 640)
        self.assertEqual(fake_cap.read.call_count, 6)
        fake_cap.release.assert_called_once()

        broken_cap = MagicMock()
        broken_cap.isOpened.return_value = False
        with self.assertRaises(RuntimeError):
            UsbCameraCapture(capture_factory=lambda _i: broken_cap).open()
        broken_cap.release.assert_called_once()

        with self.assertRaises(ValueError):
            encode_bgr_frame_jpeg(None)


class TestAttendanceProcessorPipeline(unittest.TestCase):
    """Kiểm chứng luồng xử lý AttendanceProcessor kết hợp cooldown 30s và ThingsBoard."""

    def setUp(self) -> None:
        self.roster = load_roster()
        self.tb_client = MagicMock(spec=ThingsBoardClient)
        self.recognizer = MockRecognizer(self.roster.students)
        self.processor = AttendanceProcessor(
            roster=self.roster,
            recognizer=self.recognizer,
            tb_client=self.tb_client,
            cooldown_sec=30.0,
        )
        self.frame = generate_sample_frame("Room-C101")

    def test_auto_infer_room_from_student_and_null_for_unknown(self) -> None:
        base_ts = 1797304530000
        expected_pairs = (
            ("Hồ Hoàng Tiến", "Room-C101"),
            ("Lê Văn Thiết", "Room-C102"),
            ("Nguyễn Võ Minh Trí", "Room-E301"),
        )
        for offset, (student, expected_room) in enumerate(expected_pairs):
            outcome = self.processor.process_message(
                self.frame,
                headers={"student_hint": student},
                ts_ms=base_ts + offset * 1000,
            )
            self.assertTrue(outcome["stored"])
            self.assertEqual(outcome["event"].room_id, expected_room)
            self.assertEqual(outcome["reply_headers"]["room_id"], expected_room)
            self.assertEqual(outcome["event"].status, STATUS_VERIFIED)
            _assert_valid_jpeg(self, outcome["annotated_image"])
            expected_token = self.roster.get_room(expected_room).access_token
            self.assertEqual(self.tb_client.send_telemetry.call_args[0][0], expected_token)

        unk = self.processor.process_message(
            self.frame,
            headers={"room_id": "Room-C101", "student_hint": UNKNOWN_STUDENT},
            ts_ms=base_ts + 4000,
        )
        self.assertTrue(unk["stored"])
        self.assertEqual(unk["event"].room_id, UNASSIGNED_ROOM_ID)
        self.assertEqual(unk["reply_headers"]["room_id"], UNASSIGNED_ROOM_ID)
        self.assertEqual(unk["event"].status, STATUS_UNKNOWN)
        self.assertEqual(
            self.tb_client.send_telemetry.call_args[0][0],
            self.roster.unassigned_gate.access_token,
        )

        unk_dup = self.processor.process_message(
            self.frame,
            headers={"student_hint": UNKNOWN_STUDENT},
            ts_ms=base_ts + 10000,
        )
        self.assertFalse(unk_dup["stored"])
        self.assertEqual(self.tb_client.send_telemetry.call_count, 4)

    def test_explicit_room_override_for_verified_student(self) -> None:
        base_ts = 1797304530000
        res1 = self.processor.process_message(
            self.frame,
            headers={"room_id": "Room-E301", "student_hint": "Lê Văn Thiết"},
            ts_ms=base_ts,
        )
        self.assertTrue(res1["stored"])
        self.assertEqual(res1["event"].room_id, "Room-E301")
        self.assertEqual(res1["event"].status, STATUS_VERIFIED)
        self.assertEqual(res1["reply_headers"]["stored"], "true")
        self.assertEqual(
            self.tb_client.send_telemetry.call_args[0][0],
            self.roster.get_room("Room-E301").access_token,
        )

    def test_deduplication_blocks_within_30s_and_allows_other_room_student_or_after_30s(self) -> None:
        base_ts = 1797304530000
        first = self.processor.process_message(
            self.frame,
            headers={"room_id": "Room-C101", "student_hint": "Lê Văn Thiết"},
            ts_ms=base_ts,
        )
        self.assertTrue(first["stored"])

        dup = self.processor.process_message(
            self.frame,
            headers={"room_id": "Room-C101", "student_hint": "Lê Văn Thiết"},
            ts_ms=base_ts + 15000,
        )
        self.assertFalse(dup["stored"])
        self.assertEqual(dup["reply_headers"]["stored"], "false")
        self.assertEqual(self.tb_client.send_telemetry.call_count, 1)

        other_room = self.processor.process_message(
            self.frame,
            headers={"room_id": "Room-C102", "student_hint": "Lê Văn Thiết"},
            ts_ms=base_ts + 16000,
        )
        self.assertTrue(other_room["stored"])

        other_student = self.processor.process_message(
            self.frame,
            headers={"room_id": "Room-C101", "student_hint": "Nguyễn Võ Minh Trí"},
            ts_ms=base_ts + 17000,
        )
        self.assertTrue(other_student["stored"])

        after_cooldown = self.processor.process_message(
            self.frame,
            headers={"room_id": "Room-C101", "student_hint": "Lê Văn Thiết"},
            ts_ms=base_ts + 30000,
        )
        self.assertTrue(after_cooldown["stored"])
        self.assertEqual(self.tb_client.send_telemetry.call_count, 4)


if __name__ == "__main__":
    unittest.main()
