"""Thiết bị Edge Camera Client gửi ảnh điểm danh lên Kafka và nhận kết quả trả về."""

import argparse
from collections.abc import Callable, Sequence
import io
from pathlib import Path
import time
import uuid

from confluent_kafka import Consumer, Producer
from PIL import Image, ImageDraw, ImageOps

from common.constants import (
    DEFAULT_KAFKA_BOOTSTRAP,
    TOPIC_RECEIVE_RESULT,
    TOPIC_SEND_IMAGE,
)
from edge.usb_camera import UsbCameraCapture

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png")


def generate_sample_frame(room_id: str, label: str = "") -> bytes:
    """Tạo ảnh JPEG mẫu kích thước 320x240 để phục vụ kiểm thử và demo không cần webcam."""
    image = Image.new("RGB", (320, 240), color=(30, 41, 59))
    draw = ImageDraw.Draw(image)
    draw.rectangle([(20, 20), (300, 220)], outline=(56, 189, 248), width=3)
    draw.ellipse([(115, 55), (205, 145)], outline=(248, 250, 252), width=2)
    draw.text((34, 165), f"ROOM: {room_id}", fill=(248, 250, 252))
    if label:
        draw.text((34, 188), f"HINT: {label}", fill=(148, 163, 184))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


def prepare_image_bytes(image_path: Path, max_dim: int = 800) -> bytes:
    """Đọc ảnh từ đĩa, xoay đúng chiều EXIF và thu nhỏ cạnh dài về max_dim trước khi gửi."""
    with Image.open(image_path) as raw_img:
        oriented = ImageOps.exif_transpose(raw_img).convert("RGB")
        if max_dim > 0 and max(oriented.size) > max_dim:
            oriented.thumbnail((max_dim, max_dim))
        buffer = io.BytesIO()
        oriented.save(buffer, format="JPEG", quality=90)
        return buffer.getvalue()


def _collect_target_images(target: Path) -> list[Path]:
    """Thu thập ảnh từ một tệp đơn hoặc thư mục sắp xếp theo tên."""
    if target.is_file():
        return [target]
    if target.is_dir():
        files = [p for p in target.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS]
        return sorted(files, key=lambda item: item.name.lower())
    return []


def resolve_image_paths(image_arg: str | None, images_arg: str = "") -> list[Path]:
    """Phân giải danh sách đường dẫn ảnh từ --image và --images."""
    resolved: list[Path] = []
    if image_arg:
        resolved.extend(_collect_target_images(Path(image_arg)))
    for token in _parse_csv_list(images_arg):
        resolved.extend(_collect_target_images(Path(token)))
    return resolved


def _decode_headers(raw_headers: list[tuple[str, bytes | str | None]] | None) -> dict[str, str]:
    """Giải mã Kafka headers thành từ điển chuỗi UTF-8."""
    result: dict[str, str] = {}
    if not raw_headers:
        return result
    for key, value in raw_headers:
        if value is None:
            continue
        result[key] = value.decode("utf-8", errors="replace") if isinstance(value, bytes) else str(value)
    return result


def _load_frame_bytes(
    image_path: Path | None,
    room_id: str,
    student_hint: str,
    max_dim: int = 800,
    camera: UsbCameraCapture | None = None,
) -> bytes:
    """Đọc khung hình từ USB Camera, tệp ảnh hoặc sinh khung mẫu JPEG."""
    if camera is not None:
        return camera.capture_jpeg()
    if image_path is not None and image_path.is_file():
        return prepare_image_bytes(image_path, max_dim=max_dim)
    return generate_sample_frame(room_id=room_id or "AUTO", label=student_hint)


def _wait_for_assignment(consumer: Consumer, timeout_sec: float = 10.0) -> None:
    """Chờ Kafka broker gán xong partition cho consumer trước khi gửi frame."""
    deadline = time.monotonic() + max(1.0, float(timeout_sec))
    while time.monotonic() < deadline:
        consumer.poll(timeout=0.3)
        if consumer.assignment():
            return


def _wait_for_result(
    consumer: Consumer,
    timeout_sec: float,
    expected_request_id: str = "",
) -> tuple[bytes, dict[str, str]]:
    """Chờ nhận ảnh đã đóng dấu và header kết quả khớp request_id từ receive_result."""
    deadline = time.monotonic() + max(1.0, float(timeout_sec))
    while time.monotonic() < deadline:
        msg = consumer.poll(timeout=0.5)
        if msg is None or msg.error():
            continue
        headers = _decode_headers(msg.headers())
        got_id = headers.get("request_id", "")
        if expected_request_id and got_id and got_id != expected_request_id:
            continue
        return (msg.value() or b""), headers
    raise TimeoutError(f"Không nhận được kết quả từ {TOPIC_RECEIVE_RESULT} sau {timeout_sec}s.")


