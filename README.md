# UIT IoT Lab 06 — Nền Tảng Lưu Trữ & Quản Lý Điểm Danh IoT (ThingsBoard CE + Apache Kafka)

Dự án thực hành môn **Công nghệ Internet of Things Hiện đại (UIT — Lab 06)** tích hợp luồng truyền nhận dữ liệu hai chiều qua **Apache Kafka** (kèm **Zookeeper**) với nền tảng lưu trữ và quản trị dữ liệu tùy biến trên **ThingsBoard Community Edition 3.8.1**.

---

## 1. Kiến trúc hệ thống

- **Tầng Thiết bị (`edge/`)**:
  - `edge/kafka_smoke.py`: Kiểm tra nhanh gửi/nhận bản tin JSON trên topic `TEST`.
  - `edge/camera_client.py`: Đóng vai trò **Kafka Producer** gửi khung hình điểm danh kèm `room_id` vào topic `send_image`, đồng thời là **Kafka Consumer** đọc kết quả phản hồi đã đóng dấu từ topic `receive_result` và xuất ra màn hình/tệp ảnh.
- **Tầng Truyền thông (`docker/docker-compose.yml`)**:
  - `zookeeper` (`bitnamilegacy/zookeeper:3.9.3-debian-12-r22`, cổng `2181`) và `kafka` (`bitnamilegacy/kafka:3.3.2`, cổng `9092`, giữ nguyên đường dẫn `/opt/bitnami/kafka/bin/kafka-topics.sh` theo tài liệu Lab 06).
- **Tầng Xử lý & Lõi Nghiệp vụ (`cloud/` + `core/`)**:
  - `cloud/recognition_server.py`: Nhận ảnh từ `send_image`, chạy nhận diện (`mock` nhẹ mặc định hoặc adapter `facenet` tùy chọn cho mô hình Lab 05), đóng dấu `Room ID | Student Name | Timestamp` gửi về `receive_result`.
  - `core/attendance.py`: Chuẩn hóa `Timestamp` đúng định dạng `HH:MM:SS DD/MM/YYYY` (`h:m:s d/m/y`), cổng giới hạn tần suất cửa sổ trượt mặc định **5 lần / 60 giây** theo khóa `(room_id, student_name)` (giữ lại cả nhật ký `Unknown` để đối soát ra vào) và đóng gói Telemetry khóa cứng cùng mốc `ts`.
- **Nền tảng Lưu trữ IoT (`ThingsBoard CE 3.8.1` — `dashboard/` + `cloud/provision.py`)**:
  - Mỗi Phòng học trong `config/roster.json` được đồng bộ thành một Device độc lập có `type = "attendance_room"` (mặc định: `Room-C101`, `Room-C102`, `Room-E301`).
  - **Entity Alias Động (`deviceType = attendance_room`)**: Tự động nhận diện mọi phòng mới trên Dashboard mà không cần cấu hình lại Widget.
  - **Custom Widget Quản Lý & Lưu Trữ Điểm Danh**: Gom 5 khóa Telemetry (`timestamp`, `room_id`, `student_name`, `confidence`, `status`) theo phiên `(deviceId, ts)` thành bảng dữ liệu chuẩn kèm 4 thẻ KPI, lọc đa điều kiện (Phòng, Sinh viên, Trạng thái, Từ khóa) và tải xuống **CSV / Excel (`.xls`)** chuẩn UTF-8.

---

## 2. Cấu trúc thư mục

- `config/roster.json`: Danh sách Phòng học, Cổng cảnh báo `Unassigned-Gate`, Sinh viên tiếng Việt có dấu, `label_map` ánh xạ nhãn AI và `student_rooms` tự phân phòng theo khuôn mặt.
- `common/`: Hằng số topic Kafka, khóa Telemetry và bộ nạp kiểm tra `roster.py`.
- `core/`: Chuẩn hóa thời gian, cửa sổ trượt 5 lần / 60s, gom bản ghi lưu trữ, lọc/xuất CSV & Excel (`.xlsx`), MTCNN (`mtcnn_nets.py`, `mtcnn_detect.py`) và engine nhận diện (`MockRecognizer` + `FacenetRecognizer` hỗ trợ `warmup()`).
- `scripts/`: Trình kiểm định `agy-verify.ps1`, `setup_lab5_assets.py` (trích xuất model/ảnh Lab 05) và `start_lan_kafka.ps1` (tự nhận diện IP Wi-Fi/Hotspot cho Kafka Dual-Listener).
- `dashboard/`: Custom Widget (`HTML/CSS/JS`) và bộ đóng gói Widget Bundle + Dashboard JSON cho ThingsBoard CE.
- `cloud/`: REST/Telemetry Client gọi ThingsBoard, `provision.py` khởi tạo tự động, `recognition_server.py`, `cleanup_records.py` (dọn bản ghi ngoài danh sách) và `export_cli.py`.
- `edge/`: Trình kiểm tra Kafka `kafka_smoke.py`, thu hình Pi Camera CSI (`rpicam-still`) / USB Camera V4L2 `usb_camera.py`, thiết bị `camera_client.py` và danh sách gói gọn nhẹ cho Raspberry Pi `requirements-pi.txt`.
- `tests/`: Bộ kiểm thử đơn vị và Property-based Testing (`unittest` + `hypothesis`).

