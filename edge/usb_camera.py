"""Module thu hình từ Pi Camera CSI (rpicam-still) hoặc USB Camera V4L2 trên Raspberry Pi 4 / PC."""

from collections.abc import Callable, Sequence
import io
import shutil
import subprocess
from typing import Any

from PIL import Image

VALID_BACKENDS = ("auto", "rpicam", "opencv")
VALID_ROTATIONS = (0, 90, 180, 270)
RPICAM_BINARIES = ("rpicam-still", "libcamera-still")
_ROTATION_TRANSPOSE = {
    90: Image.Transpose.ROTATE_270,
    180: Image.Transpose.ROTATE_180,
    270: Image.Transpose.ROTATE_90,
}

RpicamRunner = Callable[[Sequence[str]], subprocess.CompletedProcess[bytes]]


def _transpose_for_rotation(img: Image.Image, rotation: int) -> Image.Image:
    """Xoay ảnh theo chiều kim đồng hồ với góc hợp lệ (0, 90, 180, 270)."""
    if rotation not in VALID_ROTATIONS:
        raise ValueError(f"Góc xoay camera không hợp lệ: {rotation}. Chỉ hỗ trợ {VALID_ROTATIONS}.")
    transpose_op = _ROTATION_TRANSPOSE.get(rotation)
    return img.transpose(transpose_op) if transpose_op is not None else img


def rotate_jpeg_bytes(
    jpeg_bytes: bytes,
    rotation: int = 0,
    max_dim: int = 800,
    quality: int = 90,
) -> bytes:
    """Xác thực, xoay theo chiều kim đồng hồ và thu nhỏ dữ liệu ảnh JPEG."""
    if not jpeg_bytes:
        raise ValueError("Dữ liệu ảnh JPEG từ camera rỗng.")
    if rotation not in VALID_ROTATIONS:
        raise ValueError(f"Góc xoay camera không hợp lệ: {rotation}. Chỉ hỗ trợ {VALID_ROTATIONS}.")
    with Image.open(io.BytesIO(jpeg_bytes)) as raw_img:
        needs_resize = max_dim > 0 and max(raw_img.size) > max_dim
        if rotation == 0 and not needs_resize and raw_img.format == "JPEG":
            raw_img.load()
            return jpeg_bytes
        img = _transpose_for_rotation(raw_img.convert("RGB"), rotation)
        if needs_resize:
            img.thumbnail((max_dim, max_dim))
        buffer = io.BytesIO()
        img.save(buffer, format="JPEG", quality=quality)
        return buffer.getvalue()


def encode_bgr_frame_jpeg(
    frame_bgr: Any,
    max_dim: int = 800,
    quality: int = 90,
    rotation: int = 0,
) -> bytes:
    """Chuyển khung hình BGR sang RGB, xoay nếu cần, thu nhỏ và nén thành JPEG bytes."""
    if frame_bgr is None or getattr(frame_bgr, "size", 0) == 0:
        raise ValueError("Khung hình đầu vào từ USB Camera rỗng hoặc không hợp lệ.")
    rgb_arr = frame_bgr[:, :, ::-1]
    img = _transpose_for_rotation(Image.fromarray(rgb_arr, mode="RGB"), rotation)
    if max_dim > 0 and max(img.size) > max_dim:
        img.thumbnail((max_dim, max_dim))
    buffer = io.BytesIO()
    img.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def _default_v4l2_factory(camera_index: int) -> Any:
    """Import OpenCV theo yêu cầu để Raspberry Pi 4 không cần cài opencv khi dùng CSI."""
    import cv2

    return cv2.VideoCapture(camera_index)


def _find_rpicam_binary() -> str | None:
    """Tìm công cụ chụp ảnh CSI (rpicam-still / libcamera-still) trong PATH."""
    for name in RPICAM_BINARIES:
        found = shutil.which(name)
        if found:
            return found
    return None


def _default_rpicam_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess[bytes]:
    """Thực thi lệnh rpicam-still / libcamera-still trả JPEG về stdout."""
    return subprocess.run(list(cmd), capture_output=True, timeout=15, check=False)


def _probe_csi_camera(binary: str, runner: RpicamRunner) -> bool:
    """Kiểm tra có cảm biến Pi Camera CSI đang kết nối hay không."""
    try:
        proc = runner([binary, "--list-cameras"])
    except (OSError, subprocess.SubprocessError):
        return False
    combined = (proc.stdout + proc.stderr).decode("utf-8", errors="replace").lower()
    if proc.returncode != 0:
        return False
    return "available cameras" in combined and "no cameras available" not in combined