def _parse_csv_list(raw: str) -> list[str]:
    """Tách chuỗi phân cách bởi dấu phẩy thành danh sách phần tử không rỗng."""
    return [item.strip() for item in raw.split(",") if item.strip()]


def _send_and_receive_once(
    producer: Producer,
    consumer: Consumer,
    room_id: str,
    student_hint: str,
    image_path: Path | None,
    out_image: Path,
    timeout_sec: float,
    max_dim: int = 800,
    camera: UsbCameraCapture | None = None,
) -> dict[str, str]:
    """Gửi một khung hình vào send_image, chờ nhận receive_result và đo RTT."""
    start_t = time.perf_counter()
    frame_bytes = _load_frame_bytes(image_path, room_id, student_hint, max_dim=max_dim, camera=camera)
    request_id = uuid.uuid4().hex[:12]
    headers = [("request_id", request_id.encode("utf-8"))]
    if room_id:
        headers.append(("room_id", room_id.encode("utf-8")))
    if student_hint:
        headers.append(("student_hint", student_hint.encode("utf-8")))
    producer.produce(TOPIC_SEND_IMAGE, value=frame_bytes, headers=headers)
    producer.flush(timeout=10)

    annotated_bytes, reply_headers = _wait_for_result(
        consumer, timeout_sec=timeout_sec, expected_request_id=request_id
    )
    rtt_ms = (time.perf_counter() - start_t) * 1000.0
    reply_headers["rtt_ms"] = f"{rtt_ms:.1f}"
    out_image.parent.mkdir(parents=True, exist_ok=True)
    out_image.write_bytes(annotated_bytes)
    print(
        f"[CLIENT] Room={reply_headers.get('room_id', room_id or 'NULL')} | "
        f"Student={reply_headers.get('student_name', 'Unknown')} | "
        f"Time={reply_headers.get('timestamp', '')} | "
        f"Status={reply_headers.get('status', '')} | "
        f"Stored={reply_headers.get('stored', '')} | RTT={rtt_ms:.1f}ms -> {out_image}"
    )
    return reply_headers


def _create_kafka_endpoints(bootstrap_servers: str) -> tuple[Consumer, Producer]:
    """Tạo cặp Kafka Consumer và Producer cho thiết bị Edge."""
    group_id = f"uit-lab06-camera-client-{uuid.uuid4().hex[:8]}"
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap_servers,
            "group.id": group_id,
            "auto.offset.reset": "latest",
        }
    )
    producer = Producer({"bootstrap.servers": bootstrap_servers, "message.max.bytes": 10485760})
    consumer.subscribe([TOPIC_RECEIVE_RESULT])
    return consumer, producer


def run_camera_client(
    bootstrap_servers: str,
    rooms: Sequence[str],
    students: Sequence[str],
    rounds: int = 1,
    interval_sec: float = 0.0,
    image_path: Path | None = None,
    image_paths: Sequence[Path] = (),
    out_image: Path = Path("exports/latest_result.jpg"),
    timeout_sec: float = 15.0,
    max_dim: int = 800,
    camera: UsbCameraCapture | None = None,
) -> list[dict[str, str]]:
    """Chạy chu kỳ gửi ảnh điểm danh từ file hoặc USB Camera và thu nhận kết quả."""
    active_paths = list(image_paths) or ([image_path] if image_path else [])
    consumer, producer = _create_kafka_endpoints(bootstrap_servers)
    results: list[dict[str, str]] = []
    try:
        _wait_for_assignment(consumer, timeout_sec=10.0)
        for idx in range(max(1, int(rounds))):
            room_id = rooms[idx % len(rooms)] if rooms else ""
            hint = students[idx % len(students)] if students else ""
            current_img = active_paths[idx % len(active_paths)] if active_paths else None
            reply = _send_and_receive_once(
                producer=producer,
                consumer=consumer,
                room_id=room_id,
                student_hint=hint,
                image_path=current_img,
                out_image=out_image,
                timeout_sec=timeout_sec,
                max_dim=max_dim,
                camera=camera,
            )
            results.append(reply)
            if interval_sec > 0 and idx + 1 < rounds:
                time.sleep(interval_sec)
    finally:
        consumer.close()
    return results


