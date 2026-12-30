#!/usr/bin/env python3
"""
Báo cáo hằng ngày qua Telegram về tổng số lượt check Vexere (vexere.yml)
và tự kiểm tra xem có đạt chu kỳ ~10 phút/lần hay không.

Biến môi trường:
  - GITHUB_REPOSITORY (mặc định: Teddiez/vexere-monitor)
  - GITHUB_TOKEN (tùy chọn cho repo public, dùng để tránh giới hạn rate limit)
  - TELEGRAM_BOT_TOKEN
  - TELEGRAM_CHAT_ID
"""

import argparse
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

try:
    from telegram_control import build_control_keyboard, load_config
except ImportError:
    build_control_keyboard = None  # type: ignore
    load_config = None  # type: ignore

VN_TZ = timezone(timedelta(hours=7))
DEFAULT_REPO = "Teddiez/vexere-monitor"
DEFAULT_WORKFLOW_FILE = "vexere.yml"
TARGET_INTERVAL_MIN = 10.0


def fetch_workflow_runs(
    repo: str,
    workflow_file: str,
    since_utc: datetime,
    token: str = "",
    max_pages: int = 5,
) -> List[Dict]:
    runs: List[Dict] = []
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "vexere-monitor-daily-report",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    for page in range(1, max_pages + 1):
        params = urllib.parse.urlencode({"per_page": 100, "page": page})
        url = (
            f"https://api.github.com/repos/{repo}/actions/workflows/"
            f"{workflow_file}/runs?{params}"
        )
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        batch = data.get("workflow_runs") or []
        if not batch:
            break

        reached_older = False
        for item in batch:
            created_str = item.get("created_at") or ""
            if not created_str:
                continue
            created_dt = datetime.fromisoformat(created_str.replace("Z", "+00:00"))
            if created_dt < since_utc:
                reached_older = True
                continue
            runs.append(
                {
                    "id": item.get("id"),
                    "number": item.get("run_number"),
                    "event": item.get("event") or "",
                    "status": item.get("status") or "",
                    "conclusion": item.get("conclusion") or "",
                    "created_at": created_dt,
                }
            )

        if reached_older or len(batch) < 100:
            break

    runs.sort(key=lambda r: r["created_at"])
    return runs


def summarize_window(
    runs: List[Dict],
    window_start_utc: datetime,
    window_end_utc: datetime,
    target_interval_min: float = TARGET_INTERVAL_MIN,
) -> Dict:
    subset = [
        r for r in runs if window_start_utc <= r["created_at"] <= window_end_utc
    ]
    total = len(subset)
    success = sum(1 for r in subset if r["conclusion"] == "success")
    failure = sum(
        1
        for r in subset
        if r["conclusion"] in {"failure", "timed_out", "cancelled", "startup_failure"}
    )
    in_progress = sum(1 for r in subset if r["status"] != "completed")

    elapsed_min = max(0.0, (window_end_utc - window_start_utc).total_seconds() / 60.0)
    expected = max(1, round(elapsed_min / target_interval_min))

    gaps_min: List[float] = []
    max_gap_pair: Optional[Tuple[datetime, datetime, float]] = None
    for i in range(1, len(subset)):
        t1 = subset[i - 1]["created_at"]
        t2 = subset[i]["created_at"]
        gap = (t2 - t1).total_seconds() / 60.0
        gaps_min.append(gap)
        if max_gap_pair is None or gap > max_gap_pair[2]:
            max_gap_pair = (t1, t2, gap)

    # Tính cả khoảng trống đầu/cuối nếu thiếu nhiều lượt
    avg_gap = (sum(gaps_min) / len(gaps_min)) if gaps_min else None
    min_gap = min(gaps_min) if gaps_min else None
    max_gap = max(gaps_min) if gaps_min else None
    big_gaps = sum(1 for g in gaps_min if g > 15.0)

    # Đánh giá đạt ~10p/lần: số lượt >= 85% kỳ vọng và trung bình <= 12.0 phút
    ratio = total / expected if expected > 0 else 0.0
    is_on_track = (
        total >= max(1, int(expected * 0.85))
        and (avg_gap is None or avg_gap <= 12.0)
    )

    return {
        "total": total,
        "success": success,
        "failure": failure,
        "in_progress": in_progress,
        "expected": expected,
        "ratio": ratio,
        "avg_gap": avg_gap,
        "min_gap": min_gap,
        "max_gap": max_gap,
        "big_gaps": big_gaps,
        "max_gap_pair": max_gap_pair,
        "is_on_track": is_on_track,
    }


