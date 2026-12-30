#!/usr/bin/env python3
"""
Quản lý nút bấm Inline Keyboard và lệnh điều khiển qua Telegram cho vexere-monitor.

Hoạt động hoàn toàn miễn phí trên GitHub Actions (cơ chế polling getUpdates),
không cần thuê VPS hay cài dịch vụ ngoài.

Các hành động hỗ trợ:
  - 🔄 Quét ngay: yêu cầu kiểm tra vé ở lượt hiện tại và gửi phản hồi kết quả
  - 📊 Báo cáo: gửi ngay báo cáo tổng hợp lượt check
  - ✅ Đã mua / ↩️ Bật lại chiều đi (02/02)
  - ✅ Đã mua / ↩️ Bật lại chiều về (10/02)
  - Nút URL mở nhanh Vexere / GitHub Actions
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

VN_TZ = timezone(timedelta(hours=7))
DEFAULT_REPO = "Teddiez/vexere-monitor"
CONFIG_FILE = Path(__file__).with_name("vexere_config.json")

DEFAULT_OUTBOUND_DATE = "02-02-2027"
DEFAULT_OUTBOUND_CUTOFF = "2027-02-02"
DEFAULT_OUTBOUND_PICKUP = "Bến xe trung tâm Đà Nẵng"
DEFAULT_RETURN_DATE = "10-02-2027"
DEFAULT_RETURN_CUTOFF = "2027-02-10"

DEFAULT_CONFIG: Dict[str, Any] = {
    "outbound_done": False,
    "return_done": False,
    "last_update_id": 0,
    "menu_message_id": None,
}

BOT_COMMANDS = [
    {"command": "menu", "description": "Hiện bảng nút điều khiển vé xe"},
    {"command": "scan", "description": "Quét vé ngay và báo kết quả"},
    {"command": "report", "description": "Xem báo cáo lượt check hôm nay"},
    {"command": "status", "description": "Xem trạng thái theo dõi 2 chiều"},
]


def load_config(path: Path = CONFIG_FILE) -> Dict[str, Any]:
    cfg = dict(DEFAULT_CONFIG)
    if not path.exists():
        return cfg
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            cfg["outbound_done"] = bool(raw.get("outbound_done", False))
            cfg["return_done"] = bool(raw.get("return_done", False))
            try:
                cfg["last_update_id"] = int(raw.get("last_update_id", 0) or 0)
            except (TypeError, ValueError):
                cfg["last_update_id"] = 0
            msg_id = raw.get("menu_message_id")
            cfg["menu_message_id"] = int(msg_id) if isinstance(msg_id, int) else None
    except Exception as exc:
        print(f"[CẢNH BÁO] Không đọc được {path.name}: {exc}", file=sys.stderr)
    return cfg


def save_config(cfg: Dict[str, Any], path: Path = CONFIG_FILE) -> None:
    clean = {
        "outbound_done": bool(cfg.get("outbound_done", False)),
        "return_done": bool(cfg.get("return_done", False)),
        "last_update_id": int(cfg.get("last_update_id", 0) or 0),
        "menu_message_id": cfg.get("menu_message_id")
        if isinstance(cfg.get("menu_message_id"), int)
        else None,
    }
    path.write_text(
        json.dumps(clean, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def tg_api(
    token: str,
    method: str,
    payload: Optional[Dict[str, Any]] = None,
    timeout: int = 15,
    quiet_errors: bool = False,
) -> Optional[Dict[str, Any]]:
    if not token:
        return None
    url = f"https://api.telegram.org/bot{token}/{method}"
    data = None
    headers: Dict[str, str] = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if not quiet_errors:
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            print(
                f"[CẢNH BÁO] Telegram API {method} HTTP {exc.code}: {body[:200]}",
                file=sys.stderr,
            )
        return None
    except Exception as exc:
        if not quiet_errors:
            print(f"[CẢNH BÁO] Telegram API {method} lỗi: {exc}", file=sys.stderr)
        return None


def _short_date(date_str: str) -> str:
    parts = date_str.split("-")
    if len(parts) == 3:
        return f"{parts[0]}/{parts[1]}"
    return date_str


def build_control_keyboard(
    cfg: Dict[str, Any],
    repo: str = DEFAULT_REPO,
    vexere_url: Optional[str] = None,
    outbound_date: str = DEFAULT_OUTBOUND_DATE,
    return_date: str = DEFAULT_RETURN_DATE,
) -> Dict[str, Any]:
    rows: List[List[Dict[str, str]]] = []
    if vexere_url:
        rows.append([{"text": "🎟 Đặt vé ngay trên Vexere", "url": vexere_url}])

    rows.append(
        [
            {"text": "🔄 Quét ngay", "callback_data": "scan_now"},
            {"text": "📊 Báo cáo", "callback_data": "report_now"},
        ]
    )

    out_short = _short_date(outbound_date)
    ret_short = _short_date(return_date)
    outbound_btn = (
        {
            "text": f"↩️ Bật lại chiều đi {out_short}",
            "callback_data": "outbound_undo",
        }
        if cfg.get("outbound_done")
        else {
            "text": f"✅ Đã mua chiều đi {out_short}",
            "callback_data": "outbound_done",
        }
    )
    return_btn = (
        {
            "text": f"↩️ Bật lại chiều về {ret_short}",
            "callback_data": "return_undo",
        }
        if cfg.get("return_done")
        else {
            "text": f"✅ Đã mua chiều về {ret_short}",
            "callback_data": "return_done",
        }
    )
    rows.append([outbound_btn, return_btn])

    rows.append(
        [
            {
                "text": "📋 Mở GitHub Actions",
                "url": f"https://github.com/{repo}/actions",
            }
        ]
    )
    return {"inline_keyboard": rows}


def send_message(
    token: str,
    chat_id: str,
    text: str,
    reply_markup: Optional[Dict[str, Any]] = None,
    disable_preview: bool = True,
) -> Optional[Dict[str, Any]]:
    payload: Dict[str, Any] = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": disable_preview,
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    res = tg_api(token, "sendMessage", payload)
    if res and res.get("ok"):
        return res.get("result")
    return None


def edit_message(
    token: str,
    chat_id: str,
    message_id: int,
    text: str,
    reply_markup: Optional[Dict[str, Any]] = None,
    disable_preview: bool = True,
) -> bool:
    payload: Dict[str, Any] = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": text,
        "disable_web_page_preview": disable_preview,
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    res = tg_api(token, "editMessageText", payload)
    return bool(res and res.get("ok"))


def register_bot_commands(token: str) -> bool:
    res = tg_api(token, "setMyCommands", {"commands": BOT_COMMANDS})
    return bool(res and res.get("ok"))


def _status_line(done: bool, cutoff: str, today_vn: str) -> str:
    if today_vn > cutoff:
        return "⏹ Đã qua ngày đi"
    if done:
        return "✅ Đã mua (ngừng báo)"
    return "🟢 Đang theo dõi"


def format_menu_text(
    cfg: Dict[str, Any],
    outbound_date: str = DEFAULT_OUTBOUND_DATE,
    outbound_cutoff: str = DEFAULT_OUTBOUND_CUTOFF,
    outbound_pickup: str = DEFAULT_OUTBOUND_PICKUP,
    return_date: str = DEFAULT_RETURN_DATE,
    return_cutoff: str = DEFAULT_RETURN_CUTOFF,
    notes: Optional[List[str]] = None,
) -> str:
    now_vn = datetime.now(VN_TZ)
    today_vn = now_vn.strftime("%Y-%m-%d")
    out_status = _status_line(cfg.get("outbound_done", False), outbound_cutoff, today_vn)
    ret_status = _status_line(cfg.get("return_done", False), return_cutoff, today_vn)

    lines = [
        "🎛 BẢNG ĐIỀU KHIỂN VEXERE MONITOR",
        f"Cập nhật: {now_vn.strftime('%d/%m/%Y %H:%M')} VN",
        "",
        f"• Chiều đi ĐN → GL tối {outbound_date.replace('-', '/')}",
        f"  (đón: {outbound_pickup})",
        f"  Trạng thái: {out_status}",
        "",
        f"• Chiều về GL → ĐN tối {return_date.replace('-', '/')}",
        f"  Trạng thái: {ret_status}",
    ]
    if notes:
        lines.append("")
        lines.append("📝 Vừa xử lý:")
        for n in notes:
            lines.append(f"  – {n}")
    lines.extend(
        [
            "",
            "💡 Nút bấm chạy trên GitHub Actions (0 cài thêm) — lệnh sẽ có hiệu lực ở lượt quét 10 phút kế tiếp.",
            "Lệnh nhanh: /menu · /scan · /report · /status",
        ]
    )
    return "\n".join(lines)


def _extract_command(text: str) -> str:
    raw = (text or "").strip()
    if not raw.startswith("/"):
        return ""
    first = raw.split()[0].lower()
    # Bỏ hậu tố @bot_username nếu có
    return first.split("@")[0]


def apply_updates(
    updates: List[Dict[str, Any]],
    cfg: Dict[str, Any],
    allowed_chat_id: str,
) -> Tuple[Dict[str, bool], List[str], List[Tuple[str, str]]]:
    """
    Áp dụng danh sách updates từ Telegram (tách riêng để dễ unit test).
    Trả về:
      - flags: {force_scan, send_report, send_menu, config_changed}
      - notes: danh sách mô tả hành động vừa xử lý
      - acks: danh sách (callback_query_id, text) cần answerCallbackQuery
    """
    flags = {
        "force_scan": False,
        "send_report": False,
        "send_menu": False,
        "config_changed": False,
    }
    notes: List[str] = []
    acks: List[Tuple[str, str]] = []
    max_update_id = int(cfg.get("last_update_id", 0) or 0)
    allowed = str(allowed_chat_id).strip()

    for upd in updates:
        uid = upd.get("update_id")
        if isinstance(uid, int) and uid > max_update_id:
            max_update_id = uid

        # 1. Xử lý nút bấm Inline Keyboard
        cq = upd.get("callback_query")
        if isinstance(cq, dict):
            cq_id = str(cq.get("id") or "")
            msg = cq.get("message") or {}
            chat_id = str((msg.get("chat") or {}).get("id", ""))
            if not allowed or chat_id != allowed:
                continue
            data = str(cq.get("data") or "").strip()
            if data == "scan_now":
                flags["force_scan"] = True
                notes.append("Đang quét vé ngay theo yêu cầu")
                acks.append((cq_id, "🔄 Đã nhận yêu cầu quét ngay!"))
            elif data == "report_now":
                flags["send_report"] = True
                notes.append("Gửi báo cáo lượt check hôm nay")
                acks.append((cq_id, "📊 Đang gửi báo cáo..."))
            elif data == "outbound_done":
                if not cfg.get("outbound_done"):
                    cfg["outbound_done"] = True
                    flags["config_changed"] = True
                notes.append("Đã đánh dấu ĐÃ MUA chiều đi (ngừng báo 02/02)")
                acks.append((cq_id, "✅ Đã ngừng báo chiều đi!"))
            elif data == "outbound_undo":
                if cfg.get("outbound_done"):
                    cfg["outbound_done"] = False
                    flags["config_changed"] = True
                notes.append("Đã BẬT LẠI theo dõi chiều đi (02/02)")
                acks.append((cq_id, "↩️ Đã bật lại chiều đi!"))
            elif data == "return_done":
                if not cfg.get("return_done"):
                    cfg["return_done"] = True
                    flags["config_changed"] = True
                notes.append("Đã đánh dấu ĐÃ MUA chiều về (ngừng báo 10/02)")
                acks.append((cq_id, "✅ Đã ngừng báo chiều về!"))
            elif data == "return_undo":
                if cfg.get("return_done"):
                    cfg["return_done"] = False
                    flags["config_changed"] = True
                notes.append("Đã BẬT LẠI theo dõi chiều về (10/02)")
                acks.append((cq_id, "↩️ Đã bật lại chiều về!"))
            continue

        # 2. Xử lý lệnh gõ tay trong chat
        msg = upd.get("message")
        if isinstance(msg, dict):
            chat_id = str((msg.get("chat") or {}).get("id", ""))
            if not allowed or chat_id != allowed:
                continue
            cmd = _extract_command(str(msg.get("text") or ""))
            if cmd in {"/start", "/menu", "/status"}:
                flags["send_menu"] = True
                notes.append(f"Hiển thị bảng điều khiển ({cmd})")
            elif cmd in {"/scan", "/check", "/quet"}:
                flags["force_scan"] = True
                notes.append(f"Quét vé ngay ({cmd})")
            elif cmd in {"/report", "/baocao"}:
                flags["send_report"] = True
                notes.append(f"Gửi báo cáo ({cmd})")
            elif cmd in {"/muadi", "/done_out"}:
                if not cfg.get("outbound_done"):
                    cfg["outbound_done"] = True
                    flags["config_changed"] = True
                notes.append("Đã đánh dấu ĐÃ MUA chiều đi (ngừng báo 02/02)")
            elif cmd in {"/batdi", "/undo_out"}:
                if cfg.get("outbound_done"):
                    cfg["outbound_done"] = False
                    flags["config_changed"] = True
                notes.append("Đã BẬT LẠI theo dõi chiều đi (02/02)")
            elif cmd in {"/muave", "/done_ret"}:
                if not cfg.get("return_done"):
                    cfg["return_done"] = True
                    flags["config_changed"] = True
                notes.append("Đã đánh dấu ĐÃ MUA chiều về (ngừng báo 10/02)")
            elif cmd in {"/batve", "/undo_ret"}:
                if cfg.get("return_done"):
                    cfg["return_done"] = False
                    flags["config_changed"] = True
                notes.append("Đã BẬT LẠI theo dõi chiều về (10/02)")

    cfg["last_update_id"] = max_update_id
    return flags, notes, acks


def write_github_output(outputs: Dict[str, str], output_path: Optional[str]) -> None:
    target = output_path or os.environ.get("GITHUB_OUTPUT", "").strip()
    if not target:
        return
    with open(target, "a", encoding="utf-8") as fh:
        for key, value in outputs.items():
            safe_val = str(value).replace("\n", " ").strip()
            fh.write(f"{key}={safe_val}\n")


def send_or_refresh_menu(
    token: str,
    chat_id: str,
    cfg: Dict[str, Any],
    repo: str,
    outbound_date: str,
    outbound_cutoff: str,
    outbound_pickup: str,
    return_date: str,
    return_cutoff: str,
    notes: Optional[List[str]] = None,
    force_new: bool = False,
) -> bool:
    text = format_menu_text(
        cfg,
        outbound_date=outbound_date,
        outbound_cutoff=outbound_cutoff,
        outbound_pickup=outbound_pickup,
        return_date=return_date,
        return_cutoff=return_cutoff,
        notes=notes,
    )
    keyboard = build_control_keyboard(
        cfg,
        repo=repo,
        outbound_date=outbound_date,
        return_date=return_date,
    )

    menu_id = cfg.get("menu_message_id")
    if not force_new and isinstance(menu_id, int):
        if edit_message(token, chat_id, menu_id, text, reply_markup=keyboard):
            return True

    sent = send_message(token, chat_id, text, reply_markup=keyboard)
    if sent and isinstance(sent.get("message_id"), int):
        cfg["menu_message_id"] = sent["message_id"]
        return True
    return False


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Xử lý nút bấm và lệnh điều khiển Telegram cho vexere-monitor"
    )
    parser.add_argument("--poll", action="store_true", help="Đọc và xử lý updates mới")
    parser.add_argument(
        "--send-menu",
        action="store_true",
        help="Gửi bảng nút điều khiển mới vào Telegram (và đăng ký lệnh bot)",
    )
    parser.add_argument(
        "--register-commands",
        action="store_true",
        help="Đăng ký danh sách lệnh /menu, /scan, /report, /status với BotFather API",
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO),
        help="GitHub repo (owner/name)",
    )
    parser.add_argument(
        "--outbound-date",
        default=os.environ.get("OUTBOUND_DATE", DEFAULT_OUTBOUND_DATE),
    )
    parser.add_argument(
        "--outbound-cutoff",
        default=os.environ.get("OUTBOUND_CUTOFF", DEFAULT_OUTBOUND_CUTOFF),
    )
    parser.add_argument(
        "--outbound-pickup",
        default=os.environ.get("OUTBOUND_PICKUP", DEFAULT_OUTBOUND_PICKUP),
    )
    parser.add_argument(
        "--return-date",
        default=os.environ.get("RETURN_DATE", DEFAULT_RETURN_DATE),
    )
    parser.add_argument(
        "--return-cutoff",
        default=os.environ.get("RETURN_CUTOFF", DEFAULT_RETURN_CUTOFF),
    )
    parser.add_argument(
        "--github-output",
        default="",
        help="Ghi outputs vào file chỉ định (mặc định: $GITHUB_OUTPUT)",
    )
    args = parser.parse_args()

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    cfg = load_config()

    if args.register_commands:
        if not token:
            print("Thiếu TELEGRAM_BOT_TOKEN.", file=sys.stderr)
            return 1
        ok = register_bot_commands(token)
        print("Đã đăng ký danh sách lệnh Telegram." if ok else "Đăng ký lệnh thất bại.")
        if not (args.poll or args.send_menu):
            return 0 if ok else 1

    if args.send_menu:
        if not token or not chat_id:
            print("Thiếu TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHAT_ID.", file=sys.stderr)
            return 1
        register_bot_commands(token)
        ok = send_or_refresh_menu(
            token,
            chat_id,
            cfg,
            repo=args.repo,
            outbound_date=args.outbound_date,
            outbound_cutoff=args.outbound_cutoff,
            outbound_pickup=args.outbound_pickup,
            return_date=args.return_date,
            return_cutoff=args.return_cutoff,
            force_new=True,
        )
        save_config(cfg)
        print("Đã gửi bảng nút điều khiển tới Telegram." if ok else "Gửi menu thất bại.")
        if not args.poll:
            return 0 if ok else 1

    if args.poll:
        force_scan = False
        send_report = False
        notes: List[str] = []
        flags = {
            "force_scan": False,
            "send_report": False,
            "send_menu": False,
            "config_changed": False,
        }

        if token and chat_id:
            offset = int(cfg.get("last_update_id", 0) or 0) + 1
            res = tg_api(
                token,
                "getUpdates",
                {
                    "offset": offset,
                    "timeout": 0,
                    "allowed_updates": ["message", "callback_query"],
                },
            )
            updates = (res or {}).get("result") or []
            if updates:
                prev_offset = cfg.get("last_update_id", 0)
                flags, notes, acks = apply_updates(updates, cfg, chat_id)
                force_scan = flags["force_scan"]
                send_report = flags["send_report"]

                for cq_id, ack_text in acks:
                    if cq_id:
                        tg_api(
                            token,
                            "answerCallbackQuery",
                            {"callback_query_id": cq_id, "text": ack_text},
                            quiet_errors=True,
                        )

                if flags["config_changed"] or flags["send_menu"]:
                    send_or_refresh_menu(
                        token,
                        chat_id,
                        cfg,
                        repo=args.repo,
                        outbound_date=args.outbound_date,
                        outbound_cutoff=args.outbound_cutoff,
                        outbound_pickup=args.outbound_pickup,
                        return_date=args.return_date,
                        return_cutoff=args.return_cutoff,
                        notes=notes,
                        force_new=flags["send_menu"],
                    )
                    # Gửi thêm tin ngắn xác nhận rõ khi đổi trạng thái đã mua/bật lại
                    if flags["config_changed"]:
                        summary = "\n".join(f"• {n}" for n in notes)
                        send_message(
                            token,
                            chat_id,
                            f"✅ Đã cập nhật trạng thái theo dõi:\n{summary}",
                            reply_markup=build_control_keyboard(
                                cfg,
                                repo=args.repo,
                                outbound_date=args.outbound_date,
                                return_date=args.return_date,
                            ),
                        )

                if cfg.get("last_update_id", 0) != prev_offset or flags["config_changed"]:
                    save_config(cfg)
                print(
                    f"Đã xử lý {len(updates)} update Telegram "
                    f"(force_scan={force_scan}, send_report={send_report}, "
                    f"outbound_done={cfg['outbound_done']}, return_done={cfg['return_done']})."
                )
            else:
                print(
                    f"Không có lệnh/nút bấm Telegram mới "
                    f"(outbound_done={cfg['outbound_done']}, return_done={cfg['return_done']})."
                )
        else:
            print(
                "[CẢNH BÁO] Thiếu TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHAT_ID, bỏ qua poll Telegram.",
                file=sys.stderr,
            )

        outbound_enabled = not cfg.get("outbound_done", False)
        return_enabled = not cfg.get("return_done", False)
        write_github_output(
            {
                "outbound_enabled": "true" if outbound_enabled else "false",
                "return_enabled": "true" if return_enabled else "false",
                "force_scan": "true" if force_scan else "false",
                "send_report": "true" if send_report else "false",
            },
            args.github_output,
        )
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
