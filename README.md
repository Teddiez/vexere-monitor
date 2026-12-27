# Vexere Monitor – Xe Đức Đạt (Đà Nẵng ↔ Gia Lai)

Tự động kiểm tra mỗi 15 phút trên GitHub Actions xem **nhà xe Đức Đạt** (`companies=12900`) đã mở bán vé buổi tối (**17:00 – 24:00**) hay chưa, và gửi thông báo ngay về **Telegram**:

* **Chiều đi (`dn-gl`):** Đà Nẵng → Gia Lai, tối **`02-02-2027`** *(tự ngừng kiểm tra sau `02-02-2027`)*
* **Chiều về (`gl-dn`):** Gia Lai → Đà Nẵng, tối **`10-02-2027`** *(tự ngừng kiểm tra sau `10-02-2027`)*

## Cấu hình GitHub Secrets

Vào **Settings → Secrets and variables → Actions → New repository secret** và thêm 2 secret:
1. `TELEGRAM_BOT_TOKEN`: token từ `@BotFather`.
2. `TELEGRAM_CHAT_ID`: Chat ID Telegram của bạn.

## Lưu ý
* File `vexere_seen.json` tự động lưu các chuyến đã báo (phân biệt theo tuyến và ngày) để không gửi trùng.
* Có thể bấm **Actions → Monitor Vexere Evening Tickets → Run workflow** (tích `test_telegram` nếu muốn gửi tin nhắn thử).
