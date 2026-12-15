"""Thiết bị Edge Camera Client gửi ảnh điểm danh lên Kafka và nhận kết quả trả về."""

import argparse
from collections.abc import Sequence
import io
from pathlib import Path
import time
import uuid

from confluent_kafka import Consumer, Producer
from PIL import Image, ImageDraw

from common.constants import (
    DEFAULT_KAFKA_BOOTSTRAP,
    TOPIC_RECEIVE_RESULT,
    TOPIC_SEND_IMAGE,
)
from common.roster import load_roster


def generate_sample_frame(room_id: str, label: str = "") -> bytes:
    """Tạo ảnh JPEG mẫu kích thước 320x240 để phục vụ kiểm thử và demo không cần webcam."""
    image = Image.new("RGB", (320, 240), color=(30, 41, 59))
    draw = ImageDraw.Draw(image)
    draw.rectangle([(20, 20), (300, 220)], outline=(56, 189, 248), width=3)
    draw.ellipse([(115, 55), (205, 145)], outline=(248, 250, 252), width=2)
    caption = f"ROOM: {room_id}"
    draw.text((34, 165), caption, fill=(248, 250, 252))
    if label:
        draw.text((34, 188), f"HINT: {label}", fill=(148, 163, 184))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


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


def _load_frame_bytes(image_path: Path | None, room_id: str, student_hint: str) -> bytes:
    """Đọc ảnh từ tệp chỉ định hoặc tự sinh khung hình mẫu JPEG."""
    if image_path is not None and image_path.is_file():
        return image_path.read_bytes()
    return generate_sample_frame(room_id=room_id, label=student_hint)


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
) -> dict[str, str]:
    """Gửi một khung hình vào send_image, chờ nhận receive_result và lưu ảnh phản hồi."""
    frame_bytes = _load_frame_bytes(image_path, room_id, student_hint)
    request_id = uuid.uuid4().hex[:12]
    headers = [
        ("room_id", room_id.encode("utf-8")),
        ("request_id", request_id.encode("utf-8")),
    ]
    if student_hint:
        headers.append(("student_hint", student_hint.encode("utf-8")))
    producer.produce(TOPIC_SEND_IMAGE, value=frame_bytes, headers=headers)
    producer.flush(timeout=10)

    annotated_bytes, reply_headers = _wait_for_result(
        consumer,
        timeout_sec=timeout_sec,
        expected_request_id=request_id,
    )
    out_image.parent.mkdir(parents=True, exist_ok=True)
    out_image.write_bytes(annotated_bytes)
    print(
        f"[CLIENT] Room={reply_headers.get('room_id', room_id)} | "
        f"Student={reply_headers.get('student_name', 'Unknown')} | "
        f"Time={reply_headers.get('timestamp', '')} | "
        f"Status={reply_headers.get('status', '')} | "
        f"Stored={reply_headers.get('stored', '')} -> {out_image}"
    )
    return reply_headers


def run_camera_client(
    bootstrap_servers: str,
    rooms: Sequence[str],
    students: Sequence[str],
    rounds: int = 1,
    interval_sec: float = 0.0,
    image_path: Path | None = None,
    out_image: Path = Path("exports/latest_result.jpg"),
    timeout_sec: float = 15.0,
) -> list[dict[str, str]]:
    """Chạy chu kỳ gửi ảnh điểm danh theo danh sách phòng/sinh viên và thu nhận kết quả."""
    group_id = f"uit-lab06-camera-client-{uuid.uuid4().hex[:8]}"
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap_servers,
            "group.id": group_id,
            "auto.offset.reset": "latest",
        }
    )
    producer = Producer(
        {
            "bootstrap.servers": bootstrap_servers,
            "message.max.bytes": 10485760,
        }
    )
    consumer.subscribe([TOPIC_RECEIVE_RESULT])
    results: list[dict[str, str]] = []
    try:
        _wait_for_assignment(consumer, timeout_sec=10.0)
        for idx in range(max(1, int(rounds))):
            room_id = rooms[idx % len(rooms)]
            hint = students[idx % len(students)] if students else ""
            reply = _send_and_receive_once(
                producer=producer,
                consumer=consumer,
                room_id=room_id,
                student_hint=hint,
                image_path=image_path,
                out_image=out_image,
                timeout_sec=timeout_sec,
            )
            results.append(reply)
            if interval_sec > 0 and idx + 1 < rounds:
                time.sleep(interval_sec)
    finally:
        consumer.close()
    return results


def _build_parser() -> argparse.ArgumentParser:
    """Tạo bộ phân tích tham số dòng lệnh cho camera_client."""
    parser = argparse.ArgumentParser(description="Edge Camera Client gửi ảnh điểm danh qua Kafka")
    parser.add_argument("--bootstrap", default=DEFAULT_KAFKA_BOOTSTRAP, help="Kafka bootstrap server")
    parser.add_argument("--roster", default=None, help="Đường dẫn tệp roster.json")
    parser.add_argument("--rooms", default="", help="Danh sách mã phòng cách nhau bởi dấu phẩy")
    parser.add_argument("--students", default="", help="Danh sách gợi ý sinh viên cách nhau bởi dấu phẩy")
    parser.add_argument("--image", default=None, help="Đường dẫn tệp ảnh JPEG đầu vào")
    parser.add_argument("--out-image", default="exports/latest_result.jpg", help="Tệp lưu ảnh kết quả")
    parser.add_argument("--rounds", type=int, default=1, help="Số lượt gửi ảnh")
    parser.add_argument("--interval", type=float, default=0.0, help="Khoảng nghỉ giữa các lượt (giây)")
    parser.add_argument("--timeout", type=float, default=15.0, help="Thời gian chờ phản hồi (giây)")
    return parser


def main() -> None:
    """Điểm vào CLI cho Edge Camera Client."""
    args = _build_parser().parse_args()
    roster = load_roster(Path(args.roster)) if args.roster else load_roster()
    rooms = _parse_csv_list(args.rooms) or list(roster.room_ids())
    students = _parse_csv_list(args.students)
    run_camera_client(
        bootstrap_servers=args.bootstrap,
        rooms=rooms,
        students=students,
        rounds=args.rounds,
        interval_sec=args.interval,
        image_path=Path(args.image) if args.image else None,
        out_image=Path(args.out_image),
        timeout_sec=args.timeout,
    )


if __name__ == "__main__":
    main()
