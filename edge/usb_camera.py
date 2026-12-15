"""Module thu hình từ USB Camera trên Raspberry Pi 4 hoặc PC bằng OpenCV."""

from collections.abc import Callable
import io
from typing import Any

import cv2
from PIL import Image


def encode_bgr_frame_jpeg(frame_bgr: Any, max_dim: int = 800, quality: int = 90) -> bytes:
    """Chuyển khung hình BGR sang RGB, thu nhỏ kích thước và nén thành JPEG bytes."""
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        raise ValueError("Khung hình đầu vào từ USB Camera rỗng hoặc không hợp lệ.")
    rgb_arr = frame_bgr[:, :, ::-1]
    img = Image.fromarray(rgb_arr, mode="RGB")
    if max_dim > 0 and max(img.size) > max_dim:
        img.thumbnail((max_dim, max_dim))
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


class UsbCameraCapture:
    """Trình đọc USB Camera hỗ trợ xả frame đệm V4L2 và giải phóng tài nguyên an toàn."""

    def __init__(
        self,
        camera_index: int = 0,
        warmup_frames: int = 5,
        max_dim: int = 800,
        capture_factory: Callable[[int], Any] | None = None,
    ) -> None:
        self.camera_index = int(camera_index)
        self.warmup_frames = max(0, int(warmup_frames))
        self.max_dim = int(max_dim)
        self._capture_factory = capture_factory or cv2.VideoCapture
        self._cap: Any = None

    def open(self) -> "UsbCameraCapture":
        """Mở thiết bị USB Camera theo camera_index."""
        if self._cap is not None:
            return self
        cap = self._capture_factory(self.camera_index)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"Không mở được USB Camera tại index={self.camera_index}.")
        self._cap = cap
        return self

    def capture_jpeg(self) -> bytes:
        """Xả các khung hình cũ trong buffer và chụp một khung mới dưới dạng JPEG."""
        if self._cap is None:
            self.open()
        for _ in range(self.warmup_frames):
            self._cap.read()
        ok, frame = self._cap.read()
        if not ok or frame is None:
            raise RuntimeError("Không đọc được khung hình từ USB Camera.")
        return encode_bgr_frame_jpeg(frame, max_dim=self.max_dim)

    def close(self) -> None:
        """Đóng kết nối phần cứng USB Camera."""
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def __enter__(self) -> "UsbCameraCapture":
        return self.open()

    def __exit__(self, *_args: object) -> None:
        self.close()
