# Vexere Monitor – Xe Đức Đạt (Đà Nẵng → Gia Lai)

Tự động kiểm tra mỗi 15 phút trên GitHub Actions xem **nhà xe Đức Đạt** (`companies=12900`) đã mở bán vé buổi tối (**17:00 – 24:00**) tuyến **Đà Nẵng → Gia Lai** ngày **02/02/2027** chưa, và gửi thông báo ngay về **Telegram**.

## Cấu hình GitHub Secrets

Vào **Settings → Secrets and variables → Actions → New repository secret** và thêm 2 secret sau:
1. `TELEGRAM_BOT_TOKEN`: token từ `@BotFather`.
2. `TELEGRAM_CHAT_ID`: Chat ID Telegram của bạn (có thể lấy bằng `python3 vexere_monitor.py --get-chat-id`).

## Lưu ý
* Sau khi qua ngày `02-02-2027` (giờ Việt Nam), workflow tự bỏ qua.
* File `vexere_seen.json` tự động lưu các chuyến đã báo để không gửi trùng.
* Có thể bấm **Actions → Monitor Vexere Evening Tickets → Run workflow** để chạy thử bất kỳ lúc nào.
