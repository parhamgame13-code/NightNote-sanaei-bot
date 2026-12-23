# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""قالب HTML صفحه‌ی ساب — نسخه‌ی تب‌بندی‌شده (مرحله ۴/۵/۶ نقشه‌ی ارتقای ساب هوشمند).

تغییرات نسبت به نسخه‌ی قبل (تک‌صفحه‌ای):
  • صفحه به سه تب تقسیم شد: «وضعیت» (ring مصرف + نمودار روند روزانه)،
    «کانفیگ‌ها» (QR + دکمه‌های Import مستقیم به اپ‌ها + کپی/دانلود)،
    «راهنما» (متن کوتاه آموزش نصب).
  • نمودار میله‌ای مصرف روزانه با SVG خام (بدون کتابخانه‌ی JS خارجی).
  • دکمه‌های Import مستقیم (v2rayNG / Hiddify / Clash Meta / sing-box /
    Shadowrocket) که با JS ساده بر اساس UA مرورگر (اندروید/iOS) بازچینش
    می‌شوند تا اپِ محتمل‌تر بالاتر باشد؛ هیچ دکمه‌ای حذف نمی‌شود.
  • برند/رنگ از تنظیمات کسب‌وکار قابل override است (brand_color_hex).
  • دو‌زبانه (fa/en) برای برچسب‌های ثابت رابط کاربری.
