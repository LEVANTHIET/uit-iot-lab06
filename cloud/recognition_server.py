"""Kafka Server nhận ảnh điểm danh, nhận diện khuôn mặt, đóng dấu và đẩy lên ThingsBoard."""

import argparse
from pathlib import Path
import time
from typing import Any

from confluent_kafka import Consumer, Producer

from cloud.tb_client import ThingsBoardClient
from common.constants import (
    AttendanceEvent,
    DEFAULT_KAFKA_BOOTSTRAP,
    DEFAULT_TB_URL,
    RoomSpec,
    TOPIC_RECEIVE_RESULT,
    TOPIC_SEND_IMAGE,
)
from common.roster import RosterConfig, load_roster
from core.attendance import (
    AttendanceDeduplicator,
    build_tb_telemetry_payload,
    create_attendance_event,
)
from core.recognizer import FacenetRecognizer, MockRecognizer, annotate_image


def _decode_kafka_headers(raw_headers: list[tuple[str, bytes | str | None]] | None) -> dict[str, str]:
    """Chuyển danh sách Kafka headers sang dict chuỗi UTF-8."""
    decoded: dict[str, str] = {}
    if not raw_headers:
        return decoded
    for key, value in raw_headers:
        if value is None:
            continue
        decoded[key] = value.decode("utf-8", errors="replace") if isinstance(value, bytes) else str(value)
    return decoded


class AttendanceProcessor:
    """Bộ xử lý nghiệp vụ nhận diện, chống ghi trùng và đẩy Telemetry ThingsBoard."""

    def __init__(
        self,
        roster: RosterConfig,
        recognizer: Any,
        tb_client: ThingsBoardClient | None,
        cooldown_sec: float | None = None,
        max_attempts: int | None = None,
    ) -> None:
        self.roster = roster
        self.recognizer = recognizer
        self.tb_client = tb_client
        effective_cooldown = (
            float(roster.default_cooldown_sec) if cooldown_sec is None else float(cooldown_sec)
        )
        effective_max = (
            int(roster.max_attempts_per_window) if max_attempts is None else int(max_attempts)
        )
        self.deduplicator = AttendanceDeduplicator(
            cooldown_sec=effective_cooldown,
            max_attempts=effective_max,
        )

    def _push_to_thingsboard(self, room: RoomSpec, event: AttendanceEvent) -> None:
        """Gửi telemetry điểm danh và cập nhật client attributes cho phòng học."""
        if self.tb_client is None:
            return
        payload = build_tb_telemetry_payload(event)
        self.tb_client.send_telemetry(room.access_token, payload)
        self.tb_client.send_client_attributes(
            room.access_token,
            {
                "building": room.building,
                "last_student": event.student_name,
                "last_timestamp": event.timestamp,
            },
        )

    def process_message(
        self,
        image_bytes: bytes,
        headers: dict[str, str] | None = None,
        ts_ms: int | None = None,
    ) -> dict[str, Any]:
        """Xử lý một khung hình đầu vào, tự suy phòng từ khuôn mặt và đẩy lên ThingsBoard."""
        hdrs = headers or {}
        student_hint = hdrs.get("student_hint")
        rec = self.recognizer.recognize(image_bytes, student_hint=student_hint)
        target_device, effective_room_id = self.roster.resolve_attendance_target(
            rec.student_name,
            explicit_room_id=hdrs.get("room_id"),
        )
        event = create_attendance_event(
            room_id=effective_room_id,
            student_name=rec.student_name,
            confidence=rec.confidence,
            ts_ms=ts_ms,
        )
        label = f"{event.room_id} | {event.student_name} | {event.timestamp}"
        annotated_bytes = annotate_image(image_bytes, label)
        stored = self.deduplicator.should_store(event.room_id, event.student_name, event.ts_ms)
        if stored:
            self._push_to_thingsboard(target_device, event)
        reply_headers = {
            "room_id": event.room_id,
            "student_name": event.student_name,
            "timestamp": event.timestamp,
            "status": event.status,
            "confidence": f"{event.confidence:.4f}",
            "stored": "true" if stored else "false",
        }
        if hdrs.get("request_id"):
            reply_headers["request_id"] = hdrs["request_id"]
        return {
            "event": event,
            "stored": stored,
            "annotated_image": annotated_bytes,
            "reply_headers": reply_headers,
        }


