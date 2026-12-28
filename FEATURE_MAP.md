# Bản Đồ Tính Năng & Bất Biến Hệ Thống (Feature Map & Invariants)

> AI Agent BẮT BUỘC đọc và cập nhật tài liệu này ở Bước 3 (Brainstorming), Bước 4 (Lập kế hoạch) và Bước 5 (Xác minh).

## 1. Kiến trúc Phân tầng & Ranh giới Thư mục (Profile: `python-iot-ai`)
- **`config/`**: Cấu hình danh sách Phòng học (`rooms`), Cổng cảnh báo chưa phân phòng (`unassigned_gate`), danh sách Sinh viên tiếng Việt có dấu (`students`), ánh xạ nhãn mô hình (`label_map`) và bảng tự phân phòng theo sinh viên (`student_rooms`) tại `config/roster.json`.
- **`common/`**: Hằng số hệ thống (Kafka topics, khóa Telemetry, `attendance_room`, `attendance_gate`, `UNASSIGNED_ROOM_ID="NULL"`, cửa sổ trượt mặc định `5 lần / 60s`) và trình đọc cấu hình `roster.py` kèm `resolve_student_label()` / `resolve_attendance_target()`.
- **`core/`**: Logic thuần túy chuẩn hóa `Timestamp (h:m:s d/m/y)`, cổng giới hạn tần suất cửa sổ trượt `AttendanceDeduplicator(cooldown_sec=60.0, max_attempts=5)`, gom bản ghi lưu trữ theo `(device_id, ts)`, lọc đa điều kiện, xuất CSV/Excel, mạng MTCNN (`mtcnn_nets.py`, `mtcnn_detect.py`) và bộ nhận diện (`MockRecognizer` mặc định + `FacenetRecognizer` hỗ trợ `warmup()` từ Lab 05). Cấm import từ `cloud/`, `dashboard/` hoặc `edge/`.
- **`dashboard/`**: Cấu hình Entity Alias động (`deviceType = attendance_room`), Dashboard JSON và Custom Widget Quản lý Lưu trữ Điểm danh (`dashboard/widgets/`) nhúng trực tiếp trong ThingsBoard CE.
- **`cloud/`**: Client REST/Telemetry gọi ThingsBoard CE, script `provision.py` khởi tạo thiết bị đa phòng + Widget + Dashboard idempotent, `recognition_server.py` xử lý luồng Kafka đẩy bản ghi vào ThingsBoard, `cleanup_records.py` dọn bản ghi ngoài danh sách và `export_cli.py` trích xuất báo cáo.
- **`edge/`**: Bộ kiểm tra kết nối `kafka_smoke.py` (topic `TEST`), trình thu hình `usb_camera.py` hỗ trợ đồng thời Pi Camera cáp dẹt CSI (`rpicam-still`) / USB Camera V4L2 kèm xoay ảnh (`--camera-rotation`) và thiết bị gửi/nhận ảnh điểm danh hai chiều `camera_client.py` (`send_image` ↔ `receive_result`). Cấm tuyệt đối `edge/` import từ `cloud/` hoặc `dashboard/`.

## 2. Luồng Nghiệp Vụ Sống Còn (Critical User / System Flows)
| Mã luồng | Tên luồng tính năng | Điểm vào (Entry Point) | Kết quả kỳ vọng & Tiêu chí Runtime Verification |
| :--- | :--- | :--- | :--- |
| `FLOW-01` | Hạ tầng Docker Zookeeper + Bitnami Kafka Dual-Listener + ThingsBoard CE | `docker/docker-compose.yml`, `scripts/start_lan_kafka.ps1` | Khởi chạy `zookeeper` (`2181`), `kafka` với 2 listener (`INTERNAL:29092` trên PC và `EXTERNAL:<IP_LAN>:9092` cho Raspberry Pi 4 qua Hotspot) và `thingsboard/tb-postgres:3.8.1` (`9090`, `1883`) ổn định. |
| `FLOW-02` | Đồng bộ danh sách Phòng học động & Cổng `Unassigned-Gate` lên ThingsBoard | `config/roster.json`, `cloud/provision.py` | Tự động tạo/cập nhật mọi Room Device (`type = attendance_room`) và cổng `Unassigned-Gate` (`type = attendance_gate`), gắn token cố định, nạp Custom Widget Bundle và Dashboard idempotent. |
| `FLOW-03` | Giao tiếp Pub/Sub Kafka hai chiều giữa Client và Server tự phân phòng | `edge/camera_client.py`, `edge/usb_camera.py`, `cloud/recognition_server.py` | Client chụp từ Pi Camera CSI (`rpicam-still`), USB Camera hoặc ảnh mà không cần nhập `room_id`; Server nhận diện (`mock` hoặc `facenet`), tự suy `room_id` từ `student_rooms` (nếu `Unknown` trả về `NULL`), đóng dấu nhãn UTF-8 trả về `receive_result`. |
| `FLOW-04` | Cửa sổ trượt 5 lần / 60s & Lưu trữ đồng bộ mốc `ts` | `core/attendance.py`, `cloud/recognition_server.py` | Cho phép lưu tối đa 5 lượt cùng `(room_id, student_name)` trong vòng 60 giây (phục vụ demo quay trực tiếp), chặn lượt thứ 6 trở đi cho đến khi qua cửa sổ; lưu cảnh báo `Unknown` với `room_id="NULL"` vào `Unassigned-Gate`, gửi gói Telemetry khóa cứng `ts` gồm 5 trường (`timestamp`, `room_id`, `student_name`, `confidence`, `status`). |
| `FLOW-05` | Custom Widget Bảng Lưu Trữ Điểm Danh trên ThingsBoard UI | `dashboard/widgets/attendance_storage_widget.js` | Widget 1 chỉ hiển thị 3 phòng thực (`attendance_room`); Widget 2 gom dữ liệu cả 2 alias (`attendance_room` + `attendance_gate`) theo `(deviceId, ts)` thành bảng 5 cột, loại `NULL` khỏi KPI Số phòng, lọc đa tiêu chí và xuất CSV/Excel UTF-8 không lỗi console. |
| `FLOW-06` | Trích xuất báo cáo lưu trữ CSV/Excel từ dòng lệnh | `cloud/export_cli.py`, `core/storage_records.py` | Truy vấn lịch sử điểm danh đa phòng và `Unassigned-Gate` (`room_id="NULL"`) từ ThingsBoard REST API, lọc và xuất tệp `.csv` / `.xlsx` chuẩn UTF-8. |

## 3. Các Bất Biến Kỹ Thuật (System Invariants - Không bao giờ được vi phạm)
1. **Zero Local Hardcode**: Không chứa đường dẫn tuyệt đối máy cá nhân (`C:\Users\...`) hoặc secret cứng bất hợp lệ trong mã nguồn.
2. **Local-Production Parity**: Toàn bộ thư viện Python import trực tiếp phải được khóa phiên bản trong `requirements.txt`.
3. **Zero Code Debt**: Không tệp mã nguồn nào > 350 dòng, không hàm nào > 50 dòng hoặc độ phức tạp Cyclomatic > 10; không để lại code cũ bị comment-out; không dùng `# noqa`, `# type: ignore`, `eslint-disable`.
4. **100% Thuần ThingsBoard UI**: Toàn bộ bảng trạng thái phòng và bảng lưu trữ/lọc/xuất báo cáo điểm danh vận hành trực tiếp bên trong ThingsBoard CE.
