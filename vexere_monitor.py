#!/usr/bin/env python3
"""
Tự động theo dõi vé buổi tối (17:00 - 24:00) của nhà xe Đức Đạt trên Vexere
Tuyến: Đà Nẵng -> Gia Lai (tất cả điểm trả tại Gia Lai)

Cài đặt:
    pip install playwright
    playwright install chromium

Chạy kiểm tra 1 lần:
    python3 vexere_monitor.py --once

Chạy lặp lại mỗi 5 phút (300 giây):
    python3 vexere_monitor.py --interval 300

Tùy chọn gửi thông báo qua Telegram (không cần cài thêm thư viện):
    export TELEGRAM_BOT_TOKEN="123456:ABC..."
    export TELEGRAM_CHAT_ID="987654321"
    python3 vexere_monitor.py --interval 300
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

try:
    from telegram_control import build_control_keyboard, load_config
except ImportError:
    build_control_keyboard = None  # type: ignore
    load_config = None  # type: ignore

ROUTES = {
    "dn-gl": {
        "slug": "ve-xe-khach-tu-da-nang-di-gia-lai-115t1211.html",
        "label": "Đà Nẵng → Gia Lai",
    },
    "gl-dn": {
        "slug": "ve-xe-khach-tu-gia-lai-di-da-nang-121t1151.html",
        "label": "Gia Lai → Đà Nẵng",
    },
}
DEFAULT_ROUTE = "dn-gl"
DEFAULT_DATE = "02-02-2027"
DEFAULT_COMPANY_ID = "12900"  # Nhà xe Đức Đạt trên Vexere
DEFAULT_FROM_TIME = "17:00"
DEFAULT_TO_TIME = "24:00"
STATE_FILE = Path(__file__).with_name("vexere_seen.json")
SCREENSHOT_FILE = Path(__file__).with_name("vexere_evening_found.png")


def build_url(
    route_key: str, date_str: str, company_id: str, from_time: str, to_time: str
) -> str:
    route_info = ROUTES[route_key]
    params = {
        "date": date_str,
        "companies": company_id,
        "times": f"{from_time}-{to_time}",
    }
    return (
        f"https://vexere.com/vi-VN/{route_info['slug']}?"
        + urllib.parse.urlencode(params)
    )


def parse_hour_minute(time_text: str) -> Optional[int]:
    match = re.search(r"(\d{1,2}):(\d{2})", time_text or "")
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    return hour * 60 + minute


def clean_text(text: Optional[str]) -> str:
    if not text:
        return ""
    return re.sub(r"\s+", " ", text).strip()


def text_of(locator, selector: str) -> str:
    el = locator.locator(selector).first
    if el.count() == 0:
        return ""
    return clean_text(el.inner_text())


def has_available_seats(seat_text: str) -> bool:
    if not seat_text:
        return False
    lower = seat_text.lower()
    if "hết vé" in lower or "hết chỗ" in lower:
        return False
    match = re.search(r"(\d+)", seat_text)
    if match:
        return int(match.group(1)) > 0
    return "còn" in lower


def check_vexere(
    url: str,
    from_time: str,
    to_time: str,
    route_key: str = DEFAULT_ROUTE,
    date_str: str = DEFAULT_DATE,
    pickup_filter: str = "",
    headless: bool = True,
    timeout_ms: int = 60000,
    retries: int = 3,
) -> Dict:
    from_minutes = parse_hour_minute(from_time)
    to_minutes = parse_hour_minute(to_time)
    if from_minutes is None:
        from_minutes = 17 * 60
    if to_minutes is None:
        to_minutes = 24 * 60

    pickup_norm = clean_text(pickup_filter).lower()
    attempts = max(1, retries)
    last_error = ""

    for attempt in range(1, attempts + 1):
        trips: List[Dict] = []
        evening_available: List[Dict] = []

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=headless)
            context = browser.new_context(locale="vi-VN")
            page = context.new_page()
            page.set_default_timeout(timeout_ms)

            # Bỏ qua tài nguyên nặng (ảnh, video, font) để trang tải nhanh và ổn định hơn
            def _block_heavy(route):
                if route.request.resource_type in {"image", "media", "font"}:
                    route.abort()
                else:
                    route.continue_()

            page.route("**/*", _block_heavy)

            try:
                page.goto(url, wait_until="commit", timeout=timeout_ms)
                # Chờ phần số lượng kết quả xuất hiện
                page.wait_for_selector("span.text-result-number", timeout=timeout_ms)
                # Chờ ngắn để danh sách thẻ chuyến (nếu có) render ổn định
                page.wait_for_timeout(1500)

                result_text = clean_text(
                    page.locator("span.text-result-number").first.inner_text()
                )
                match_count = re.search(r"(\d+)", result_text)
                total_reported = int(match_count.group(1)) if match_count else 0

                cards = page.locator("div.ticket")
                card_count = cards.count()

                for i in range(card_count):
                    card = cards.nth(i)
                    bus_name = text_of(card, ".bus-name")
                    seat_type = text_of(card, ".seat-type")
                    dep_hour = text_of(card, ".from-to-content .content.from .hour")
                    dep_place = text_of(card, ".from-to-content .content.from .place").lstrip("•").strip()
                    arr_hour = text_of(card, ".from-to-content .content.to .hour")
                    arr_date = text_of(card, ".from-to-content .content.to .text-date-arrival-time")
                    arr_place = text_of(card, ".from-to-content .content.to .place").lstrip("•").strip()
                    fare = text_of(card, ".fare")
                    seat_available = text_of(card, ".seat-available")

                    # Kiểm tra chéo tên nhà xe, khung giờ và điểm đón
                    if bus_name and "đức đạt" not in bus_name.lower():
                        continue

                    dep_mins = parse_hour_minute(dep_hour)
                    in_window = (
                        dep_mins is not None and from_minutes <= dep_mins <= to_minutes
                    )
                    pickup_ok = (
                        True if not pickup_norm else pickup_norm in clean_text(dep_place).lower()
                    )
                    available = has_available_seats(seat_available)

                    trip = {
                        "id": f"{route_key}|{date_str}|{dep_hour}|{arr_hour}|{dep_place}|{arr_place}|{seat_type}",
                        "bus_name": bus_name,
                        "seat_type": seat_type,
                        "dep_hour": dep_hour,
                        "dep_place": dep_place,
                        "arr_hour": arr_hour,
                        "arr_date": arr_date,
                        "arr_place": arr_place,
                        "fare": fare,
                        "seat_available": seat_available,
                        "available": available,
                        "in_window": in_window,
                        "pickup_ok": pickup_ok,
                    }
                    trips.append(trip)
                    if in_window and available and pickup_ok:
                        evening_available.append(trip)

                if evening_available:
                    try:
                        page.screenshot(path=str(SCREENSHOT_FILE), full_page=False)
                    except Exception:
                        pass

                return {
                    "ok": True,
                    "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "url": url,
                    "result_text": result_text,
                    "total_reported": total_reported,
                    "trips": trips,
                    "evening_available": evening_available,
                }
            except PlaywrightTimeoutError as exc:
                last_error = f"Timeout khi tải trang Vexere (lần {attempt}/{attempts}): {exc}"
            except Exception as exc:
                last_error = f"Lỗi lần {attempt}/{attempts}: {exc}"
            finally:
                context.close()
                browser.close()

        if attempt < attempts:
            time.sleep(3 * attempt)

    return {
        "ok": False,
        "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "url": url,
        "error": last_error,
    }


def load_seen_ids() -> set:
    if not STATE_FILE.exists():
        return set()
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return set(data) if isinstance(data, list) else set()
    except Exception:
        return set()


def save_seen_ids(seen_ids: set) -> None:
    try:
        STATE_FILE.write_text(
            json.dumps(sorted(seen_ids), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception:
        pass


def get_telegram_token() -> str:
    return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()


def get_telegram_chat_id() -> str:
    return os.environ.get("TELEGRAM_CHAT_ID", "").strip()


def get_latest_chat_id() -> Optional[Dict]:
    token = get_telegram_token()
    if not token:
        print("Chưa thiết lập biến môi trường TELEGRAM_BOT_TOKEN.", file=sys.stderr)
        return None
    api_url = f"https://api.telegram.org/bot{token}/getUpdates"
    try:
        with urllib.request.urlopen(api_url, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        print(f"Không gọi được getUpdates: {exc}", file=sys.stderr)
        return None

    results = data.get("result") or []
    for item in reversed(results):
        msg = item.get("message") or item.get("my_chat_member") or {}
        chat = msg.get("chat") or {}
        if chat.get("id") is not None:
            return {
                "chat_id": str(chat["id"]),
                "name": clean_text(
                    f"{chat.get('first_name', '')} {chat.get('last_name', '')}"
                ),
                "username": chat.get("username") or "",
                "type": chat.get("type") or "",
            }
    return None


def get_control_keyboard(vexere_url: Optional[str] = None) -> Optional[Dict]:
    if build_control_keyboard is None or load_config is None:
        return None
    repo = os.environ.get("GITHUB_REPOSITORY", "Teddiez/vexere-monitor")
    return build_control_keyboard(load_config(), repo=repo, vexere_url=vexere_url)


def send_telegram(message: str, reply_markup: Optional[Dict] = None) -> bool:
    token = get_telegram_token()
    chat_id = get_telegram_chat_id()
    if not token or not chat_id:
        return False

    api_url = f"https://api.telegram.org/bot{token}/sendMessage"
    if reply_markup is not None:
        body = {
            "chat_id": chat_id,
            "text": message,
            "disable_web_page_preview": True,
            "reply_markup": reply_markup,
        }
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            api_url,
            data=payload,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
    else:
        payload = urllib.parse.urlencode(
            {
                "chat_id": chat_id,
                "text": message,
                "disable_web_page_preview": "true",
            }
        ).encode("utf-8")
        req = urllib.request.Request(api_url, data=payload, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return 200 <= resp.status < 300
    except Exception as exc:
        print(f"[CẢNH BÁO] Gửi Telegram thất bại: {exc}", file=sys.stderr)
        return False


def format_alert(
    route_label: str,
    date_str: str,
    trips: List[Dict],
    url: str,
    from_time: str = DEFAULT_FROM_TIME,
    to_time: str = DEFAULT_TO_TIME,
    pickup_filter: str = "",
) -> str:
    from_mins = parse_hour_minute(from_time)
    if from_mins is not None and from_mins >= 17 * 60:
        header = f"🚨 CÓ VÉ BUỔI TỐI XE ĐỨC ĐẠT NGÀY {date_str}!"
    else:
        header = f"🧪 [TEST {from_time}-{to_time}] CÓ VÉ XE ĐỨC ĐẠT NGÀY {date_str}!"
    lines = [
        header,
        f"Tuyến: {route_label} (đã tìm thấy {len(trips)} chuyến còn chỗ)",
    ]
    if pickup_filter:
        lines.append(f"Điểm đón lọc: {pickup_filter}")
    lines.append("")
    for idx, t in enumerate(trips, 1):
        arr_display = f"{t['arr_hour']} {t['arr_date']}".strip()
        lines.append(
            f"{idx}. {t['dep_hour']} → {arr_display} | "
            f"{t['seat_type']} | {t['fare']} | {t['seat_available']}\n"
            f"   Đón: {t['dep_place']} | Trả: {t['arr_place']}"
        )
    lines.append("")
    lines.append(f"Đặt ngay trên Vexere: {url}")
    return "\n".join(lines)


def run_once(args, url: str, seen_ids: set) -> int:
    route_label = ROUTES[args.route]["label"]
    pickup_filter = clean_text(args.pickup)
    res = check_vexere(
        url=url,
        from_time=args.from_time,
        to_time=args.to_time,
        route_key=args.route,
        date_str=args.date,
        pickup_filter=pickup_filter,
        headless=not args.show_browser,
        retries=args.retries,
    )
    if not res["ok"]:
        print(f"[{res['checked_at']}] [{route_label} | {args.date}] LỖI: {res['error']}")
        if getattr(args, "report_empty", False):
            send_telegram(
                f"⚠️ Quét ngay [{route_label} | {args.date}] gặp lỗi:\n{res['error'][:400]}",
                reply_markup=get_control_keyboard(vexere_url=url),
            )
        return 1

    matched = res["evening_available"]
    pickup_note = f", đón: {pickup_filter}" if pickup_filter else ""
    if not matched:
        print(
            f"[{res['checked_at']}] [{route_label} | {args.date}] Kết quả: {res['result_text']} | "
            f"Chưa có vé ({args.from_time}-{args.to_time}{pickup_note}) còn chỗ."
        )
        if getattr(args, "report_empty", False):
            send_telegram(
                f"🔍 Đã quét ngay [{route_label} | {args.date}]\n"
                f"• Kết quả Vexere: {res['result_text']}\n"
                f"• Trạng thái: Chưa có vé ({args.from_time}-{args.to_time}{pickup_note}) còn chỗ.",
                reply_markup=get_control_keyboard(vexere_url=url),
            )
        return 0

    new_trips = matched if args.no_state else [t for t in matched if t["id"] not in seen_ids]
    if not new_trips:
        print(
            f"[{res['checked_at']}] [{route_label} | {args.date}] Vẫn còn {len(matched)} chuyến{pickup_note} đã báo trước đó."
        )
        if getattr(args, "report_empty", False):
            send_telegram(
                f"🔍 Đã quét ngay [{route_label} | {args.date}]\n"
                f"• Vẫn còn {len(matched)} chuyến{pickup_note} (đã báo trước đó).",
                reply_markup=get_control_keyboard(vexere_url=url),
            )
        return 2

    alert_msg = format_alert(
        route_label,
        args.date,
        new_trips,
        url,
        args.from_time,
        args.to_time,
        pickup_filter=pickup_filter,
    )
    print("\n" + "=" * 60)
    print(alert_msg)
    print("\a", end="", flush=True)  # Âm báo terminal
    print("=" * 60 + "\n")

    if send_telegram(alert_msg, reply_markup=get_control_keyboard(vexere_url=url)):
        print(f"[{res['checked_at']}] [{route_label} | {args.date}] Đã gửi thông báo Telegram.")
    else:
        print(
            f"[{res['checked_at']}] [{route_label} | {args.date}] Chưa gửi được Telegram (thiếu hoặc sai token/chat_id).",
            file=sys.stderr,
        )

    if not args.no_state:
        for t in new_trips:
            seen_ids.add(t["id"])
        save_seen_ids(seen_ids)
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Tự động kiểm tra vé tối xe Đức Đạt (Đà Nẵng <-> Gia Lai) trên Vexere"
    )
    parser.add_argument(
        "--route",
        choices=sorted(ROUTES.keys()),
        default=DEFAULT_ROUTE,
        help="Tuyến đường: dn-gl (Đà Nẵng -> Gia Lai) hoặc gl-dn (Gia Lai -> Đà Nẵng)",
    )
    parser.add_argument("--date", default=DEFAULT_DATE, help="Ngày đi DD-MM-YYYY")
    parser.add_argument(
        "--company-id", default=DEFAULT_COMPANY_ID, help="ID nhà xe (Đức Đạt = 12900)"
    )
    parser.add_argument("--from-time", default=DEFAULT_FROM_TIME, help="Giờ đi từ (HH:MM)")
    parser.add_argument("--to-time", default=DEFAULT_TO_TIME, help="Giờ đi đến (HH:MM)")
    parser.add_argument(
        "--pickup",
        default="",
        help="Lọc điểm đón chứa chuỗi này (không phân biệt hoa/thường)",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Số lần thử lại tối đa nếu tải trang lỗi tạm thời (mặc định 3)",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=300,
        help="Khoảng cách giữa các lần kiểm tra (giây, mặc định 300 = 5 phút)",
    )
    parser.add_argument("--once", action="store_true", help="Chỉ kiểm tra 1 lần rồi thoát")
    parser.add_argument(
        "--no-state",
        action="store_true",
        help="Không đọc/ghi vexere_seen.json (dùng khi chạy test)",
    )
    parser.add_argument(
        "--report-empty",
        action="store_true",
        help="Vẫn gửi kết quả về Telegram khi chưa có vé hoặc lỗi (dùng khi bấm Quét ngay)",
    )
    parser.add_argument(
        "--show-browser",
        action="store_true",
        help="Mở cửa sổ trình duyệt để quan sát thay vì chạy ẩn",
    )
    parser.add_argument(
        "--get-chat-id",
        action="store_true",
        help="Tự lấy TELEGRAM_CHAT_ID từ tin nhắn mới nhất gửi cho bot",
    )
    parser.add_argument(
        "--test-telegram",
        action="store_true",
        help="Gửi tin nhắn thử về Telegram để xác nhận cấu hình",
    )
    args = parser.parse_args()

    if args.get_chat_id:
        info = get_latest_chat_id()
        if not info:
            print(
                "Chưa thấy tin nhắn nào gửi cho bot. Hãy mở Telegram, gửi /start cho bot rồi chạy lại lệnh này.",
                file=sys.stderr,
            )
            return 1
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    if args.test_telegram:
        msg = (
            f"✅ Kết nối Telegram thành công!\n"
            f"Hệ thống đang theo dõi vé buổi tối ({args.from_time}-{args.to_time}) xe Đức Đạt:\n"
            f"• Chiều đi: Đà Nẵng → Gia Lai ngày 02-02-2027 (chỉ đón tại Bến xe trung tâm Đà Nẵng)\n"
            f"• Chiều về: Gia Lai → Đà Nẵng ngày 10-02-2027"
        )
        ok = send_telegram(msg, reply_markup=get_control_keyboard())
        if ok:
            print("Đã gửi tin nhắn thử tới Telegram.")
            return 0
        print(
            "Gửi thử thất bại. Kiểm tra lại TELEGRAM_BOT_TOKEN và TELEGRAM_CHAT_ID.",
            file=sys.stderr,
        )
        return 1

    url = build_url(args.route, args.date, args.company_id, args.from_time, args.to_time)
    pickup_label = f" | đón: {clean_text(args.pickup)}" if clean_text(args.pickup) else ""
    print(f"Đang theo dõi [{ROUTES[args.route]['label']} | {args.date}{pickup_label}]: {url}")
    seen_ids = set() if args.no_state else load_seen_ids()

    if args.once:
        return run_once(args, url, seen_ids)  # 0: chưa có, 2: có vé, 1: lỗi

    interval = max(60, args.interval)
    print(f"Chu kỳ kiểm tra: mỗi {interval} giây. Nhấn Ctrl+C để dừng.")
    try:
        while True:
            run_once(args, url, seen_ids)
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nĐã dừng theo dõi.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