def format_report(
    repo: str,
    now_vn: datetime,
    today_stats: Dict,
    last24_stats: Dict,
    today_start_vn: datetime,
) -> str:
    date_label = now_vn.strftime("%d/%m/%Y")
    time_label = now_vn.strftime("%H:%M")

    if today_stats["total"] == 0:
        cycle_line = "• Chu kỳ trung bình: Chưa có lượt chạy nào"
        verdict = "❌ CHƯA ĐẠT (0 lượt chạy hôm nay)"
    else:
        if today_stats["avg_gap"] is not None:
            cycle_line = (
                f"• Chu kỳ trung bình: {today_stats['avg_gap']:.1f} phút/lần "
                f"(min {today_stats['min_gap']:.1f}p | max {today_stats['max_gap']:.1f}p)"
            )
        else:
            cycle_line = "• Chu kỳ trung bình: Mới có 1 lượt chạy"

        if today_stats["is_on_track"] and today_stats["failure"] == 0:
            verdict = "✅ ĐẠT (~10p/lần, không lỗi)"
        elif today_stats["is_on_track"]:
            verdict = f"⚠️ ĐẠT CHU KỲ (~10p/lần) nhưng có {today_stats['failure']} lượt lỗi"
        else:
            verdict = (
                f"❌ CHƯA ĐẠT (~10p/lần — thiếu "
                f"{max(0, today_stats['expected'] - today_stats['total'])} lượt)"
            )

    gap_line = (
        f"• Khoảng trống >15p: {today_stats['big_gaps']} lần"
        if today_stats["big_gaps"] > 0
        else "• Khoảng trống >15p: Không có"
    )
    if today_stats["big_gaps"] > 0 and today_stats["max_gap_pair"] is not None:
        t1, t2, g = today_stats["max_gap_pair"]
        gap_line += (
            f" (lớn nhất {g:.0f}p: "
            f"{t1.astimezone(VN_TZ).strftime('%H:%M')}–{t2.astimezone(VN_TZ).strftime('%H:%M')})"
        )

    cfg = load_config() if load_config is not None else {}
    out_state = "✅ Đã mua (ngừng báo)" if cfg.get("outbound_done") else "🟢 Đang theo dõi"
    ret_state = "✅ Đã mua (ngừng báo)" if cfg.get("return_done") else "🟢 Đang theo dõi"

    lines = [
        f"📊 BÁO CÁO CHECK VÉ HẰNG NGÀY ({date_label} – {time_label} VN)",
        "",
        f"• Hôm nay ({today_start_vn.strftime('%H:%M')} → {time_label}): "
        f"{today_stats['total']}/{today_stats['expected']} lượt "
        f"(✅ {today_stats['success']} | ❌ {today_stats['failure']})",
        cycle_line,
        gap_line,
        f"• Đánh giá: {verdict}",
        "",
        f"• 24h gần nhất: {last24_stats['total']}/{last24_stats['expected']} lượt "
        f"(✅ {last24_stats['success']} | ❌ {last24_stats['failure']})",
        "",
        "🎯 Trạng thái theo dõi:",
        f"– Chiều đi: ĐN → GL tối 02/02/2027 (Bến xe TT ĐN) — {out_state}",
        f"– Chiều về: GL → ĐN tối 10/02/2027 — {ret_state}",
        f"🔗 https://github.com/{repo}/actions",
    ]
    return "\n".join(lines)


def send_telegram(
    token: str,
    chat_id: str,
    message: str,
    reply_markup: Optional[Dict] = None,
) -> bool:
    if not token or not chat_id:
        print("Thiếu TELEGRAM_BOT_TOKEN hoặc TELEGRAM_CHAT_ID.", file=sys.stderr)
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
        print(f"Gửi Telegram thất bại: {exc}", file=sys.stderr)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Gửi báo cáo tổng lượt check Vexere hằng ngày qua Telegram"
    )
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", DEFAULT_REPO),
        help="GitHub repo (owner/name)",
    )
    parser.add_argument(
        "--workflow",
        default=DEFAULT_WORKFLOW_FILE,
        help="Tên file workflow cần thống kê (mặc định: vexere.yml)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Chỉ in báo cáo ra màn hình, không gửi Telegram",
    )
    args = parser.parse_args()

    now_utc = datetime.now(timezone.utc)
    now_vn = now_utc.astimezone(VN_TZ)
    today_start_vn = now_vn.replace(hour=0, minute=0, second=0, microsecond=0)
    today_start_utc = today_start_vn.astimezone(timezone.utc)
    last24_start_utc = now_utc - timedelta(hours=24)

    gh_token = os.environ.get("GITHUB_TOKEN", "").strip()
    runs = fetch_workflow_runs(
        repo=args.repo,
        workflow_file=args.workflow,
        since_utc=last24_start_utc,
        token=gh_token,
    )

    today_stats = summarize_window(runs, today_start_utc, now_utc)
    last24_stats = summarize_window(runs, last24_start_utc, now_utc)
    message = format_report(args.repo, now_vn, today_stats, last24_stats, today_start_vn)

    print(message)
    if args.dry_run:
        return 0

    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    keyboard = (
        build_control_keyboard(load_config(), repo=args.repo)
        if build_control_keyboard is not None and load_config is not None
        else None
    )
    if not send_telegram(tg_token, tg_chat_id, message, reply_markup=keyboard):
        return 1
    print("Đã gửi báo cáo hằng ngày tới Telegram.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