class UsbCameraCapture:
    """Trình đọc camera thống nhất cho Pi Camera CSI (rpicam-still) và USB Camera V4L2."""

    def __init__(
        self,
        camera_index: int = 0,
        warmup_frames: int = 5,
        max_dim: int = 800,
        capture_factory: Callable[[int], Any] | None = None,
        backend: str = "auto",
        rotation: int = 0,
        rpicam_runner: RpicamRunner | None = None,
    ) -> None:
        if backend not in VALID_BACKENDS:
            raise ValueError(f"Backend camera không hợp lệ: {backend}. Chỉ hỗ trợ {VALID_BACKENDS}.")
        if rotation not in VALID_ROTATIONS:
            raise ValueError(f"Góc xoay camera không hợp lệ: {rotation}. Chỉ hỗ trợ {VALID_ROTATIONS}.")
        self.camera_index = int(camera_index)
        self.warmup_frames = max(0, int(warmup_frames))
        self.max_dim = int(max_dim)
        self.backend = backend
        self.rotation = int(rotation)
        self._capture_factory = capture_factory
        self._rpicam_runner = rpicam_runner
        self._active_backend: str | None = None
        self._rpicam_bin: str | None = None
        self._cap: Any = None

    def _choose_rpicam_backend(self) -> str | None:
        """Thử chọn backend rpicam cho chế độ 'rpicam' hoặc 'auto'."""
        binary = _find_rpicam_binary()
        if binary is None and self._rpicam_runner is not None:
            binary = RPICAM_BINARIES[0]
        runner = self._rpicam_runner or _default_rpicam_runner
        if self.backend == "rpicam":
            if binary is None:
                raise RuntimeError("Không tìm thấy lệnh rpicam-still hoặc libcamera-still trên thiết bị.")
            if self._rpicam_runner is None and not _probe_csi_camera(binary, runner):
                raise RuntimeError("Không phát hiện cảm biến Pi Camera CSI qua rpicam-still --list-cameras.")
            self._rpicam_bin = binary
            return "rpicam"
        if binary is not None and _probe_csi_camera(binary, runner):
            self._rpicam_bin = binary
            return "rpicam"
        return None

    def _select_backend(self) -> str:
        """Xác định backend thực tế (rpicam / opencv) theo cấu hình và phần cứng hiện có."""
        if self.backend == "opencv":
            return "opencv"
        if self.backend == "auto" and self._capture_factory is not None and self._rpicam_runner is None:
            return "opencv"
        return self._choose_rpicam_backend() or "opencv"

    def open(self) -> "UsbCameraCapture":
        """Khởi tạo backend camera phù hợp (CSI rpicam-still hoặc USB V4L2)."""
        if self._active_backend is not None:
            return self
        chosen = self._select_backend()
        if chosen == "rpicam":
            self._active_backend = "rpicam"
            return self
        factory = self._capture_factory or _default_v4l2_factory
        cap = factory(self.camera_index)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"Không mở được USB Camera tại index={self.camera_index}.")
        self._cap = cap
        self._active_backend = "opencv"
        return self

    def _capture_rpicam_jpeg(self) -> bytes:
        """Chụp trực tiếp một khung JPEG từ cảm biến CSI qua rpicam-still."""
        width = self.max_dim if self.max_dim > 0 else 800
        height = max(240, (width * 3) // 4)
        cmd = [
            self._rpicam_bin or RPICAM_BINARIES[0],
            "-n",
            "-t",
            "350",
            "--camera",
            str(self.camera_index),
            "--width",
            str(width),
            "--height",
            str(height),
            "-q",
            "90",
            "-o",
            "-",
        ]
        runner = self._rpicam_runner or _default_rpicam_runner
        proc = runner(cmd)
        if proc.returncode != 0 or not proc.stdout:
            err_text = proc.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Lỗi chụp ảnh CSI bằng {cmd[0]} (mã {proc.returncode}): {err_text}")
        return rotate_jpeg_bytes(proc.stdout, rotation=self.rotation, max_dim=self.max_dim)

    def capture_jpeg(self) -> bytes:
        """Chụp một khung hình JPEG từ backend camera đang hoạt động."""
        if self._active_backend is None:
            self.open()
        if self._active_backend == "rpicam":
            return self._capture_rpicam_jpeg()
        for _ in range(self.warmup_frames):
            self._cap.read()
        ok, frame = self._cap.read()
        if not ok or frame is None:
            raise RuntimeError("Không đọc được khung hình từ USB Camera.")
        return encode_bgr_frame_jpeg(frame, max_dim=self.max_dim, rotation=self.rotation)

    def close(self) -> None:
        """Giải phóng kết nối phần cứng camera nếu đang mở."""
        if self._cap is not None:
            self._cap.release()
            self._cap = None
        self._active_backend = None

    def __enter__(self) -> "UsbCameraCapture":
        return self.open()

    def __exit__(self, *_args: object) -> None:
        self.close()