---

## 3. Hướng dẫn vận hành & Live Demo nhanh

### Bước 1: Cài đặt thư viện Python
```powershell
python -m pip install -r requirements.txt
```

### Bước 2: Khởi chạy hạ tầng Docker (Zookeeper + Kafka + ThingsBoard CE)
```powershell
docker compose -f docker/docker-compose.yml up -d
```

Kiểm tra danh sách Topic trực tiếp trong container Kafka (tương ứng Bước 5–6 tài liệu Lab 06):
```powershell
docker exec kafka /opt/bitnami/kafka/bin/kafka-topics.sh --list --bootstrap-server 127.0.0.1:9092
```

Kiểm tra gửi/nhận JSON trên topic `TEST` (Bước 7 tài liệu Lab 06):
```powershell
python -m edge.kafka_smoke --bootstrap 127.0.0.1:9092
```

### Bước 3: Tự động khởi tạo Phòng học, Custom Widget & Dashboard trên ThingsBoard
```powershell
python -m cloud.provision --url http://localhost:9090 --wait
```
- Truy cập giao diện ThingsBoard tại `http://localhost:9090`
- Tài khoản mặc định: `tenant@thingsboard.org` / mật khẩu: `tenant`
- Mở Dashboard: **`UIT Lab 06 - Nền Tảng Lưu Trữ & Quản Lý Điểm Danh IoT`**

### Bước 4: Chạy luồng Điểm danh Hai chiều qua Kafka & Lưu trữ ThingsBoard
Mở Terminal 1 chạy Server nhận diện & đẩy lưu trữ (mặc định **5 lần / 60 giây**, có thể chỉnh nhanh qua `--cooldown` và `--max-attempts`):
```powershell
python -m cloud.recognition_server --bootstrap 127.0.0.1:9092 --tb-url http://localhost:9090 --cooldown 60 --max-attempts 5
```

Mở Terminal 2 chạy Client gửi ảnh đa phòng và nhận kết quả trả về:
```powershell
python -m edge.camera_client --bootstrap 127.0.0.1:9092 --rounds 6 --interval 1.0 --out-image exports/latest_result.jpg
```

### Bước 5: Trích xuất báo cáo CSV / Excel (`.xlsx`) từ CLI
```powershell
python -m cloud.export_cli --url http://localhost:9090 --csv exports/attendance.csv --xlsx exports/attendance.xlsx
```

---

## 4. Tùy chỉnh thêm/bớt Phòng học & Sinh viên

1. Mở tệp `config/roster.json`, thêm hoặc chỉnh sửa đối tượng trong mảng `"rooms"` (đảm bảo `room_id` và `access_token` là duy nhất) hoặc cập nhật danh sách `"students"`.
2. Chạy lại lệnh đồng bộ idempotent:
   ```powershell
   python -m cloud.provision --url http://localhost:9090
   ```
3. Nhờ Entity Alias lọc động theo `deviceType = "attendance_room"`, phòng học mới sẽ tự động xuất hiện ngay trên bảng trạng thái phòng và Custom Widget lưu trữ điểm danh.

---

## 5. Vận hành với mô hình FaceNet + MTCNN + SVM thực tế (Lab 05)

Dự án đã tích hợp sẵn toàn bộ các thư viện AI trong `requirements.txt` (`tensorflow==2.22.0`, `scikit-learn==1.9.1`, `opencv-python==5.1.0.95`, `numpy==2.4.6`) cùng pipeline MTCNN (`det1..3.npy`) + FaceNet (`20180402-114759.pb`) + SVM (`facemodel.pkl`) và ánh xạ nhãn sang tên tiếng Việt có dấu (`Hồ Hoàng Tiến`, `Lê Văn Thiết`, `Nguyễn Võ Minh Trí`).

1. **Trích xuất mô hình & ảnh mẫu 3 thành viên từ gói báo cáo Lab 05** (tệp `.pb`, `.pkl`, `.npy` và thư mục `samples/` được `.gitignore` tự động bỏ qua):
   ```powershell
   python -m scripts.setup_lab5_assets --zip "đường/dẫn/tới/TH1.05-Lab5_Report.zip"
   ```
