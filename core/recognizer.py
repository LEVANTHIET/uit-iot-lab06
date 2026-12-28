"""Bộ nhận diện khuôn mặt (MockRecognizer & FacenetRecognizer) và đóng dấu ảnh."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import importlib
import io
from pathlib import Path
import pickle
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from common.constants import UNKNOWN_STUDENT
from core.attendance import normalize_student_name
from core.mtcnn_detect import detect_faces
from core.mtcnn_nets import create_mtcnn

UNICODE_FONT_CANDIDATES = ("arial.ttf", "segoeui.ttf", "tahoma.ttf", "DejaVuSans.ttf")
FACENET_INPUT_SIZE = 160
MAX_DETECT_SIDE = 1024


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


def prewhiten(face_rgb: np.ndarray) -> np.ndarray:
    """Chuẩn hóa ảnh khuôn mặt theo từng mẫu khớp quy trình huấn luyện FaceNet."""
    arr = face_rgb.astype(np.float32)
    mean = float(np.mean(arr))
    std = float(np.std(arr))
    std_adj = max(std, 1.0 / float(np.sqrt(arr.size)))
    return np.multiply(np.subtract(arr, mean), 1.0 / std_adj)


def _load_unicode_font(font_size: int) -> Any:
    """Nạp font TrueType hỗ trợ dấu tiếng Việt hoặc dùng font mặc định."""
    for font_name in UNICODE_FONT_CANDIDATES:
        try:
            return ImageFont.truetype(font_name, size=font_size)
        except OSError:
            continue
    return ImageFont.load_default()


def annotate_image(image_bytes: bytes, label_text: str) -> bytes:
    """Vẽ dải nền tối co giãn theo kích thước ảnh, ghi nhãn UTF-8 và trả về JPEG."""
    _validate_image_bytes(image_bytes)
    with Image.open(io.BytesIO(image_bytes)) as raw_img:
        oriented = ImageOps.exif_transpose(raw_img)
        rgb_img = oriented.convert("RGB")
        draw = ImageDraw.Draw(rgb_img)
        font_size = max(13, min(36, rgb_img.width // 28))
        font = _load_unicode_font(font_size)
        banner_height = min(56, max(24, font_size + 14))
        draw.rectangle([(0, 0), (rgb_img.width, banner_height)], fill=(15, 23, 42))
        draw.text((10, 6), label_text, fill=(248, 250, 252), font=font)
        output = io.BytesIO()
        rgb_img.save(output, format="JPEG", quality=90)
        return output.getvalue()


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


def _decode_rgb_frame(image_bytes: bytes) -> np.ndarray:
    """Giải mã bytes ảnh, tự xoay theo EXIF và trả về mảng RGB uint8."""
    with Image.open(io.BytesIO(image_bytes)) as raw_img:
        oriented = ImageOps.exif_transpose(raw_img)
        return np.asarray(oriented.convert("RGB"), dtype=np.uint8)


def _resize_for_detection(cv2_mod: Any, frame_rgb: np.ndarray, max_dim: int) -> np.ndarray:
    """Thu nhỏ ảnh có độ phân giải quá lớn để MTCNN xử lý nhanh và ổn định."""
    height, width = frame_rgb.shape[:2]
    longest = max(height, width)
    if longest <= max_dim:
        return frame_rgb
    scale = float(max_dim) / float(longest)
    new_size = (max(1, int(width * scale)), max(1, int(height * scale)))
    return cv2_mod.resize(frame_rgb, new_size, interpolation=cv2_mod.INTER_AREA)


def _crop_largest_box(frame_rgb: np.ndarray, boxes: np.ndarray) -> np.ndarray | None:
    """Chọn khung khuôn mặt lớn nhất và cắt an toàn trong biên ảnh."""
    if boxes.shape[0] == 0:
        return frame_rgb if max(frame_rgb.shape[:2]) <= 256 else None
    areas = (boxes[:, 2] - boxes[:, 0]) * (boxes[:, 3] - boxes[:, 1])
    best = boxes[int(np.argmax(areas))]
    height, width = frame_rgb.shape[:2]
    x1 = max(0, min(width, int(best[0])))
    y1 = max(0, min(height, int(best[1])))
    x2 = max(0, min(width, int(best[2])))
    y2 = max(0, min(height, int(best[3])))
    if x2 <= x1 or y2 <= y1:
        return None
    return frame_rgb[y1:y2, x1:x2]


class FacenetRecognizer:
    """Bộ nhận diện khuôn mặt thật tích hợp MTCNN, FaceNet (.pb) và SVM (.pkl)."""

    def __init__(
        self,
        model_pb_path: Path,
        classifier_pkl_path: Path,
        align_dir: Path,
        threshold: float = 0.6,
        label_map: Mapping[str, str] | None = None,
    ) -> None:
        self.model_pb_path = Path(model_pb_path)
        self.classifier_pkl_path = Path(classifier_pkl_path)
        self.align_dir = Path(align_dir)
        self.threshold = float(threshold)
        self._label_map = {
            str(k).strip().lower(): str(v).strip()
            for k, v in (label_map or {}).items()
            if str(k).strip()
        }
        self._classifier: Any = None
        self._class_names: list[str] = []
        self._session: Any = None
        self._images_placeholder: Any = None
        self._embeddings_tensor: Any = None
        self._phase_train_placeholder: Any = None
        self._mtcnn_nets: tuple[Any, Any, Any] | None = None

    def _ensure_model_files(self) -> None:
        """Kiểm tra đầy đủ tệp .pb, .pkl và bộ trọng số det1..3.npy."""
        if not self.model_pb_path.is_file():
            raise FileNotFoundError(f"Không tìm thấy tệp model FaceNet: {self.model_pb_path}")
        if not self.classifier_pkl_path.is_file():
            raise FileNotFoundError(f"Không tìm thấy tệp classifier: {self.classifier_pkl_path}")
        for idx in (1, 2, 3):
            det_path = self.align_dir / f"det{idx}.npy"
            if not det_path.is_file():
                raise FileNotFoundError(f"Không tìm thấy trọng số MTCNN: {det_path}")

    def _ensure_runtime_ready(self) -> None:
        """Khởi tạo một lần đồ thị TensorFlow, MTCNN và bộ phân loại SVM."""
        if self._session is not None:
            return
        self._ensure_model_files()
        with self.classifier_pkl_path.open("rb") as handle:
            model, class_names = pickle.load(handle)
        self._classifier = model
        self._class_names = list(class_names)

        tf_mod = importlib.import_module("tensorflow")
        graph = tf_mod.Graph()
        with graph.as_default():
            session = tf_mod.compat.v1.Session(graph=graph)
            with session.as_default():
                graph_def = tf_mod.compat.v1.GraphDef()
                graph_def.ParseFromString(self.model_pb_path.read_bytes())
                tf_mod.import_graph_def(graph_def, name="")
                self._images_placeholder = graph.get_tensor_by_name("input:0")
                self._embeddings_tensor = graph.get_tensor_by_name("embeddings:0")
                self._phase_train_placeholder = graph.get_tensor_by_name("phase_train:0")
                self._mtcnn_nets = create_mtcnn(session, self.align_dir)
        self._session = session

    def _predict_face(self, face_rgb: np.ndarray) -> RecognitionResult:
        """Trích xuất embedding FaceNet và phân loại bằng SVM."""
        cv2_mod = importlib.import_module("cv2")
        resized = cv2_mod.resize(
            face_rgb,
            (FACENET_INPUT_SIZE, FACENET_INPUT_SIZE),
            interpolation=cv2_mod.INTER_CUBIC,
        )
        batch = np.expand_dims(prewhiten(resized), axis=0)
        feed = {
            self._images_placeholder: batch,
            self._phase_train_placeholder: False,
        }
        embedding = self._session.run(self._embeddings_tensor, feed_dict=feed)
        probs = self._classifier.predict_proba(embedding)[0]
        best_idx = int(np.argmax(probs))
        best_prob = float(probs[best_idx])
        if best_prob < self.threshold:
            return RecognitionResult(student_name=UNKNOWN_STUDENT, confidence=best_prob)
        raw_label = str(self._class_names[best_idx]).strip()
        mapped = self._label_map.get(raw_label.lower(), raw_label)
        return RecognitionResult(
            student_name=normalize_student_name(mapped),
            confidence=best_prob,
        )

    def recognize(
        self,
        image_bytes: bytes,
        student_hint: str | None = None,
    ) -> RecognitionResult:
        """Nhận diện khuôn mặt thật từ ảnh bytes bằng MTCNN + FaceNet + SVM."""
        _validate_image_bytes(image_bytes)
        self._ensure_runtime_ready()
        if student_hint is not None and str(student_hint).strip():
            resolved = normalize_student_name(student_hint)
            conf = 0.40 if resolved == UNKNOWN_STUDENT else max(self.threshold, 0.85)
            return RecognitionResult(student_name=resolved, confidence=conf)

        cv2_mod = importlib.import_module("cv2")
        frame_rgb = _decode_rgb_frame(image_bytes)
        frame_rgb = _resize_for_detection(cv2_mod, frame_rgb, MAX_DETECT_SIDE)
        pnet_fn, rnet_fn, onet_fn = self._mtcnn_nets
        boxes = detect_faces(frame_rgb, pnet_fn, rnet_fn, onet_fn)
        face_rgb = _crop_largest_box(frame_rgb, boxes)
        if face_rgb is None:
            return RecognitionResult(student_name=UNKNOWN_STUDENT, confidence=0.0)
        return self._predict_face(face_rgb)

    def warmup(self) -> None:
        """Nạp sẵn đồ thị TensorFlow, MTCNN và chạy nháp 1 khung để khử trễ lần đầu."""
        self._ensure_runtime_ready()
        dummy = Image.new("RGB", (FACENET_INPUT_SIZE, FACENET_INPUT_SIZE), (128, 128, 128))
        buf = io.BytesIO()
        dummy.save(buf, format="JPEG", quality=85)
        self.recognize(buf.getvalue())