"""
from __future__ import annotations

import base64
import datetime as dt
import io
import json
import math
import re
from html import escape

import qrcode
from qrcode.image.svg import SvgPathImage

from app.webserver.deeplinks import APP_META, build_import_links

# ── آیکن‌های SVG یکدست (stroke=currentColor) ──────────────────────────
_ICON_UPLOAD = '<svg viewBox="0 0 24 24"><path d="M12 20V5"/><path d="M6 11l6-6 6 6"/></svg>'
_ICON_DOWNLOAD = '<svg viewBox="0 0 24 24"><path d="M12 4v15"/><path d="M18 13l-6 6-6-6"/></svg>'
_ICON_TOTAL = '<svg viewBox="0 0 24 24"><line x1="5" y1="20" x2="5" y2="12"/><line x1="12" y1="20" x2="12" y2="5"/><line x1="19" y1="20" x2="19" y2="15"/></svg>'
_ICON_REMAIN = '<svg viewBox="0 0 24 24"><path d="M4 18a8 8 0 0 1 16 0"/><line x1="12" y1="18" x2="16" y2="12"/><circle cx="12" cy="18" r="1" fill="currentColor" stroke="none"/></svg>'
_ICON_PACKAGE = '<svg viewBox="0 0 24 24"><path d="M21 8l-9-5-9 5 9 5 9-5z"/><path d="M3 8v8l9 5 9-5V8"/><path d="M12 13v8"/></svg>'
_ICON_EXPIRE = '<svg viewBox="0 0 24 24"><path d="M6 3h12M6 21h12"/><path d="M6 3c0 6 5 6 5 9s-5 3-5 9"/><path d="M18 3c0 6-5 6-5 9s5 3 5 9"/></svg>'
_ICON_CALENDAR = '<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="16" rx="3"/><line x1="3" y1="10" x2="21" y2="10"/><line x1="8" y1="3" x2="8" y2="7"/><line x1="16" y1="3" x2="16" y2="7"/></svg>'
_ICON_COPY = '<svg viewBox="0 0 24 24"><rect x="6" y="6" width="13" height="15" rx="2"/><path d="M9 6V4.8A1.8 1.8 0 0 1 10.8 3h6.4A1.8 1.8 0 0 1 19 4.8V17"/></svg>'
_ICON_FILE = '<svg viewBox="0 0 24 24"><path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M5 21h14"/></svg>'
_ICON_CHECK = '<svg viewBox="0 0 24 24"><path d="M20 6L9 17l-5-5"/></svg>'
_ICON_SHIELD = '<svg viewBox="0 0 24 24"><path d="M12 3l8 4v5c0 5-3.5 8.5-8 9-4.5-.5-8-4-8-9V7l8-4z"/></svg>'
_ICON_CHEVRON = '<svg viewBox="0 0 24 24"><path d="M6 9l6 6 6-6"/></svg>'
_ICON_STATUS_TAB = '<svg viewBox="0 0 24 24"><path d="M3 12h4l3 8 4-16 3 8h4"/></svg>'
_ICON_CONFIGS_TAB = '<svg viewBox="0 0 24 24"><rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/></svg>'
_ICON_GUIDE_TAB = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 0 1 5 0c0 1.7-2 2-2 3.5"/><circle cx="12" cy="17" r="0.6" fill="currentColor" stroke="none"/></svg>'
_ICON_DOWNLOAD_APP = '<svg viewBox="0 0 24 24"><rect x="4" y="2" width="16" height="20" rx="3"/><line x1="10" y1="19" x2="14" y2="19"/></svg>'

_UI_TEXT = {
    "fa": {
        "sub_title": "اشتراک شما", "tab_status": "وضعیت", "tab_configs": "کانفیگ‌ها",
        "tab_guide": "راهنما", "used_of": "از", "used_suffix": "مصرف شده",
        "unlimited": "نامحدود", "usage_details": "جزئیات مصرف و انقضا",
        "total_usage": "مجموع مصرف", "remain_data": "حجم باقی‌مانده",
        "config_count": "تعداد کانفیگ‌ها", "expire_date": "تاریخ انقضا",
        "days_left": "روزهای باقی‌مانده", "scan_connect": "اسکن کن و مستقیم وصل شو",
        "copy_link": "کپی لینک اشتراک", "download_direct": "دانلود مستقیم", "copy_config": "کپی کانفیگ", "configs_list": "کانفیگ‌های شما", "remain_big": "حجم باقی‌مانده", "tagline": "اینترنت پرسرعت و پایدار، بدون قطعی ⚡️",
        "chart_title": "روند مصرف روزانه", "chart_empty": "هنوز داده‌ی کافی برای نمودار نیست",
        "import_title": "باز کردن مستقیم در اپ", "guide_title": "راهنمای اتصال",
        "guide_p1": "۱. یکی از اپ‌های زیر را نصب کنید. اگر این صفحه داخل تلگرام باز شده، اول از منوی ⋮ گزینه‌ی «باز کردن در مرورگر» را بزنید تا دکمه‌ها درست کار کنند.",
        "guide_p2": "۲. روی دکمه‌ی اپ نصب‌شده در پایین همین صفحه بزنید تا اشتراک مستقیم داخل اپ باز شود.",
        "guide_p3": "۳. اگر دکمه‌ای باز نشد، لینک اشتراک با زدن روی آن خودکار کپی می‌شود؛ داخل اپ از گزینه‌ی Import from Clipboard اضافه‌اش کنید.",
        "copied": "کپی شد", "copy_failed": "کپی نشد، دستی کپی کن",
        "status_active": "فعال", "status_expired": "منقضی‌شده",
        "status_deleted": "حذف‌شده", "status_disabled": "غیرفعال",
        "status_quota": "حجم تمام شده",
        "theme_label": "تم", "theme_night": "شب", "theme_glass": "شیشه‌ای",
        "theme_violet": "بنفش", "theme_light": "روشن", "theme_neon": "نئون",
        "inactive_notice": "این اشتراک در حال حاضر فعال نیست و کانفیگی برای اتصال ندارد. برای تمدید یا فعال‌سازی با پشتیبانی در تماس باشید.",
    },
    "en": {
        "sub_title": "Your Subscription", "tab_status": "Status", "tab_configs": "Configs",
        "tab_guide": "Guide", "used_of": "of", "used_suffix": "used",
        "unlimited": "Unlimited", "usage_details": "Usage & Expiry Details",
        "total_usage": "Total usage", "remain_data": "Remaining data",
        "config_count": "Config count", "expire_date": "Expiry date",
        "days_left": "Days left", "scan_connect": "Scan to connect instantly",
        "copy_link": "Copy subscription link", "download_direct": "Direct download", "copy_config": "Copy config", "configs_list": "Your configs", "remain_big": "Remaining data", "tagline": "Fast, stable internet with no dropouts ⚡️",
        "chart_title": "Daily usage trend", "chart_empty": "Not enough data yet for a chart",
        "import_title": "Open directly in app", "guide_title": "Connection guide",
        "guide_p1": "1. Install one of the apps below.",
        "guide_p2": "2. Tap the button for your installed app below to import instantly.",
        "guide_p3": "3. If a button does not open the app, the subscription link is copied automatically; add it inside the app via Import from Clipboard.",
        "copied": "Copied", "copy_failed": "Copy failed, copy manually",
        "status_active": "Active", "status_expired": "Expired",
        "status_deleted": "Deleted", "status_disabled": "Disabled",
        "status_quota": "Quota exhausted",
        "theme_label": "Theme", "theme_night": "Night", "theme_glass": "Glass",
        "theme_violet": "Violet", "theme_light": "Light", "theme_neon": "Neon",
        "inactive_notice": "This subscription is not currently active and has no configs to connect with. Please contact support to renew or reactivate.",
    },
}


def _qr_data_uri(data: str) -> str:
    # SVG به‌جای PNG: وابستگی Pillow حذف می‌شود (آسیب‌پذیری CVE-2026-137940
    # در Pillow<=13.0.0 و نبود نسخه‌ی اصلاح‌شده روی PyPI، CI را قرمز کرده بود).
    img = qrcode.make(data, border=2, image_factory=SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"data:image/svg+xml;base64,{b64}"


def _fmt_gb(value_bytes: int) -> str:
    return f"{value_bytes / (1024 ** 3):.2f}"


def _fmt_size(value_bytes: int) -> str:
    """نمایش هوشمند حجم: کمتر از ۱ گیگ را به مگابایت نشان می‌دهد (برای تست‌های
    رایگان با سقف چند صد مگابایتی که با گرد کردن به گیگ می‌شدند ۰.۰۰)."""
    gb = value_bytes / (1024 ** 3)
    if gb < 1:
        return f"{value_bytes / (1024 ** 2):.0f} MB"
    return f"{gb:.2f} GB"


def _fmt_date(d: dt.datetime | None) -> str:
    if not d:
        return "نامحدود"
    return d.strftime("%Y-%m-%d %H:%M")


def _build_chart_svg(history: list[dict], accent: str, accent2: str, sub_color: str) -> str:
    """نمودار میله‌ای ساده‌ی SVG برای مصرف روزانه. history: [{"date","gb"}, ...]
    (خروجی provisioning.get_traffic_history). اگر کمتر از ۲ نقطه‌ی داده
    وجود داشته باشد، رشته‌ی خالی برمی‌گرداند (چارت رسم نمی‌شود)."""
    if not history or len(history) < 2:
        return ""
    values = [max(0.0, h.get("gb") or 0.0) for h in history]
    max_v = max(values) or 1.0
    n = len(values)
    width, height = 280, 110
    pad_bottom = 18
    bar_gap = 6
    bar_w = (width - bar_gap * (n - 1)) / n if n else width
    bars = []
    for i, v in enumerate(values):
        bar_h = (v / max_v) * (height - pad_bottom - 6) if max_v else 0
        x = i * (bar_w + bar_gap)
        y = height - pad_bottom - bar_h
        bars.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{max(bar_h, 2):.1f}" '
            f'rx="3" fill="url(#chartGrad)"><title>{escape(history[i]["date"])}: {v:.2f} GB</title></rect>'
        )
    baseline_y = height - pad_bottom
    return f'''<svg viewBox="0 0 {width} {height}" class="chart-svg">
  <defs>
    <linearGradient id="chartGrad" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="var(--accent)"/>
      <stop offset="100%" stop-color="var(--accent2)"/>
    </linearGradient>
  </defs>
  <line x1="0" y1="{baseline_y}" x2="{width}" y2="{baseline_y}" stroke="{sub_color}" stroke-opacity="0.25" stroke-width="1"/>
  {''.join(bars)}
</svg>'''


def _build_import_buttons_html(sub_url: str, brand: str, ui: dict) -> str:
    links = build_import_links(sub_url, brand)
    if not links:
        return ""
    btns = []
    for key, url in links.items():
        meta = APP_META.get(key, {"label": key, "platform": "both"})
        safe_url = escape(url)
        safe_label = escape(meta["label"])
        btns.append(
            f'<a class="import-btn" data-platform="{meta["platform"]}" href="{safe_url}" onclick="copyLink()">'
            f'{_ICON_DOWNLOAD_APP}<span>{safe_label}</span></a>'
        )
    return (
        f'<div class="import-section"><div class="section-title">{ui["import_title"]}</div>'
        f'<div class="import-grid">{"".join(btns)}</div></div>'
    )


def render_sub_page(*, brand: str, sub_url: str, status: str, total_gb: int,
                     expire_at: dt.datetime | None, traffic: dict | None,
                     configs_count: int, lang: str = "fa", configs: list[str] | None = None,
                     history: list[dict] | None = None,
                     brand_color_hex: str | None = None) -> str:
    if lang not in _UI_TEXT:
        lang = "fa"
    ui = _UI_TEXT[lang]
    is_rtl = lang == "fa"
    is_active = status == "active"
    qr = _qr_data_uri(sub_url) if is_active else ""
    safe_url = escape(sub_url)
    safe_brand = escape(brand or "My VPN")
    # فقط hex معتبر؛ escape به‌تنهایی جلوی تزریق CSS را نمی‌گیرد
    accent = (brand_color_hex if brand_color_hex and
              re.fullmatch(r"#[0-9a-fA-F]{3,8}", brand_color_hex.strip())
              else "#9aafc2")
    accent2 = accent

    # مقدار زنده‌ای که از پنل می‌گیریم (traffic) منبع درستیه، نه فیلد محلی total_gb —
    # چون بعضی سرویس‌ها (مثل تست رایگان با سقف MB) توی دیتابیس ما total_gb=0
    # ذخیره می‌شوند در حالی که واقعاً سقف محدودی روی پنل دارند.
    live_total = traffic.get("total") if traffic else 0
    used_bytes = traffic["used"] if traffic else 0
    used_gb = _fmt_size(used_bytes)
    upload_str = _fmt_size(traffic["up"]) if traffic else "0 MB"
    download_str = _fmt_size(traffic["down"]) if traffic else "0 MB"

    is_unlimited = False
    used_pct = 0
    if live_total:
        total_str = _fmt_size(live_total)
        remain_bytes = max(0, live_total - used_bytes)
        remain_str = _fmt_size(remain_bytes)
        used_pct = max(0, min(100, round((used_bytes / live_total) * 100)))
    elif total_gb:
        total_str = f"{total_gb} GB"
        remain_str = "—"
        used_pct = max(0, min(100, round((used_bytes / (total_gb * 1024 ** 3)) * 100))) if total_gb else 0
    else:
        total_str = ui["unlimited"]
        remain_str = ui["unlimited"]
        is_unlimited = True

    days_left_str = ui["unlimited"]
    days_left_val = None
    if expire_at:
        # expire_at از دیتابیس معمولاً naive برمی‌گردد (SQLite تایم‌زون رو نگه
        # نمی‌داره) اما مقداری که هنگام ساخت سرویس ذخیره شده، UTC بوده
        # (dt.datetime.now(dt.timezone.utc))؛ پس اگر tzinfo نداشت باید آن را
        # UTC در نظر بگیریم، نه ساعت محلی سرور.
        exp_utc = expire_at if expire_at.tzinfo else expire_at.replace(tzinfo=dt.UTC)
        now_utc = dt.datetime.now(dt.UTC)
        days_left_val = (exp_utc - now_utc).days
        days_left_str = f"{days_left_val} {'روز' if is_rtl else 'days'}" if days_left_val >= 0 else ("منقضی‌شده" if is_rtl else "Expired")

    # هندسه‌ی ring مصرف
    ring_r = 52
    ring_circ = round(2 * math.pi * ring_r, 2)
    ring_pct = 100 if is_unlimited else used_pct
    ring_offset = round(ring_circ * (1 - ring_pct / 100), 2)

    status_meta = {
        "active":   (ui["status_active"], "#22c55e", "#22c55e"),
        "expired":  (ui["status_expired"], "#ef4444", "#ef4444"),
        "deleted":  (ui["status_deleted"], "#64748b", "#64748b"),
        "disabled": (ui["status_disabled"], "#f97316", "#f97316"),
        "quota":    (ui["status_quota"], "#ef4444", "#ef4444"),
    }
    status_text, status_dot, status_ring = status_meta.get(status, (escape(status), "#94a3b8", "#94a3b8"))
    low_data_warn = (not is_unlimited) and used_pct >= 90 and status == "active"
    expiring_soon = (days_left_val is not None) and 0 <= days_left_val <= 3 and status == "active"

    chart_svg = _build_chart_svg(history or [], accent, accent2, "#94a3b8")
    chart_block = (
        f'<div class="chart-section"><div class="section-title">{ui["chart_title"]}</div>{chart_svg}</div>'
        if chart_svg else
        f'<div class="chart-section chart-empty">{ui["chart_empty"]}</div>'
    )

    import_buttons_html = (_build_import_buttons_html(sub_url, brand or "NightNote", ui)
                           if is_active else "")
    inactive_notice_html = ("" if is_active else
        f'<div class="inactive-notice">{escape(ui["inactive_notice"])}</div>')

    # لیست کانفیگ‌ها با دکمه کپی تکی (فقط سرویس فعال؛ نام از fragment لینک)
    configs_html = ""
    if is_active and configs:
        from urllib.parse import unquote, urlsplit
        rows = []
        for idx, cfg in enumerate(configs):
            frag = unquote(urlsplit(cfg).fragment or "")
            name = escape(frag) if frag else f"{'کانفیگ' if is_rtl else 'Config'} {idx + 1}"
            proto = escape(cfg.split("://", 1)[0].upper()) if "://" in cfg else ""
            rows.append(
                f'<div class="config-row"><div class="config-meta">'
                f'<span class="config-name">{name}</span>'
                f'<span class="config-proto">{proto}</span></div>'
                f'<button class="config-copy" onclick="copyConfig({idx})">'
                f'{_ICON_COPY}<span>{ui["copy_config"]}</span></button></div>'
            )
        configs_html = (
            f'<div class="configs-section"><div class="section-title">{ui["configs_list"]}</div>'
            f'{"".join(rows)}</div>'
        )
    configs_js = json.dumps(configs or []).replace("<", "\\u003c")

    dir_attr = "rtl" if is_rtl else "ltr"

    return f"""<!DOCTYPE html>
