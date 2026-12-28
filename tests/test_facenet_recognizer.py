"""Kiểm thử đơn vị và tích hợp thật cho MTCNN + FacenetRecognizer từ Lab 05."""

import io
from pathlib import Path
import unittest

import numpy as np
from PIL import Image

from common.constants import UNKNOWN_STUDENT
from common.roster import load_roster
from core.recognizer import FacenetRecognizer, annotate_image, prewhiten
from edge.camera_client import generate_sample_frame

PROJECT_ROOT = Path(__file__).resolve().parents[1]
MODEL_PB = PROJECT_ROOT / "models" / "20180402-114759.pb"
CLASSIFIER_PKL = PROJECT_ROOT / "models" / "facemodel.pkl"
ALIGN_DIR = PROJECT_ROOT / "models" / "align"
SAMPLES_DIR = PROJECT_ROOT / "samples" / "faces"

HAS_FACENET_ASSETS = (
    MODEL_PB.is_file()
    and CLASSIFIER_PKL.is_file()
    and (ALIGN_DIR / "det1.npy").is_file()
    and (SAMPLES_DIR / "processed" / "levanthiet_1.png").is_file()
)


class TestFacenetHelpers(unittest.TestCase):
    """Kiểm chứng hàm tiền xử lý prewhiten, đóng dấu UTF-8 và kiểm tra tệp model."""

    def test_prewhiten_zero_mean_unit_variance(self) -> None:
        sample = np.arange(160 * 160 * 3, dtype=np.uint8).reshape(160, 160, 3)
        whitened = prewhiten(sample)
        self.assertEqual(whitened.shape, (160, 160, 3))
        self.assertAlmostEqual(float(np.mean(whitened)), 0.0, places=4)
        self.assertAlmostEqual(float(np.std(whitened)), 1.0, places=3)

    def test_annotate_image_supports_vietnamese_utf8(self) -> None:
        frame = generate_sample_frame("Room-C101")
        annotated = annotate_image(frame, "Room-C101 | Nguyễn Võ Minh Trí | 23:15:00 15/12/2026")
        with Image.open(io.BytesIO(annotated)) as img:
            self.assertEqual(img.format, "JPEG")
            self.assertGreater(img.width, 0)

    def test_missing_model_raises_file_not_found(self) -> None:
        recognizer = FacenetRecognizer(
            model_pb_path=PROJECT_ROOT / "models" / "missing.pb",
            classifier_pkl_path=CLASSIFIER_PKL,
            align_dir=ALIGN_DIR,
        )
        frame = generate_sample_frame("Room-C101")
        with self.assertRaises(FileNotFoundError):
            recognizer.recognize(frame)


@unittest.skipUnless(HAS_FACENET_ASSETS, "Chưa trích xuất bộ model và ảnh mẫu Lab 05.")
class TestFacenetRealInference(unittest.TestCase):
    """Kiểm chứng nhận diện thật trên ảnh processed và raw của 3 thành viên nhóm."""

    _recognizer: FacenetRecognizer | None = None

    @classmethod
    def setUpClass(cls) -> None:
        roster = load_roster()
        cls._recognizer = FacenetRecognizer(
            model_pb_path=MODEL_PB,
            classifier_pkl_path=CLASSIFIER_PKL,
            align_dir=ALIGN_DIR,
            threshold=0.6,
            label_map=roster.label_map_dict(),
        )

    def test_recognize_processed_faces_all_three_members(self) -> None:
        cases = (
            ("hohoangtien_1.png", "Hồ Hoàng Tiến"),
            ("levanthiet_1.png", "Lê Văn Thiết"),
            ("nguyenvominhtri_1.png", "Nguyễn Võ Minh Trí"),
        )
        for filename, expected_name in cases:
            img_bytes = (SAMPLES_DIR / "processed" / filename).read_bytes()
            res = self._recognizer.recognize(img_bytes)
            self.assertEqual(res.student_name, expected_name)
            self.assertGreaterEqual(res.confidence, 0.6)

    def test_recognize_raw_photos_all_three_members(self) -> None:
        cases = (
            ("hohoangtien_1.jpg", "Hồ Hoàng Tiến"),
            ("levanthiet_1.jpg", "Lê Văn Thiết"),
            ("nguyenvominhtri_1.jpg", "Nguyễn Võ Minh Trí"),
        )
        for filename, expected_name in cases:
            img_bytes = (SAMPLES_DIR / "raw" / filename).read_bytes()
            res = self._recognizer.recognize(img_bytes)
            self.assertEqual(res.student_name, expected_name)
            self.assertGreaterEqual(res.confidence, 0.6)

    def test_blank_frame_returns_unknown(self) -> None:
        blank = Image.new("RGB", (640, 480), color=(30, 41, 59))
        buf = io.BytesIO()
        blank.save(buf, format="JPEG")
        res = self._recognizer.recognize(buf.getvalue())
        self.assertEqual(res.student_name, UNKNOWN_STUDENT)


if __name__ == "__main__":
    unittest.main()
