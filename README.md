# Vexere Monitor – Xe Đức Đạt (Đà Nẵng ↔ Gia Lai)

Tự động kiểm tra trên GitHub Actions xem **nhà xe Đức Đạt** (`companies=12900`) đã mở bán vé buổi tối (**17:00 – 24:00**) hay chưa, và gửi thông báo ngay về **Telegram**:

* **Chiều đi (`dn-gl`):** Đà Nẵng → Gia Lai, tối **`02-02-2027`**, **chỉ lấy điểm đón chứa `Bến xe trung tâm Đà Nẵng`** *(bỏ qua chặng Núi Thành QL1A; tự ngừng sau `02-02-2027`)*
* **Chiều về (`gl-dn`):** Gia Lai → Đà Nẵng, tối **`10-02-2027`** *(tự ngừng sau `10-02-2027`)*

## Cấu hình GitHub Secrets

Vào **Settings → Secrets and variables → Actions → New repository secret** và thêm 2 secret:
1. `TELEGRAM_BOT_TOKEN`: token từ `@BotFather`.
2. `TELEGRAM_CHAT_ID`: Chat ID Telegram của bạn.

## Đảm bảo cập nhật liên tục (quan trọng)

GitHub Actions thường **trễ hoặc gộp lịch `schedule` cron** (có thể cách nhau 4–7 giờ dù cấu hình 15 phút). Workflow đã đặt mốc lệch giờ (`7,22,37,52 * * * *`) và tự thử lại khi lỗi mạng (`--retries 2`).

Để chạy **đúng từng 5–15 phút 24/7**, bạn có thể dùng dịch vụ cron miễn phí như **cron-job.org** gọi API `workflow_dispatch`:
* **URL:** `https://api.github.com/repos/Teddiez/vexere-monitor/actions/workflows/vexere.yml/dispatches`
* **Method:** `POST`
* **Headers:**
  * `Authorization: Bearer <FINE_GRAINED_PAT>` *(quyền `Actions: Read and write` chỉ cho repo `Teddiez/vexere-monitor`)*
  * `Accept: application/vnd.github+json`
  * `X-GitHub-Api-Version: 2022-11-28`
* **Body:** `{"ref":"main"}`
