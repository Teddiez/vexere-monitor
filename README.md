# Vexere Monitor – Xe Đức Đạt (Đà Nẵng ↔ Gia Lai)

Tự động kiểm tra trên GitHub Actions xem **nhà xe Đức Đạt** (`companies=12900`) đã mở bán vé buổi tối (**17:00 – 24:00**) hay chưa, và gửi thông báo ngay về **Telegram**:

* **Chiều đi (`dn-gl`):** Đà Nẵng → Gia Lai, tối **`02-02-2027`**, **chỉ lấy điểm đón chứa `Bến xe trung tâm Đà Nẵng`** *(bỏ qua chặng Núi Thành QL1A; tự ngừng sau `02-02-2027`)*
* **Chiều về (`gl-dn`):** Gia Lai → Đà Nẵng, tối **`10-02-2027`** *(tự ngừng sau `10-02-2027`)*

## Nút điều khiển ngay trên Telegram

Mỗi tin nhắn cảnh báo, báo cáo hằng ngày và bảng điều khiển (`/menu`) đều có sẵn nút bấm Inline Keyboard (chạy trực tiếp bằng polling trên GitHub Actions, không cần dịch vụ ngoài):

* **🔄 Quét ngay** (`/scan`): quét vé và gửi lại kết quả ngay cả khi chưa có vé.
* **📊 Báo cáo** (`/report`): gửi báo cáo tổng lượt check hôm nay & 24h gần nhất.
* **✅ Đã mua chiều đi 02/02** / **↩️ Bật lại chiều đi 02/02** (`/muadi`, `/batdi`): ngừng hoặc bật lại theo dõi chiều đi.
* **✅ Đã mua chiều về 10/02** / **↩️ Bật lại chiều về 10/02** (`/muave`, `/batve`): ngừng hoặc bật lại theo dõi chiều về.
* **🎟 Đặt vé ngay trên Vexere** *(trên tin báo có vé)* và **📋 Mở GitHub Actions**.

Trạng thái nút bấm được lưu trong `vexere_config.json` (khi cả 2 chiều đều đánh dấu đã mua, workflow tự bỏ qua bước mở Playwright cho nhẹ nhưng vẫn tiếp nhận lệnh **Bật lại**). Do dùng polling theo lịch sẵn có, lệnh/nút bấm sẽ được xử lý ở lượt chạy kế tiếp (~0–10 phút).

> Gửi lại bảng nút điều khiển bất kỳ lúc nào bằng cách gõ `/menu` cho bot hoặc chạy `workflow_dispatch` của `vexere.yml` với `send_menu = true`.

## Cấu hình GitHub Secrets

Vào **Settings → Secrets and variables → Actions → New repository secret** và thêm 2 secret:
1. `TELEGRAM_BOT_TOKEN`: token từ `@BotFather`.
2. `TELEGRAM_CHAT_ID`: Chat ID Telegram của bạn (hệ thống chỉ nhận lệnh từ đúng `TELEGRAM_CHAT_ID` này).

## Đảm bảo cập nhật liên tục (quan trọng)

GitHub Actions thường **trễ hoặc gộp lịch `schedule` cron** (có thể cách nhau 4–7 giờ dù cấu hình 15 phút). Workflow đã đặt mốc lệch giờ (`7,22,37,52 * * * *`) và tự thử lại khi lỗi mạng (`--retries 3`).

Để chạy **đúng từng 5–15 phút 24/7**, bạn có thể dùng dịch vụ cron miễn phí như **cron-job.org** gọi API `workflow_dispatch`:
* **URL:** `https://api.github.com/repos/Teddiez/vexere-monitor/actions/workflows/vexere.yml/dispatches`
* **Method:** `POST`
* **Headers:**
  * `Authorization: Bearer <FINE_GRAINED_PAT>` *(quyền `Actions: Read and write` chỉ cho repo `Teddiez/vexere-monitor`)*
  * `Accept: application/vnd.github+json`
  * `X-GitHub-Api-Version: 2022-11-28`
* **Body:** `{"ref":"main"}`
