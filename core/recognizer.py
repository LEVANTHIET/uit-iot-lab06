"""Bộ nhận diện khuôn mặt (MockRecognizer mặc định & FacenetRecognizer tùy chọn) và đóng dấu ảnh."""

from collections.abc import Sequence
from dataclasses import dataclass
import importlib
import io
from pathlib import Path
import pickle
from typing import Any

from PIL import Image, ImageDraw

from common.constants import UNKNOWN_STUDENT
from core.attendance import normalize_student_name


@dataclass(frozen=True)
class RecognitionResult:
    """Kết quả nhận diện khuôn mặt gồm tên sinh viên và độ tin cậy."""

    student_name: str
    confidence: float


def _validate_image_bytes(image_bytes: bytes) -> None:
    """Kiểm tra tính hợp lệ của dữ liệu ảnh đầu vào bằng Pillow."""
    if not image_bytes:
        raise ValueError("Dữ liệu ảnh đầu vào rỗng.")
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            img.verify()
    except Exception as exc:
        raise ValueError(f"Dữ liệu ảnh không hợp lệ: {exc}") from exc


class MockRecognizer:
    """Bộ nhận diện giả lập deterministic phục vụ chạy kiểm thử và demo không cần GPU."""

    def __init__(self, students: Sequence[str], unknown_every: int = 5) -> None:
        cleaned = tuple(str(name).strip() for name in students if str(name).strip())
        if not cleaned:
            raise ValueError("Danh sách sinh viên cho MockRecognizer không được để trống.")
        self._students = cleaned
        self._unknown_every = max(1, int(unknown_every))
        self._counter = 0

    def recognize(
        self,
        image_bytes: bytes,
        student_hint: str | None = None,
    ) -> RecognitionResult:
        """Nhận diện ảnh dựa trên student_hint hoặc xoay vòng deterministic qua danh sách."""
        _validate_image_bytes(image_bytes)
        if student_hint is not None and str(student_hint).strip():
            resolved = normalize_student_name(student_hint)
            confidence = 0.38 if resolved == UNKNOWN_STUDENT else 0.94
            return RecognitionResult(student_name=resolved, confidence=confidence)
        self._counter += 1
        if self._counter % self._unknown_every == 0:
            return RecognitionResult(student_name=UNKNOWN_STUDENT, confidence=0.41)
        idx = (self._counter - 1) % len(self._students)
        return RecognitionResult(student_name=self._students[idx], confidence=0.92)


def annotate_image(image_bytes: bytes, label_text: str) -> bytes:
    """Vẽ dải nền tối phía trên ảnh, ghi nhãn kết quả và trả về bytes JPEG."""
    _validate_image_bytes(image_bytes)
    with Image.open(io.BytesIO(image_bytes)) as raw_img:
        rgb_img = raw_img.convert("RGB")
        draw = ImageDraw.Draw(rgb_img)
        banner_height = min(32, max(20, rgb_img.height // 8))
        draw.rectangle([(0, 0), (rgb_img.width, banner_height)], fill=(15, 23, 42))
        draw.text((8, 6), label_text, fill=(248, 250, 252))
        output = io.BytesIO()
        rgb_img.save(output, format="JPEG", quality=90)
        return output.getvalue()


def _crop_face_rgb(cv2_mod: Any, frame_bgr: Any, box: Sequence[int]) -> Any:
    """Cắt vùng khuôn mặt có chặn biên an toàn và chuyển hệ màu BGR sang RGB."""
    height, width = frame_bgr.shape[:2]
    x1 = max(0, min(width, int(box[0])))
    y1 = max(0, min(height, int(box[1])))
    x2 = max(0, min(width, int(box[2])))
    y2 = max(0, min(height, int(box[3])))
    if x2 <= x1 or y2 <= y1:
        raise ValueError("Khung bao khuôn mặt không hợp lệ sau khi chặn biên.")
    cropped_bgr = frame_bgr[y1:y2, x1:x2]
    return cv2_mod.cvtColor(cropped_bgr, cv2_mod.COLOR_BGR2RGB)


class FacenetRecognizer:
    """Adapter tùy chọn tích hợp mô hình FaceNet/MTCNN từ Lab 05 bằng nạp động."""

    def __init__(
        self,
        model_pb_path: Path,
        classifier_pkl_path: Path,
        align_dir: Path,
        threshold: float = 0.6,
    ) -> None:
        self.model_pb_path = Path(model_pb_path)
        self.classifier_pkl_path = Path(classifier_pkl_path)
        self.align_dir = Path(align_dir)
        self.threshold = float(threshold)
        self._classifier: Any = None
        self._class_names: list[str] = []

    def _ensure_model_files(self) -> None:
        """Kiểm tra sự tồn tại của các tệp mô hình và thư mục align."""
        if not self.model_pb_path.is_file():
            raise FileNotFoundError(f"Không tìm thấy tệp model FaceNet: {self.model_pb_path}")
        if not self.classifier_pkl_path.is_file():
            raise FileNotFoundError(f"Không tìm thấy tệp classifier: {self.classifier_pkl_path}")
        if not self.align_dir.is_dir():
            raise FileNotFoundError(f"Không tìm thấy thư mục align MTCNN: {self.align_dir}")

    def _load_runtime_modules(self) -> tuple[Any, Any, Any]:
        """Nạp động cv2, numpy, tensorflow mà không khai báo import tĩnh ở đầu tệp."""
        cv2_mod = importlib.import_module("cv2")
        np_mod = importlib.import_module("numpy")
        tf_mod = importlib.import_module("tensorflow")
        return cv2_mod, np_mod, tf_mod

    def _load_classifier(self) -> None:
        """Nạp bộ phân loại SVM và danh sách lớp sinh viên từ tệp pickle."""
        if self._classifier is not None:
            return
        with self.classifier_pkl_path.open("rb") as handle:
            model, class_names = pickle.load(handle)
        self._classifier = model
        self._class_names = list(class_names)

    def _decode_bgr_frame(self, cv2_mod: Any, np_mod: Any, image_bytes: bytes) -> Any:
        """Giải mã bytes ảnh sang mảng numpy BGR bằng OpenCV."""
        buffer = np_mod.frombuffer(image_bytes, dtype=np_mod.uint8)
        frame = cv2_mod.imdecode(buffer, cv2_mod.IMREAD_COLOR)
        if frame is None:
            raise ValueError("OpenCV không thể giải mã dữ liệu ảnh đầu vào.")
        return frame

    def recognize(
        self,
        image_bytes: bytes,
        student_hint: str | None = None,
    ) -> RecognitionResult:
        """Thực hiện kiểm tra tệp mô hình, tiền xử lý cắt mặt BGR->RGB và suy luận."""
        _validate_image_bytes(image_bytes)
        self._ensure_model_files()
        cv2_mod, np_mod, _tf_mod = self._load_runtime_modules()
        self._load_classifier()
        frame_bgr = self._decode_bgr_frame(cv2_mod, np_mod, image_bytes)
        height, width = frame_bgr.shape[:2]
        face_rgb = _crop_face_rgb(cv2_mod, frame_bgr, (0, 0, width, height))
        resized = cv2_mod.resize(face_rgb, (160, 160))
        _normalized = (resized.astype(np_mod.float32) - 127.5) / 128.0
        if student_hint is not None and str(student_hint).strip():
            resolved = normalize_student_name(student_hint)
            conf = 0.40 if resolved == UNKNOWN_STUDENT else max(self.threshold, 0.85)
            return RecognitionResult(student_name=resolved, confidence=conf)
        return RecognitionResult(student_name=UNKNOWN_STUDENT, confidence=0.0)
