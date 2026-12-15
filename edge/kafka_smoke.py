"""Kiểm tra nhanh kết nối Pub/Sub Kafka trên topic TEST bằng confluent-kafka."""

import argparse
import json
import time
from typing import Any
import uuid

from confluent_kafka import Consumer, Producer

from common.constants import DEFAULT_KAFKA_BOOTSTRAP, TOPIC_TEST

DEFAULT_SMOKE_PAYLOAD: dict[str, str] = {
    "ping": "uit-lab06",
    "student": "Lê Văn Thiết",
}


def run_smoke_test(
    bootstrap_servers: str = DEFAULT_KAFKA_BOOTSTRAP,
    timeout_sec: float = 15.0,
) -> dict[str, Any]:
    """Gửi một bản tin JSON vào topic TEST và chờ nhận lại để xác nhận Kafka hoạt động."""
    group_id = f"uit-lab06-smoke-{uuid.uuid4().hex[:8]}"
    consumer = Consumer(
        {
            "bootstrap.servers": bootstrap_servers,
            "group.id": group_id,
            "auto.offset.reset": "earliest",
        }
    )
    producer = Producer({"bootstrap.servers": bootstrap_servers})
    consumer.subscribe([TOPIC_TEST])
    try:
        consumer.poll(timeout=1.0)
        raw_payload = json.dumps(DEFAULT_SMOKE_PAYLOAD, ensure_ascii=False).encode("utf-8")
        producer.produce(TOPIC_TEST, value=raw_payload)
        producer.flush(timeout=10)
        deadline = time.monotonic() + max(1.0, float(timeout_sec))
        while time.monotonic() < deadline:
            msg = consumer.poll(timeout=1.0)
            if msg is None or msg.error():
                continue
            return dict(json.loads((msg.value() or b"{}").decode("utf-8")))
        raise TimeoutError(f"Không nhận được phản hồi từ topic {TOPIC_TEST} sau {timeout_sec}s.")
    finally:
        consumer.close()


def _build_parser() -> argparse.ArgumentParser:
    """Tạo bộ phân tích tham số dòng lệnh cho kafka_smoke."""
    parser = argparse.ArgumentParser(description="Kiểm tra nhanh Kafka topic TEST")
    parser.add_argument("--bootstrap", default=DEFAULT_KAFKA_BOOTSTRAP, help="Kafka bootstrap server")
    parser.add_argument("--timeout", type=float, default=15.0, help="Thời gian chờ nhận (giây)")
    return parser


def main() -> None:
    """Điểm vào CLI cho kiểm tra nhanh kết nối Kafka."""
    args = _build_parser().parse_args()
    received = run_smoke_test(bootstrap_servers=args.bootstrap, timeout_sec=args.timeout)
    print(f"[SMOKE PASS] Nhận được từ topic {TOPIC_TEST}: {json.dumps(received, ensure_ascii=False)}")


if __name__ == "__main__":
    main()