2. **Khởi chạy Server nhận diện chế độ `facenet`** (Terminal 1):
   ```powershell
   python -m cloud.recognition_server --bootstrap 127.0.0.1:9092 --tb-url http://localhost:9090 --mode facenet --cooldown 60 --max-attempts 5
   ```
3. **Gửi ảnh thật đa phòng (tự suy `Room ID` từ khuôn mặt, không cần `--rooms`)** (Terminal 2):
   ```powershell
   python -m edge.camera_client --bootstrap 127.0.0.1:9092 --images samples/faces/raw --max-dim 800 --interval 1.0 --timeout 90 --out-image exports/latest_facenet_result.jpg
   ```
   - Server tự động ánh xạ `Hồ Hoàng Tiến → Room-C101`, `Lê Văn Thiết → Room-C102`, `Nguyễn Võ Minh Trí → Room-E301`; người lạ `Unknown` trả về `room_id = "NULL"` và lưu cảnh báo trên thiết bị `Unassigned-Gate` (`attendance_gate`), không cộng `"NULL"` vào KPI Số phòng trên ThingsBoard.

---

## 6. Triển khai với Raspberry Pi 4 + Pi Camera CSI cáp dẹt / USB Camera qua Hotspot Điện thoại

Hệ thống sử dụng kiến trúc **Kafka Dual-Listener**: Server trên PC luôn nối ổn định vào cổng nội bộ `127.0.0.1:29092`, còn Raspberry Pi 4 nối vào cổng `9092` theo IP Wi-Fi/Hotspot do điện thoại cấp cho PC (không cần hardcode IP Hotspot vào cấu hình).

1. **Chuẩn bị trước trên Raspberry Pi 4** (Raspberry Pi OS Debian 13 Trixie áp dụng PEP 668, khuyến nghị dùng `.venv` gọn nhẹ không cần `opencv`):
   ```bash
   cd ~/uit-iot-lab06
   python3 -m venv .venv
   .venv/bin/pip install -r edge/requirements-pi.txt
   ```
   *(Với bản cáp dẹt CSI như Pi Camera V2 `imx219`, `edge/usb_camera.py` tự động gọi `rpicam-still` có sẵn trên Raspberry Pi OS; không cần cài gói `opencv-python-headless`)*
2. **Bật Hotspot điện thoại & kết nối cả PC và Raspberry Pi 4**:
   - Khuyến nghị giữ băng tần `2.4 GHz / Maximize Compatibility` trên điện thoại để Raspberry Pi 4 bắt sóng ổn định.
   - Mở Windows Firewall cổng TCP `9092` trên PC (chạy 1 lần bằng PowerShell Admin):
     ```powershell
     New-NetFirewallRule -DisplayName "UIT Lab06 Kafka 9092" -Direction Inbound -Protocol TCP -LocalPort 9092 -Action Allow
     ```
3. **Trên máy PC — tự động bắt IP Hotspot & khởi chạy Kafka + Server**:
   ```powershell
   .\scripts\start_lan_kafka.ps1
   python -m cloud.recognition_server --bootstrap 127.0.0.1:29092 --tb-url http://localhost:9090 --mode facenet --cooldown 60 --max-attempts 5
   ```
   *(Script `start_lan_kafka.ps1` sẽ tự động đọc IPv4 trên card Wi-Fi đang kết nối Hotspot, cấu hình lại Kafka và in sẵn câu lệnh có chứa IP để copy sang Raspberry Pi 4).*
4. **Trên Raspberry Pi 4 (qua SSH/PuTTY, gắn Pi Camera CSI hoặc USB Camera)**:
   ```bash
   cd ~/uit-iot-lab06
   .venv/bin/python -m edge.camera_client --bootstrap <IP_HOTSPOT_PC>:9092 --use-camera --interactive --timeout 90
   ```
   - Nếu lắp ngược chiều cáp camera, thêm cờ `--camera-rotation 180` (hỗ trợ `0`, `90`, `180`, `270`). Có thể ép chế độ bằng `--camera-backend rpicam` hoặc `--camera-backend opencv` (mặc định `auto`).
   - Nhấn `[Enter]` để chụp khung hình từ camera (`<= 800px` ~50 KB), gửi qua Hotspot tới PC nhận diện tự phân phòng (`Unknown -> NULL`) và hiển thị mã phòng + tên sinh viên + độ trễ khứ hồi (`RTT ms`) ngay trên terminal Pi. Có thể gõ mã phòng cụ thể để ghi đè khi test, hoặc gõ `q` để thoát.

### Dọn bản ghi cũ ngoài danh sách `roster.json` trên ThingsBoard
```powershell
python -m cloud.cleanup_records --url http://localhost:9090
```

---

## 7. Chạy chốt kiểm định chất lượng (Trust Pyramid)
```powershell
./verify.ps1
```