def _create_recognizer(args: argparse.Namespace, roster: RosterConfig) -> Any:
    """Khởi tạo bộ nhận diện theo chế độ mock hoặc facenet."""
    if args.mode == "facenet":
        recognizer = FacenetRecognizer(
            model_pb_path=Path(args.model_pb),
            classifier_pkl_path=Path(args.classifier_pkl),
            align_dir=Path(args.align_dir),
            label_map=roster.label_map_dict(),
        )
        print("[SERVER] Đang nạp sẵn mô hình FaceNet + MTCNN...", flush=True)
        recognizer.warmup()
        return recognizer
    return MockRecognizer(roster.students)


def _handle_kafka_record(
    processor: AttendanceProcessor,
    producer: Producer,
    msg: Any,
) -> None:
    """Xử lý một bản tin từ Kafka và gửi ảnh đã đóng dấu về topic receive_result."""
    headers = _decode_kafka_headers(msg.headers())
    outcome = processor.process_message(msg.value() or b"", headers=headers)
    event: AttendanceEvent = outcome["event"]
    reply_headers = [(k, v.encode("utf-8")) for k, v in outcome["reply_headers"].items()]
    producer.produce(
        TOPIC_RECEIVE_RESULT,
        value=outcome["annotated_image"],
        headers=reply_headers,
    )
    producer.flush(timeout=10)
    print(
        f"[SERVER] {event.room_id} | {event.student_name} ({event.confidence:.2f}) | "
        f"{event.timestamp} | stored={outcome['stored']}"
    )


def _wait_for_assignment(consumer: Consumer, timeout_sec: float = 10.0) -> None:
    """Chờ Kafka broker gán partition cho consumer trước khi bắt đầu nhận frame."""
    deadline = time.monotonic() + max(1.0, float(timeout_sec))
    while time.monotonic() < deadline:
        consumer.poll(timeout=0.3)
        if consumer.assignment():
            return


def run_kafka_server(
    bootstrap_servers: str,
    processor: AttendanceProcessor,
    max_messages: int = 0,
    group_id: str = "uit-lab06-recognition-server",
) -> int:
    """Lắng nghe topic send_image, xử lý điểm danh và phản hồi vào topic receive_result."""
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
    consumer.subscribe([TOPIC_SEND_IMAGE])
    processed = 0
    try:
        _wait_for_assignment(consumer, timeout_sec=10.0)
        print("[SERVER] Đã sẵn sàng lắng nghe topic send_image", flush=True)
        while max_messages <= 0 or processed < max_messages:
            msg = consumer.poll(timeout=1.0)
            if msg is None or msg.error():
                continue
            _handle_kafka_record(processor, producer, msg)
            processed += 1
    finally:
        consumer.close()
    return processed


def _build_parser() -> argparse.ArgumentParser:
    """Tạo bộ phân tích tham số dòng lệnh cho recognition_server."""
    parser = argparse.ArgumentParser(description="Kafka Recognition Server cho UIT IoT Lab 06")
    parser.add_argument("--bootstrap", default=DEFAULT_KAFKA_BOOTSTRAP, help="Kafka bootstrap server")
    parser.add_argument("--tb-url", default=DEFAULT_TB_URL, help="Địa chỉ ThingsBoard CE")
    parser.add_argument("--roster", default=None, help="Đường dẫn tệp roster.json")
    parser.add_argument("--cooldown", type=float, default=None, help="Cửa sổ thời gian giới hạn lưu điểm danh (giây, mặc định 60s)")
    parser.add_argument("--max-attempts", type=int, default=None, help="Số lần lưu tối đa mỗi người trong cửa sổ thời gian (mặc định 5)")
    parser.add_argument("--mode", choices=("mock", "facenet"), default="mock", help="Chế độ nhận diện")
    parser.add_argument("--max-messages", type=int, default=0, help="Số bản tin tối đa (0 = vô hạn)")
    parser.add_argument("--model-pb", default="models/20180402-114759.pb", help="Tệp FaceNet .pb")
    parser.add_argument("--classifier-pkl", default="models/facemodel.pkl", help="Tệp SVM .pkl")
    parser.add_argument("--align-dir", default="models/align", help="Thư mục align MTCNN")
    return parser


def main() -> None:
    """Điểm vào CLI khởi chạy Kafka Recognition Server."""
    args = _build_parser().parse_args()
    roster = load_roster(Path(args.roster)) if args.roster else load_roster()
    recognizer = _create_recognizer(args, roster)
    tb_client = ThingsBoardClient(base_url=args.tb_url)
    processor = AttendanceProcessor(
        roster=roster,
        recognizer=recognizer,
        tb_client=tb_client,
        cooldown_sec=args.cooldown,
        max_attempts=args.max_attempts,
    )
    run_kafka_server(
        bootstrap_servers=args.bootstrap,
        processor=processor,
        max_messages=args.max_messages,
    )


if __name__ == "__main__":
    main()