<html lang="{lang}" dir="{dir_attr}" data-theme="night">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
<script>
  (function() {{
    try {{
      var saved = window.localStorage.getItem('nightnote-sub-theme');
      if (['night', 'glass', 'violet', 'light', 'neon'].indexOf(saved) !== -1) {{
        document.documentElement.setAttribute('data-theme', saved);
      }}
    }} catch (e) {{}}
  }})();
</script>
<title>{safe_brand} — {ui['sub_title']}</title>
<link rel="preconnect" href="https://cdn.jsdelivr.net">
<link href="https://cdn.jsdelivr.net/gh/rastikerdar/vazirmatn@v33.003/Vazirmatn-font-face.css" rel="stylesheet">
<style>
  :root {{
    --glass-bg: rgba(17,19,34,0.72);
    --glass-border: rgba(148,140,255,0.16);
    --glass-hi: rgba(255,255,255,0.14);
    --text: #f4f5fb;
    --sub: #9aa3c0;
    --accent: {accent};
    --accent2: {accent2};
    --bg1: #05060f;
    --bg2: #141b3d;
    --bg3: #2a1145;
    --chip-bg: rgba(255,255,255,0.045);
    --chip-border: rgba(148,140,255,0.12);
    --shadow: 0 30px 80px -18px rgba(0,0,0,0.75);
    --track: rgba(148,163,184,0.18);
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --glass-bg: rgba(20,22,34,0.62);
      --glass-border: rgba(255,255,255,0.10);
      --glass-hi: rgba(255,255,255,0.16);
      --text: #f1f5f9;
      --sub: #97a3b8;
      --bg1: #05060c;
      --bg2: #0a1024;
      --bg3: #170b28;
      --chip-bg: rgba(255,255,255,0.05);
      --chip-border: rgba(255,255,255,0.07);
      --shadow: 0 24px 70px -10px rgba(0,0,0,0.6);
      --track: rgba(148,163,184,0.16);
    }}
  }}
  * {{ box-sizing: border-box; -webkit-tap-highlight-color: transparent; }}
  html, body {{ height: 100%; }}
  body {{
    margin: 0; min-height: 100vh; font-family: 'Vazirmatn', 'Segoe UI', Tahoma, sans-serif;
    background:
      radial-gradient(circle at 14% 10%, var(--bg2), transparent 42%),
      radial-gradient(circle at 88% 88%, var(--bg3), transparent 44%),
      var(--bg1);
    color: var(--text); display: flex; align-items: center; justify-content: center;
    padding: 28px 18px; position: relative; overflow-x: hidden;
    overflow-y: auto; -webkit-overflow-scrolling: touch;
  }}
  .orb {{
    position: fixed; border-radius: 50%; filter: blur(46px);
    opacity: 0.35; z-index: 0; pointer-events: none;
    transform: translateZ(0);
  }}
  .orb.a {{ width: 220px; height: 220px; background: var(--accent); top: -60px; {"right" if is_rtl else "left"}: -60px; }}
  .orb.b {{ width: 190px; height: 190px; background: var(--accent2); bottom: -50px; {"left" if is_rtl else "right"}: -50px; }}
  @media (prefers-reduced-motion: reduce) {{
    .card, .badge-wrap, .ring-section, .qr-section, .stat-grid, .info, .ring-fill, .dot {{ animation: none !important; }}
  }}
  @keyframes rise {{
    from {{ opacity: 0; transform: translateY(14px); }}
    to {{ opacity: 1; transform: translateY(0); }}
  }}
  @keyframes ringIn {{
    from {{ stroke-dashoffset: {ring_circ}; }}
    to {{ stroke-dashoffset: {ring_offset}; }}
  }}
  @keyframes pulse {{
    0% {{ box-shadow: 0 0 0 0 {status_dot}88; }}
    70% {{ box-shadow: 0 0 0 7px transparent; }}
    100% {{ box-shadow: 0 0 0 0 transparent; }}
  }}
  .card {{
    position: relative; z-index: 1;
    width: 100%; max-width: 400px;
    background: var(--glass-bg);
    border: 1px solid var(--glass-border);
    backdrop-filter: blur(16px) saturate(140%);
    -webkit-backdrop-filter: blur(16px) saturate(140%);
    border-radius: 26px;
    padding: 26px 22px 20px;
    box-shadow: var(--shadow);
    animation: rise 0.55s cubic-bezier(.2,.7,.3,1) both;
  }}
  .card::before {{
    content: ""; position: absolute; inset: 0; border-radius: inherit; padding: 1px;
    background: linear-gradient(135deg, var(--glass-hi), transparent 40%);
    -webkit-mask: linear-gradient(#fff 0 0) content-box, linear-gradient(#fff 0 0);
    -webkit-mask-composite: xor; mask-composite: exclude;
    pointer-events: none; opacity: 0.6;
  }}
  .brand-row {{ display: flex; align-items: center; justify-content: center; gap: 9px; margin-bottom: 12px; }}
  .brand-mark {{
    width: 30px; height: 30px; border-radius: 9px; flex: none;
    background: linear-gradient(135deg, var(--accent), var(--accent2));
    display: flex; align-items: center; justify-content: center;
    box-shadow: 0 4px 14px rgba(99,102,241,0.4);
  }}
  .brand-mark svg {{ width: 16px; height: 16px; stroke: #fff; fill: none; stroke-width: 2.1; stroke-linecap: round; stroke-linejoin: round; }}
  h1 {{ font-size: 19px; margin: 0; text-align: center; font-weight: 800; letter-spacing: -0.2px; color: var(--text); }}
  .badge-wrap {{ display: flex; justify-content: center; margin-bottom: 16px; animation: rise 0.55s 0.05s cubic-bezier(.2,.7,.3,1) both; }}
  .badge {{
    display: inline-flex; align-items: center; gap: 7px;
    padding: 6px 15px 6px 12px; border-radius: 999px; font-size: 12.5px; font-weight: 700;
    background: var(--chip-bg); border: 1px solid var(--chip-border);
    color: {status_ring};
  }}
  .dot {{ width: 7px; height: 7px; border-radius: 50%; background: {status_dot}; animation: pulse 2.2s ease-out infinite; }}

  /* ── تب‌بندی ────────────────────────────────────────────────────── */
  .tab-nav {{
    display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px;
    background: var(--chip-bg); border: 1px solid var(--chip-border);
    border-radius: 14px; padding: 5px; margin-bottom: 18px;
  }}
  .tab-btn {{
    display: flex; align-items: center; justify-content: center; gap: 6px;
    padding: 9px 4px; border-radius: 10px; border: none; background: transparent;
    color: var(--sub); font-family: inherit; font-size: 12px; font-weight: 700;
    cursor: pointer; transition: background 0.2s ease, color 0.2s ease;
  }}
  .tab-btn svg {{ width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 2.1; stroke-linecap: round; stroke-linejoin: round; flex: none; }}
  .tab-btn.active {{ background: linear-gradient(90deg, var(--accent), var(--accent2)); color: #fff; box-shadow: 0 6px 16px -4px rgba(99,102,241,0.5); }}
  .tab-panel {{ display: none; animation: rise 0.4s cubic-bezier(.2,.7,.3,1) both; }}
  .tab-panel.active {{ display: block; }}

  .ring-section {{ display: flex; justify-content: center; margin-bottom: 6px; }}
  .ring-wrap {{ position: relative; width: 148px; height: 148px; }}
  .ring-wrap svg {{ width: 100%; height: 100%; transform: rotate(-90deg); }}
  .ring-track {{ fill: none; stroke: var(--track); stroke-width: 11; }}
  .ring-fill {{
    fill: none; stroke: url(#ringGrad); stroke-width: 11; stroke-linecap: round;
    stroke-dasharray: {ring_circ}; stroke-dashoffset: {ring_offset};
    animation: ringIn 1s 0.15s cubic-bezier(.3,.8,.4,1) both;
  }}
  .ring-center {{
    position: absolute; inset: 0; display: flex; flex-direction: column;
    align-items: center; justify-content: center; text-align: center;
  }}
  .ring-pct {{ font-size: 24px; font-weight: 800; line-height: 1; }}
  .ring-pct span {{ font-size: 12px; font-weight: 600; color: var(--sub); }}
  .ring-sub {{ font-size: 10.5px; color: var(--sub); margin-top: 4px; }}
  .usage-label {{ font-size: 12.5px; color: var(--sub); text-align: center; margin: 10px 0 18px; }}
  .usage-label b {{ color: var(--text); font-weight: 700; }}

  .section-title {{ font-size: 12.5px; font-weight: 700; color: var(--sub); margin: 0 0 10px 2px; }}

  .chart-section {{ margin-bottom: 16px; }}
  .chart-section.chart-empty {{
    text-align: center; font-size: 12px; color: var(--sub);
    background: var(--chip-bg); border: 1px solid var(--chip-border);
    border-radius: 14px; padding: 22px 10px;
  }}
  .chart-svg {{ width: 100%; height: auto; display: block; }}

  .qr-section {{ display: flex; flex-direction: column; align-items: center; margin-bottom: 20px; }}
  .qr-frame {{
    padding: 3px; border-radius: 20px;
    background: linear-gradient(135deg, var(--accent), var(--accent2));
  }}
  .qr-frame img {{
    display: block; width: 150px; height: 150px; border-radius: 17px; padding: 10px;
    background: #fff;
  }}
  .qr-caption {{ font-size: 11.5px; color: var(--sub); margin-top: 9px; }}

  .stat-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 10px; }}
  .stat-card {{
    background: var(--chip-bg); border: 1px solid var(--chip-border); border-radius: 16px;
    padding: 13px 12px; display: flex; flex-direction: column; gap: 8px;
  }}
  .stat-icon {{
    width: 26px; height: 26px; border-radius: 8px; display: flex; align-items: center; justify-content: center;
  }}
  .stat-icon.up {{ background: rgba(99,102,241,0.14); color: var(--accent); }}
  .stat-icon.down {{ background: rgba(6,182,212,0.14); color: var(--accent2); }}
  .stat-icon svg {{ width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 2.1; stroke-linecap: round; stroke-linejoin: round; }}
  .stat-label {{ font-size: 11px; color: var(--sub); }}
  .stat-value {{ font-size: 14.5px; font-weight: 800; }}

  .info {{ background: var(--chip-bg); border: 1px solid var(--chip-border);
           border-radius: 16px; padding: 0; margin-bottom: 6px; overflow: hidden; }}
  .info summary {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 13px 14px; font-size: 13px; font-weight: 700; color: var(--sub);
    cursor: pointer; list-style: none; -webkit-tap-highlight-color: transparent;
  }}
  .info summary::-webkit-details-marker {{ display: none; }}
  .info summary::marker {{ content: ""; }}
  .info summary .label {{ display: flex; align-items: center; gap: 9px; }}
  .info summary .ic {{ width: 17px; height: 17px; flex: none; }}
  .info summary .ic svg {{ width: 100%; height: 100%; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }}
  .info summary .chev {{ width: 15px; height: 15px; flex: none; transition: transform 0.2s ease; }}
  .info summary .chev svg {{ width: 100%; height: 100%; fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }}
  .info[open] summary .chev {{ transform: rotate(180deg); }}
  .info[open] summary {{ border-bottom: 1px solid var(--chip-border); }}
  .info .rows-wrap {{ padding: 2px 14px 4px; }}
  .row {{
    display: flex; align-items: center; justify-content: space-between;
    padding: 11px 0; border-bottom: 1px solid var(--chip-border); font-size: 13.5px;
  }}
  .row:last-of-type {{ border-bottom: none; }}
  .row .label {{ color: var(--sub); display: flex; align-items: center; gap: 9px; }}
  .row .label .ic {{ width: 17px; height: 17px; color: var(--sub); flex: none; }}
  .row .label .ic svg {{ width: 100%; height: 100%; fill: none; stroke: currentColor; stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }}
  .row .value {{ font-weight: 700; }}
  .row .value.warn {{ color: #f59e0b; }}

  .import-section {{ margin-bottom: 18px; }}
  .import-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }}
  .import-btn {{
    display: flex; align-items: center; gap: 8px; padding: 11px 12px;
    background: var(--chip-bg); border: 1px solid var(--chip-border); border-radius: 13px;
    color: var(--text); font-size: 12.5px; font-weight: 700; text-decoration: none;
    transition: transform 0.15s ease, border-color 0.15s ease;
  }}
  .import-btn svg {{ width: 16px; height: 16px; fill: none; stroke: var(--accent); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; flex: none; }}
  .import-btn:active {{ transform: scale(0.96); }}
  .import-btn.preferred {{ border-color: var(--accent); order: -1; }}

  .guide-section {{ font-size: 13.5px; line-height: 2.1; color: var(--text); margin-bottom: 14px; }}
  .guide-section p {{ margin: 0 0 4px; }}

  .btn {{
    display: flex; align-items: center; justify-content: center; gap: 8px;
    width: 100%; text-align: center; padding: 13.5px;
    border-radius: 15px; margin-top: 10px; text-decoration: none;
    background: linear-gradient(90deg, var(--accent), var(--accent2));
    color: #fff; font-weight: 700; font-size: 14.5px; border: none; cursor: pointer;
    font-family: inherit; transition: transform 0.15s ease, box-shadow 0.15s ease, opacity 0.15s ease;
    box-shadow: 0 10px 24px -6px rgba(99,102,241,0.5);
  }}
  .btn svg {{ width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }}
  .btn:active {{ transform: scale(0.97); }}
  .btn.secondary {{
    background: var(--chip-bg); color: var(--text); border: 1px solid var(--chip-border);
    box-shadow: none;
  }}
  .inactive-notice {{ background: rgba(239,68,68,0.12); border: 1px solid rgba(239,68,68,0.35); color: var(--text); border-radius: 14px; padding: 13px 15px; font-size: 13px; line-height: 1.9; margin-bottom: 16px; text-align: center; }}
  .footer {{ text-align: center; font-size: 11px; color: var(--sub); margin-top: 18px; }}
  .footer b {{ background: linear-gradient(90deg, var(--accent), var(--accent2)); -webkit-background-clip: text; background-clip: text; color: transparent; }}

  .toast {{
    position: fixed; left: 50%; bottom: 26px; transform: translateX(-50%) translateY(20px);
    background: var(--text); color: var(--bg1); font-size: 13px; font-weight: 700;
    padding: 11px 20px; border-radius: 999px; opacity: 0; pointer-events: none;
    transition: opacity 0.25s ease, transform 0.25s ease; z-index: 10;
    display: flex; align-items: center; gap: 7px; box-shadow: 0 10px 30px rgba(0,0,0,0.25);
  }}
  .toast svg {{ width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 2.3; stroke-linecap: round; stroke-linejoin: round; }}
  .toast.show {{ opacity: 1; transform: translateX(-50%) translateY(0); }}

  @media (max-width: 360px) {{
    .card {{ padding: 22px 16px 18px; }}
    .ring-wrap {{ width: 132px; height: 132px; }}
    .import-grid {{ grid-template-columns: 1fr; }}
  }}

  .tagline {{ text-align: center; font-size: 12.5px; color: var(--sub); margin: -4px 0 14px; }}
  .hero-stats {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 14px; }}
  .hero-stat {{ background: linear-gradient(150deg, rgba(99,102,241,0.16), rgba(6,182,212,0.08)); border: 1px solid var(--chip-border); border-radius: 16px; padding: 13px 12px; text-align: center; }}
  .hero-stat .v {{ font-size: 17px; font-weight: 800; }}
  .hero-stat .l {{ font-size: 11px; color: var(--sub); margin-top: 3px; }}
  .progress-wrap {{ margin: 2px 0 16px; }}
  .progress-track {{ height: 10px; border-radius: 999px; background: var(--track); overflow: hidden; }}
  .progress-fill {{ height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--accent), var(--accent2)); transition: width 0.8s cubic-bezier(.3,.8,.4,1); }}
  .progress-labels {{ display: flex; justify-content: space-between; font-size: 11px; color: var(--sub); margin-top: 6px; }}
  .configs-section {{ margin-bottom: 16px; }}
  .config-row {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; background: var(--chip-bg); border: 1px solid var(--chip-border); border-radius: 14px; padding: 11px 12px; margin-bottom: 8px; }}
  .config-meta {{ display: flex; flex-direction: column; gap: 2px; min-width: 0; }}
  .config-name {{ font-size: 13px; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .config-proto {{ font-size: 10.5px; color: var(--sub); letter-spacing: 0.4px; }}
  .config-copy {{ display: inline-flex; align-items: center; gap: 6px; flex: none; padding: 8px 12px; border-radius: 10px; border: 1px solid var(--chip-border); background: linear-gradient(90deg, var(--accent), var(--accent2)); color: #fff; font-family: inherit; font-size: 12px; font-weight: 700; cursor: pointer; }}
  .config-copy svg {{ width: 14px; height: 14px; fill: none; stroke: currentColor; stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round; }}
  .config-copy:active {{ transform: scale(0.95); }}

  /* ── Night / editorial redesign ─────────────────────────────────── */
  :root {{
    --glass-bg: #11151a; --glass-border: #29313a; --glass-hi: rgba(255,255,255,0.06);
    --text: #edf1f5; --sub: #98a3af; --bg1: #090c10; --bg2: #090c10; --bg3: #090c10;
    --chip-bg: #171d24; --chip-border: #29313a; --shadow: 0 24px 70px rgba(0,0,0,0.42);
    --track: #29313a;
    --page-bg: #090c10; --on-accent: #10151b;
    --tab-bg: #0c1015; --tab-border: #252d36; --tab-text: #8d99a6;
    --section: #c1cbd4; --guide: #d7dee5; --footer: #687481;
    --preferred-bg: rgba(154,175,194,.08); --card-radius: 22px;
    --card-blur: none; --orb-display: none; --orb-opacity: .35;
    --orb-a: var(--accent); --orb-b: var(--accent2);
    --btn-bg: var(--accent); --btn-shadow: none;
    --badge-bg: rgba(34,197,94,.08); --badge-border: rgba(34,197,94,.18);
  }}
  body {{ background: var(--page-bg); padding: 32px 16px; transition: background .35s ease, color .35s ease; }}
  .orb {{ display: var(--orb-display); opacity: var(--orb-opacity); }}
  .orb.a {{ background: var(--orb-a); }}
  .orb.b {{ background: var(--orb-b); }}
  .card {{
    max-width: 460px; padding: 28px 25px 22px; background: var(--glass-bg);
    border: 1px solid var(--glass-border); border-radius: var(--card-radius);
    box-shadow: var(--shadow);
    backdrop-filter: var(--card-blur); -webkit-backdrop-filter: var(--card-blur);
    transition: background .35s ease, border-color .35s ease, box-shadow .35s ease;
  }}
  .card::before {{ display: none; }}
  .brand-row {{ justify-content: flex-start; margin-bottom: 8px; }}
  .brand-mark {{ width: 34px; height: 34px; border-radius: 10px; background: var(--accent); box-shadow: none; }}
  .brand-mark svg {{ stroke: var(--on-accent); }}
  h1 {{ text-align: start; font-size: 20px; letter-spacing: 0; }}
  .tagline {{ text-align: start; margin: 0 0 17px; font-size: 12px; }}
  .badge-wrap {{ justify-content: flex-start; margin-bottom: 18px; }}
  .badge {{ padding: 5px 11px; border-radius: 8px; background: var(--badge-bg); border: 1px solid var(--badge-border); font-size: 11.5px; }}
  .dot {{ width: 6px; height: 6px; }}
  .tab-nav {{ gap: 3px; padding: 4px; margin-bottom: 20px; border-radius: 12px; background: var(--tab-bg); border: 1px solid var(--tab-border); }}
  .tab-btn {{ min-height: 39px; border-radius: 9px; font-size: 12px; color: var(--tab-text); }}
  .tab-btn.active {{ color: var(--on-accent); background: var(--btn-bg); box-shadow: var(--btn-shadow); }}
  .tab-btn.active svg {{ stroke: var(--on-accent); }}
  .ring-section {{ margin: 2px 0 4px; }}
  .ring-wrap {{ width: 138px; height: 138px; }}
  .ring-track {{ stroke: var(--track); }}
  .ring-fill {{ stroke: var(--accent); }}
  .ring-pct {{ font-size: 27px; }}
  .usage-label {{ margin: 8px 0 18px; font-size: 12px; }}
  .progress-track {{ height: 7px; background: var(--track); }}
  .progress-fill {{ background: var(--accent); }}
  .progress-labels {{ font-size: 10.5px; }}
  .hero-stats {{ gap: 8px; margin-bottom: 10px; }}
  .hero-stat {{ padding: 13px 11px; text-align: start; background: var(--chip-bg); border: 1px solid var(--chip-border); border-radius: 13px; }}
  .hero-stat .v {{ font-size: 15px; }}
  .hero-stat .l {{ font-size: 10.5px; }}
  .stat-grid {{ gap: 8px; }}
  .stat-card {{ background: var(--chip-bg); border: 1px solid var(--chip-border); border-radius: 13px; }}
  .stat-icon.up, .stat-icon.down {{ color: var(--accent); }}
  .chart-section.chart-empty, .info, .config-row, .import-btn {{ background: var(--chip-bg); border: 1px solid var(--chip-border); border-radius: 12px; }}
  .section-title {{ color: var(--section); font-size: 12px; }}
  .info summary {{ color: var(--section); }}
  .info[open] summary {{ border-bottom-color: var(--chip-border); }}
  .row {{ border-bottom-color: var(--chip-border); }}
  .import-grid {{ gap: 7px; }}
  .import-btn {{ min-height: 43px; font-size: 12px; transition: border-color .15s ease, background .15s ease; }}
  .import-btn svg {{ stroke: var(--accent); }}
  .import-btn.preferred {{ order: -1; border-color: var(--accent); background: var(--preferred-bg); }}
  .btn {{ border-radius: 11px; background: var(--btn-bg); color: var(--on-accent); box-shadow: var(--btn-shadow); font-size: 13.5px; }}
  .btn.secondary {{ background: var(--chip-bg); color: var(--text); border: 1px solid var(--chip-border); }}
  .config-row {{ padding: 12px; }}
  .config-copy {{ border-radius: 9px; border: 0; background: var(--btn-bg); color: var(--on-accent); }}
  .qr-frame {{ padding: 8px; border-radius: 14px; background: #fff; }}
  .qr-frame img {{ border-radius: 6px; }}
  .qr-caption {{ color: var(--sub); }}
  .guide-section {{ color: var(--guide); }}
  .footer {{ margin-top: 20px; color: var(--footer); }}
  .footer b {{ color: var(--accent); background: none; }}
  .toast {{ border-radius: 10px; }}
  @media (max-width: 420px) {{
    body {{ padding: 12px 10px; align-items: flex-start; }}
    .card {{ padding: 22px 17px 18px; border-radius: 18px; }}
    .ring-wrap {{ width: 130px; height: 130px; }}
  }}
  @media (prefers-reduced-motion: reduce) {{
    *, *::before, *::after {{ animation-duration: .01ms !important; transition-duration: .01ms !important; }}
  }}

  /* ── تم‌های قابل انتخاب ─────────────────────────────────────────── */
  .theme-switch {{ display: flex; align-items: center; gap: 6px; margin: 0 0 14px; }}
  .theme-switch .theme-label {{ font-size: 11px; font-weight: 700; color: var(--sub); flex: none; }}
  .theme-btn {{
    flex: 1; min-height: 32px; padding: 6px 2px; border-radius: 999px;
    background: var(--chip-bg); border: 1px solid var(--chip-border);
    color: var(--sub); font-family: inherit; font-size: 11px; font-weight: 700;
    cursor: pointer; white-space: nowrap;
    transition: background .2s ease, color .2s ease, border-color .2s ease;
  }}
  .theme-btn.active {{ background: var(--btn-bg); border-color: transparent; color: var(--on-accent); box-shadow: var(--btn-shadow); }}
  .theme-btn:active {{ transform: scale(.96); }}

  /* شیشه‌ای / لیکوئید: glassmorphism کامل */
  html[data-theme="glass"] {{
    --accent: #38bdf8; --accent2: #e879f9; --on-accent: #ffffff;
    --text: #ffffff; --sub: rgba(255,255,255,.80);
    --glass-bg: rgba(255,255,255,.14); --glass-border: rgba(255,255,255,.38);
    --glass-hi: rgba(255,255,255,.55);
    --chip-bg: rgba(255,255,255,.16); --chip-border: rgba(255,255,255,.28);
    --bg1: #312e81; --bg2: #7c3aed; --bg3: #db2777;
    --page-bg: linear-gradient(135deg, #4f46e5 0%, #9333ea 38%, #db2777 72%, #0891b2 115%);
    --tab-bg: rgba(255,255,255,.16); --tab-border: rgba(255,255,255,.30);
    --tab-text: rgba(255,255,255,.82); --track: rgba(255,255,255,.32);
    --section: #ffffff; --guide: rgba(255,255,255,.94); --footer: rgba(255,255,255,.78);
    --preferred-bg: rgba(255,255,255,.26); --card-radius: 28px;
    --card-blur: blur(22px) saturate(165%);
    --shadow: 0 30px 80px -18px rgba(30,10,80,.55);
    --orb-display: block; --orb-opacity: .55; --orb-a: #f472b6; --orb-b: #22d3ee;
    --btn-bg: linear-gradient(90deg, var(--accent), var(--accent2));
    --btn-shadow: 0 10px 24px -8px rgba(56,189,248,.65);
    --badge-bg: rgba(255,255,255,.20); --badge-border: rgba(255,255,255,.35);
  }}
  html[data-theme="glass"] .card::before {{ display: block; opacity: .85; }}
  html[data-theme="glass"] .brand-mark {{ background: linear-gradient(135deg, var(--accent), var(--accent2)); }}
  html[data-theme="glass"] .ring-fill {{ stroke: url(#ringGrad); }}
  html[data-theme="glass"] .progress-fill {{ background: linear-gradient(90deg, var(--accent), var(--accent2)); }}
  html[data-theme="glass"] .hero-stat, html[data-theme="glass"] .stat-card,
  html[data-theme="glass"] .info, html[data-theme="glass"] .config-row,
  html[data-theme="glass"] .import-btn, html[data-theme="glass"] .chart-section.chart-empty {{
    backdrop-filter: blur(14px) saturate(150%); -webkit-backdrop-filter: blur(14px) saturate(150%);
  }}

  /* بنفش شبانه */
  html[data-theme="violet"] {{
    --accent: #a78bfa; --accent2: #6366f1; --on-accent: #ffffff;
    --text: #f3efff; --sub: #b7a8e0;
    --glass-bg: rgba(32,22,64,.58); --glass-border: rgba(167,139,250,.30);
    --glass-hi: rgba(196,181,253,.35);
    --chip-bg: rgba(167,139,250,.10); --chip-border: rgba(167,139,250,.22);
    --bg1: #0b0618; --bg2: #2a165e; --bg3: #170b38;
    --page-bg: radial-gradient(circle at 15% 8%, #3b1d7a, transparent 46%), radial-gradient(circle at 88% 92%, #1e1b6e, transparent 48%), #0b0618;
    --tab-bg: rgba(22,14,50,.65); --tab-border: rgba(167,139,250,.24);
    --tab-text: #a794d8; --track: rgba(167,139,250,.22);
    --section: #ddd2ff; --guide: #e4dcff; --footer: #8d7cc0;
    --preferred-bg: rgba(167,139,250,.16); --card-radius: 24px;
    --card-blur: blur(16px) saturate(145%);
    --shadow: 0 28px 75px -16px rgba(20,5,60,.75);
    --orb-display: block; --orb-opacity: .38; --orb-a: #8b5cf6; --orb-b: #3b82f6;
    --btn-bg: linear-gradient(90deg, var(--accent2), var(--accent));
    --btn-shadow: 0 10px 26px -8px rgba(124,58,237,.65);
    --badge-bg: rgba(34,197,94,.12); --badge-border: rgba(34,197,94,.28);
  }}
  html[data-theme="violet"] .card::before {{ display: block; opacity: .6; }}
  html[data-theme="violet"] .brand-mark {{ background: linear-gradient(135deg, var(--accent), var(--accent2)); }}
  html[data-theme="violet"] .ring-fill {{ stroke: url(#ringGrad); }}
  html[data-theme="violet"] .progress-fill {{ background: linear-gradient(90deg, var(--accent2), var(--accent)); }}

  /* روشن */
  html[data-theme="light"] {{
    --accent: #4f46e5; --accent2: #06b6d4; --on-accent: #ffffff;
    --text: #0f172a; --sub: #64748b;
    --glass-bg: #ffffff; --glass-border: #e2e8f0; --glass-hi: rgba(255,255,255,.8);
    --chip-bg: #f1f5f9; --chip-border: #e2e8f0;
    --bg1: #eef2f7; --bg2: #e0e7ff; --bg3: #cffafe;
    --page-bg: linear-gradient(180deg, #f8fafc 0%, #e8eef7 100%);
    --tab-bg: #eef2f7; --tab-border: #e2e8f0; --tab-text: #64748b;
    --track: #e2e8f0; --section: #334155; --guide: #334155; --footer: #94a3b8;
    --preferred-bg: rgba(79,70,229,.08); --card-radius: 24px;
    --card-blur: none;
    --shadow: 0 24px 60px -18px rgba(15,23,42,.18);
    --orb-display: none;
    --btn-bg: linear-gradient(90deg, var(--accent), var(--accent2));
    --btn-shadow: 0 10px 24px -10px rgba(79,70,229,.55);
    --badge-bg: rgba(34,197,94,.10); --badge-border: rgba(34,197,94,.30);
  }}
  html[data-theme="light"] .brand-mark {{ background: linear-gradient(135deg, var(--accent), var(--accent2)); }}
  html[data-theme="light"] .ring-fill {{ stroke: url(#ringGrad); }}
  html[data-theme="light"] .progress-fill {{ background: linear-gradient(90deg, var(--accent), var(--accent2)); }}
  html[data-theme="light"] .toast {{ background: #0f172a; color: #f8fafc; }}

  /* نئون */
  html[data-theme="neon"] {{
    --accent: #2bff88; --accent2: #00e5ff; --on-accent: #02120a;
    --text: #e6fff3; --sub: #7fd8ae;
    --glass-bg: rgba(4,20,12,.88); --glass-border: rgba(52,255,170,.38);
    --glass-hi: rgba(52,255,170,.45);
    --chip-bg: rgba(52,255,170,.06); --chip-border: rgba(52,255,170,.22);
    --bg1: #020604; --bg2: #06351d; --bg3: #04303a;
    --page-bg: radial-gradient(circle at 18% 6%, rgba(43,255,136,.16), transparent 44%), radial-gradient(circle at 86% 94%, rgba(0,229,255,.13), transparent 46%), #020604;
    --tab-bg: #03130b; --tab-border: rgba(52,255,170,.26); --tab-text: #63c795;
    --track: rgba(52,255,170,.18);
    --section: #b9ffd9; --guide: #c9ffe2; --footer: #4d9a72;
    --preferred-bg: rgba(43,255,136,.12); --card-radius: 20px;
    --card-blur: blur(10px);
    --shadow: 0 0 42px rgba(43,255,136,.16), 0 26px 70px -18px rgba(0,0,0,.85);
    --orb-display: block; --orb-opacity: .22; --orb-a: #2bff88; --orb-b: #00e5ff;
    --btn-bg: linear-gradient(90deg, var(--accent), var(--accent2));
    --btn-shadow: 0 0 22px rgba(43,255,136,.45);
    --badge-bg: rgba(43,255,136,.10); --badge-border: rgba(43,255,136,.38);
  }}
  html[data-theme="neon"] .card::before {{ display: block; opacity: .7; }}
  html[data-theme="neon"] .brand-mark {{ background: linear-gradient(135deg, var(--accent), var(--accent2)); box-shadow: 0 0 18px rgba(43,255,136,.5); }}
  html[data-theme="neon"] .ring-fill {{ stroke: url(#ringGrad); filter: drop-shadow(0 0 5px rgba(43,255,136,.65)); }}
  html[data-theme="neon"] .progress-fill {{ background: linear-gradient(90deg, var(--accent), var(--accent2)); box-shadow: 0 0 12px rgba(43,255,136,.55); }}
  html[data-theme="neon"] h1 {{ text-shadow: 0 0 16px rgba(43,255,136,.35); }}

</style>
</head>
<body>
  <div class="orb a"></div>
  <div class="orb b"></div>
  <div class="card">
    <div class="brand-row">
      <div class="brand-mark">{_ICON_SHIELD}</div>
      <h1>{safe_brand}</h1>
    </div>
    <div class="tagline">{ui['tagline']}</div>
    <div class="badge-wrap">
      <span class="badge"><span class="dot"></span>{status_text}</span>
    </div>
    {inactive_notice_html}

    <div class="theme-switch" role="group" aria-label="{ui['theme_label']}">
      <span class="theme-label">{ui['theme_label']}</span>
      <button type="button" class="theme-btn" data-theme-choice="night" aria-pressed="false" onclick="setTheme('night')">{ui['theme_night']}</button>
      <button type="button" class="theme-btn" data-theme-choice="glass" aria-pressed="false" onclick="setTheme('glass')">{ui['theme_glass']}</button>
      <button type="button" class="theme-btn" data-theme-choice="violet" aria-pressed="false" onclick="setTheme('violet')">{ui['theme_violet']}</button>
      <button type="button" class="theme-btn" data-theme-choice="light" aria-pressed="false" onclick="setTheme('light')">{ui['theme_light']}</button>
      <button type="button" class="theme-btn" data-theme-choice="neon" aria-pressed="false" onclick="setTheme('neon')">{ui['theme_neon']}</button>
    </div>

    <div class="tab-nav">
      <button class="tab-btn active" data-tab="status" onclick="showTab('status')">{_ICON_STATUS_TAB}<span>{ui['tab_status']}</span></button>
      <button class="tab-btn" data-tab="configs" onclick="showTab('configs')">{_ICON_CONFIGS_TAB}<span>{ui['tab_configs']}</span></button>
      <button class="tab-btn" data-tab="guide" onclick="showTab('guide')">{_ICON_GUIDE_TAB}<span>{ui['tab_guide']}</span></button>
    </div>

    <div class="tab-panel active" id="tab-status">
      <div class="ring-section">
        <div class="ring-wrap">
          <svg viewBox="0 0 120 120">
            <defs>
              <linearGradient id="ringGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stop-color="var(--accent)"/>
                <stop offset="100%" stop-color="var(--accent2)"/>
              </linearGradient>
            </defs>
            <circle class="ring-track" cx="60" cy="60" r="{ring_r}"/>
            <circle class="ring-fill" cx="60" cy="60" r="{ring_r}"/>
          </svg>
          <div class="ring-center">
            {"<div class='ring-pct'>∞</div><div class='ring-sub'>" + ui['unlimited'] + "</div>" if is_unlimited else f"<div class='ring-pct'>{used_pct}<span>%</span></div><div class='ring-sub'>{ui['used_suffix']}</div>"}
          </div>
        </div>
      </div>
      <div class="usage-label"><b>{used_gb}</b> {ui['used_of']} <b>{total_str}</b> {ui['used_suffix']}</div>
      <div class="progress-wrap">
        <div class="progress-track"><div class="progress-fill" style="width:{100 if is_unlimited else used_pct}%"></div></div>
        <div class="progress-labels"><span>{used_gb}</span><span>{remain_str} {ui['remain_big']}</span></div>
      </div>
      <div class="hero-stats">
        <div class="hero-stat"><div class="v">{days_left_str}</div><div class="l">{ui['days_left']}</div></div>
        <div class="hero-stat"><div class="v">{_fmt_date(expire_at)}</div><div class="l">{ui['expire_date']}</div></div>
      </div>

      <div class="stat-grid">
        <div class="stat-card">
          <div class="stat-icon up">{_ICON_UPLOAD}</div>
          <div class="stat-label">{"آپلود" if is_rtl else "Upload"}</div>
          <div class="stat-value">{upload_str}</div>
        </div>
        <div class="stat-card">
          <div class="stat-icon down">{_ICON_DOWNLOAD}</div>
          <div class="stat-label">{"دانلود" if is_rtl else "Download"}</div>
          <div class="stat-value">{download_str}</div>
        </div>
      </div>

      {chart_block}

      <details class="info">
        <summary>
          <span class="label"><span class="ic">{_ICON_TOTAL}</span>{ui['usage_details']}</span>
          <span class="chev">{_ICON_CHEVRON}</span>
        </summary>
        <div class="rows-wrap">
          <div class="row"><span class="label"><span class="ic">{_ICON_TOTAL}</span>{ui['total_usage']}</span><span class="value">{used_gb}</span></div>
          <div class="row"><span class="label"><span class="ic">{_ICON_REMAIN}</span>{ui['remain_data']}</span><span class="value{' warn' if low_data_warn else ''}">{remain_str}</span></div>
          <div class="row"><span class="label"><span class="ic">{_ICON_PACKAGE}</span>{ui['config_count']}</span><span class="value">{configs_count}</span></div>
          <div class="row"><span class="label"><span class="ic">{_ICON_EXPIRE}</span>{ui['expire_date']}</span><span class="value">{_fmt_date(expire_at)}</span></div>
          <div class="row"><span class="label"><span class="ic">{_ICON_CALENDAR}</span>{ui['days_left']}</span><span class="value{' warn' if expiring_soon else ''}">{days_left_str}</span></div>
        </div>
      </details>
    </div>

    <div class="tab-panel" id="tab-configs">
      {"" if is_active else inactive_notice_html}
      <div class="qr-section" style="display:{"flex" if is_active else "none"}">
        <div class="qr-frame"><img src="{qr}" alt="QR Code"></div>
        <div class="qr-caption">{ui['scan_connect']}</div>
      </div>

      {configs_html}
      {import_buttons_html}

      {f'<button class="btn" id="copyBtn" onclick="copyLink()">{_ICON_COPY}{ui["copy_link"]}</button>' if is_active else ""}
      {f'<a class="btn secondary" href="{safe_url}" download="subscription.txt">{_ICON_FILE}{ui["download_direct"]}</a>' if is_active else ""}
    </div>

    <div class="tab-panel" id="tab-guide">
      <div class="guide-section">
        <div class="section-title">{ui['guide_title']}</div>
        <p>{ui['guide_p1']}</p>
        <p>{ui['guide_p2']}</p>
        <p>{ui['guide_p3']}</p>
      </div>
      {import_buttons_html}
    </div>

    <div class="footer">Powered by <b>NightNote</b></div>
  </div>

  <div class="toast" id="toast">{_ICON_CHECK}<span id="toastText">{ui['copied']}</span></div>

  <script>
    var THEMES = ['night', 'glass', 'violet', 'light', 'neon'];
    function syncThemeButtons() {{
      var current = document.documentElement.getAttribute('data-theme') || 'night';
      document.querySelectorAll('.theme-btn').forEach(function(b) {{
        var on = b.getAttribute('data-theme-choice') === current;
        b.classList.toggle('active', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      }});
    }}
    function setTheme(name) {{
      if (THEMES.indexOf(name) === -1) name = 'night';
      document.documentElement.setAttribute('data-theme', name);
      try {{ window.localStorage.setItem('nightnote-sub-theme', name); }} catch (e) {{}}
      syncThemeButtons();
    }}
    syncThemeButtons();
    function showTab(name) {{
      document.querySelectorAll('.tab-panel').forEach(function(p) {{ p.classList.remove('active'); }});
      document.querySelectorAll('.tab-btn').forEach(function(b) {{ b.classList.remove('active'); }});
      document.getElementById('tab-' + name).classList.add('active');
      document.querySelector('.tab-btn[data-tab="' + name + '"]').classList.add('active');
    }}
    function showToast(msg) {{
      var t = document.getElementById('toast');
      document.getElementById('toastText').textContent = msg;
      t.classList.add('show');
      setTimeout(function() {{ t.classList.remove('show'); }}, 1800);
    }}
    var CONFIGS = {configs_js};
    function copyConfig(i) {{
      var text = CONFIGS[i] || '';
      function done(ok) {{ showToast(ok ? {json.dumps(ui['copied'], ensure_ascii=False)} : {json.dumps(ui['copy_failed'], ensure_ascii=False)}); }}
      if (navigator.clipboard && window.isSecureContext) {{
        navigator.clipboard.writeText(text).then(function() {{ done(true); }}).catch(function() {{ done(false); }});
      }} else {{
        try {{
          var ta = document.createElement('textarea');
          ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
          document.body.appendChild(ta); ta.select();
          var ok = document.execCommand('copy');
          document.body.removeChild(ta); done(ok);
        }} catch (e) {{ done(false); }}
      }}
    }}
    function copyLink() {{
      var text = {json.dumps(sub_url)};
      function done(ok) {{ showToast(ok ? {json.dumps(ui['copied'], ensure_ascii=False)} : {json.dumps(ui['copy_failed'], ensure_ascii=False)}); }}
      if (navigator.clipboard && window.isSecureContext) {{
        navigator.clipboard.writeText(text).then(function() {{ done(true); }}).catch(function() {{ done(false); }});
      }} else {{
        try {{
          var ta = document.createElement('textarea');
          ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
          document.body.appendChild(ta); ta.select();
          var ok = document.execCommand('copy');
          document.body.removeChild(ta);
          done(ok);
        }} catch (e) {{ done(false); }}
      }}
    }}
    // تشخیص هوشمند پلتفرم: دکمه‌ی اپِ محتمل‌تر را برجسته/اول می‌کند
    // (فقط ترتیب/برجستگی UI؛ هیچ دکمه‌ای حذف نمی‌شود).
    (function() {{
      var ua = navigator.userAgent.toLowerCase();
      var isIOS = /iphone|ipad|ipod/.test(ua);
      var isAndroid = /android/.test(ua);
      var preferKey = isIOS ? 'ios' : (isAndroid ? 'android' : null);
      if (!preferKey) return;
      var pkgs = {{'v2rayng':'com.v2ray.ang','hiddify':'app.hiddify.com','clash':'com.github.metacubex.clash.meta','sing-box':'io.nekohasekai.sfa'}};
      document.querySelectorAll('.import-btn').forEach(function(btn) {{
        if (isAndroid) {{
          var href = btn.getAttribute('href') || '';
          var scheme = href.split('://')[0];
          if (pkgs[scheme]) {{
            btn.setAttribute('href', 'intent://' + href.slice(scheme.length + 3) + '#Intent;scheme=' + scheme + ';package=' + pkgs[scheme] + ';end');
          }}
        }}
        var platform = btn.getAttribute('data-platform');
        if (platform === preferKey || platform === 'both') {{
          if (platform === preferKey) btn.classList.add('preferred');
        }}
      }});
    }})();
  </script>
</body>
</html>"""
