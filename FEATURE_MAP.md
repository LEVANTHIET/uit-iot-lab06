# Bản Đồ Tính Năng & Bất Biến Hệ Thống (Feature Map & Invariants)

> AI Agent BẮT BUỘC đọc và cập nhật tài liệu này ở Bước 3 (Brainstorming), Bước 4 (Lập kế hoạch) và Bước 5 (Xác minh).

## 1. Kiến trúc Phân tầng & Ranh giới Thư mục (Profile: `python-iot-ai`)
- **`config/`**: Cấu hình danh sách Phòng học (`rooms`), danh sách Sinh viên tiếng Việt có dấu (`students`) và ánh xạ nhãn mô hình (`label_map`) tại `config/roster.json`.
- **`common/`**: Hằng số hệ thống (Kafka topics, khóa Telemetry, kiểu thiết bị `attendance_room`, Cooldown mặc định `30s`) và trình đọc cấu hình `roster.py` kèm `resolve_student_label()`.
- **`core/`**: Logic thuần túy chuẩn hóa `Timestamp (h:m:s d/m/y)`, cổng chống ghi trùng `AttendanceDeduplicator(cooldown_sec=30.0)`, gom bản ghi lưu trữ theo `(device_id, ts)`, lọc đa điều kiện, xuất CSV/Excel, mạng MTCNN (`mtcnn_nets.py`, `mtcnn_detect.py`) và bộ nhận diện (`MockRecognizer` mặc định + `FacenetRecognizer` suy luận FaceNet/SVM thật từ Lab 05). Cấm import từ `cloud/`, `dashboard/` hoặc `edge/`.
- **`dashboard/`**: Cấu hình Entity Alias động (`deviceType = attendance_room`), Dashboard JSON và Custom Widget Quản lý Lưu trữ Điểm danh (`dashboard/widgets/`) nhúng trực tiếp trong ThingsBoard CE.
- **`cloud/`**: Client REST/Telemetry gọi ThingsBoard CE, script `provision.py` khởi tạo thiết bị đa phòng + Widget + Dashboard idempotent, `recognition_server.py` xử lý luồng Kafka đẩy bản ghi vào ThingsBoard, `cleanup_records.py` dọn bản ghi ngoài danh sách và `export_cli.py` trích xuất báo cáo.
- **`edge/`**: Bộ kiểm tra kết nối `kafka_smoke.py` (topic `TEST`), trình thu hình `usb_camera.py` cho Raspberry Pi 4 / PC và thiết bị gửi/nhận ảnh điểm danh hai chiều `camera_client.py` (`send_image` ↔ `receive_result`). Cấm tuyệt đối `edge/` import từ `cloud/` hoặc `dashboard/`.

## 2. Luồng Nghiệp Vụ Sống Còn (Critical User / System Flows)
| Mã luồng | Tên luồng tính năng | Điểm vào (Entry Point) | Kết quả kỳ vọng & Tiêu chí Runtime Verification |
| :--- | :--- | :--- | :--- |
| `FLOW-01` | Hạ tầng Docker Zookeeper + Bitnami Kafka Dual-Listener + ThingsBoard CE | `docker/docker-compose.yml`, `scripts/start_lan_kafka.ps1` | Khởi chạy `zookeeper` (`2181`), `kafka` với 2 listener (`INTERNAL:29092` trên PC và `EXTERNAL:<IP_LAN>:9092` cho Raspberry Pi 4 qua Hotspot) và `thingsboard/tb-postgres:3.8.1` (`9090`, `1883`) ổn định. |
| `FLOW-02` | Đồng bộ danh sách Phòng học động lên ThingsBoard | `config/roster.json`, `cloud/provision.py` | Tự động tạo/cập nhật mọi Room Device với `type = attendance_room`, gắn token cố định, nạp Custom Widget Bundle và Dashboard idempotent. |
| `FLOW-03` | Giao tiếp Pub/Sub Kafka hai chiều giữa Client và Server | `edge/camera_client.py`, `edge/usb_camera.py`, `cloud/recognition_server.py` | Client thu hình USB Camera (`--use-camera`/`--interactive`) hoặc chuẩn hóa ảnh (`--image`/`--images`), gửi kèm `room_id` vào `send_image`; Server nhận diện (`mock` hoặc `facenet` MTCNN+SVM thật), đóng dấu nhãn UTF-8 lên ảnh trả về `receive_result`. |
| `FLOW-04` | Chống ghi trùng Cooldown 30s & Lưu trữ đồng bộ mốc `ts` | `core/attendance.py`, `cloud/recognition_server.py` | Chặn ghi trùng cùng `(room_id, student_name)` trong vòng 30 giây, vẫn lưu bản ghi `Unknown`, gửi gói Telemetry khóa cứng `ts` gồm 5 trường (`timestamp`, `room_id`, `student_name`, `confidence`, `status`). |
| `FLOW-05` | Custom Widget Bảng Lưu Trữ Điểm Danh trên ThingsBoard UI | `dashboard/widgets/attendance_storage_widget.js` | Gom dữ liệu theo `(deviceId, ts)` thành bảng 5 cột (`Timestamp h:m:s d/m/y`, `Room ID`, `Student Name`, `Confidence %`, `Status`), lọc theo Phòng/Sinh viên/Trạng thái, xuất CSV/Excel UTF-8 không lỗi console. |
| `FLOW-06` | Trích xuất báo cáo lưu trữ CSV/Excel từ dòng lệnh | `cloud/export_cli.py`, `core/storage_records.py` | Truy vấn lịch sử điểm danh đa phòng từ ThingsBoard REST API, lọc và xuất tệp `.csv` / `.xlsx` chuẩn UTF-8. |

## 3. Các Bất Biến Kỹ Thuật (System Invariants - Không bao giờ được vi phạm)
1. **Zero Local Hardcode**: Không chứa đường dẫn tuyệt đối máy cá nhân (`C:\Users\...`) hoặc secret cứng bất hợp lệ trong mã nguồn.
2. **Local-Production Parity**: Toàn bộ thư viện Python import trực tiếp phải được khóa phiên bản trong `requirements.txt`.
3. **Zero Code Debt**: Không tệp mã nguồn nào > 350 dòng, không hàm nào > 50 dòng hoặc độ phức tạp Cyclomatic > 10; không để lại code cũ bị comment-out; không dùng `# noqa`, `# type: ignore`, `eslint-disable`.
4. **100% Thuần ThingsBoard UI**: Toàn bộ bảng trạng thái phòng và bảng lưu trữ/lọc/xuất báo cáo điểm danh vận hành trực tiếp bên trong ThingsBoard CE.