def run_interactive_camera_client(
    bootstrap_servers: str,
    rooms: Sequence[str],
    camera: UsbCameraCapture,
    out_image: Path = Path("exports/latest_result.jpg"),
    timeout_sec: float = 30.0,
    max_dim: int = 800,
    input_fn: Callable[[str], str] = input,
) -> list[dict[str, str]]:
    """Chế độ chụp tương tác qua PuTTY/SSH trên Raspberry Pi 4 (nhấn Enter để chụp)."""
    consumer, producer = _create_kafka_endpoints(bootstrap_servers)
    results: list[dict[str, str]] = []
    print("=== Raspberry Pi 4 Camera Kafka Client (CSI / USB - Tự phân phòng) ===")
    print("Nhấn [Enter] quét mặt tự phân phòng (hoặc nhập mã phòng) | Gõ 'q' để thoát.")
    try:
        _wait_for_assignment(consumer, timeout_sec=10.0)
        while True:
            cmd = input_fn(">> Nhấn [Enter] quét mặt tự phân phòng (hoặc nhập mã phòng / 'q' để thoát): ").strip()
            if cmd.lower() == "q":
                break
            room_id = cmd or (rooms[len(results) % len(rooms)] if rooms else "")
            reply = _send_and_receive_once(
                producer=producer,
                consumer=consumer,
                room_id=room_id,
                student_hint="",
                image_path=None,
                out_image=out_image,
                timeout_sec=timeout_sec,
                max_dim=max_dim,
                camera=camera,
            )
            results.append(reply)
    finally:
        consumer.close()
        camera.close()
    return results


def _build_parser() -> argparse.ArgumentParser:
    """Tạo bộ phân tích tham số dòng lệnh cho camera_client."""
    parser = argparse.ArgumentParser(description="Edge Camera Client gửi ảnh điểm danh qua Kafka")
    parser.add_argument("--bootstrap", default=DEFAULT_KAFKA_BOOTSTRAP, help="Kafka bootstrap server")
    parser.add_argument("--roster", default=None, help="Đường dẫn tệp roster.json")
    parser.add_argument("--rooms", default="", help="Danh sách mã phòng cách nhau bởi dấu phẩy")
    parser.add_argument("--students", default="", help="Danh sách gợi ý sinh viên cách nhau bởi dấu phẩy")
    parser.add_argument("--image", default=None, help="Đường dẫn tệp ảnh JPEG/PNG đầu vào")
    parser.add_argument("--images", default="", help="Danh sách ảnh hoặc thư mục ảnh cách nhau bởi dấu phẩy")
    parser.add_argument("--use-camera", action="store_true", help="Chụp trực tiếp từ Pi Camera CSI hoặc USB Camera")
    parser.add_argument("--camera-index", type=int, default=0, help="Chỉ số camera (0 cho CSI mặc định / /dev/video0)")
    parser.add_argument("--camera-backend", choices=("auto", "rpicam", "opencv"), default="auto", help="Backend thu hình camera (auto tự nhận diện CSI rpicam-still hoặc USB V4L2)")
    parser.add_argument("--camera-rotation", choices=(0, 90, 180, 270), type=int, default=0, help="Góc xoay ảnh camera theo chiều kim đồng hồ (0, 90, 180, 270)")
    parser.add_argument("--warmup-frames", type=int, default=5, help="Số frame đệm V4L2 xả bỏ trước khi chụp")
    parser.add_argument("--interactive", action="store_true", help="Chế độ nhấn Enter chụp gửi trên Pi 4")
    parser.add_argument("--max-dim", type=int, default=800, help="Giới hạn cạnh dài ảnh gửi đi (pixel)")
    parser.add_argument("--out-image", default="exports/latest_result.jpg", help="Tệp lưu ảnh kết quả")
    parser.add_argument("--rounds", type=int, default=0, help="Số lượt gửi ảnh (0 = tự khớp số ảnh)")
    parser.add_argument("--interval", type=float, default=0.0, help="Khoảng nghỉ giữa các lượt (giây)")
    parser.add_argument("--timeout", type=float, default=30.0, help="Thời gian chờ phản hồi (giây)")
    return parser


def main() -> None:
    """Điểm vào CLI cho Edge Camera Client."""
    args = _build_parser().parse_args()
    rooms = _parse_csv_list(args.rooms)
    out_path = Path(args.out_image)
    if args.use_camera:
        with UsbCameraCapture(
            args.camera_index,
            args.warmup_frames,
            args.max_dim,
            backend=args.camera_backend,
            rotation=args.camera_rotation,
        ) as cam:
            if args.interactive:
                run_interactive_camera_client(args.bootstrap, rooms, cam, out_path, args.timeout, args.max_dim)
                return
            rounds = args.rounds if args.rounds > 0 else 1
            run_camera_client(args.bootstrap, rooms, (), rounds, args.interval, out_image=out_path, timeout_sec=args.timeout, max_dim=args.max_dim, camera=cam)
            return
    students = _parse_csv_list(args.students)
    image_paths = resolve_image_paths(args.image, args.images)
    rounds = args.rounds if args.rounds > 0 else max(1, len(image_paths))
    run_camera_client(args.bootstrap, rooms, students, rounds, args.interval, image_paths=image_paths, out_image=out_path, timeout_sec=args.timeout, max_dim=args.max_dim)


if __name__ == "__main__":
    main()
