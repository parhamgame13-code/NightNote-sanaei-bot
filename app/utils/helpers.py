# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""توابع کمکی عمومی"""
from __future__ import annotations

import datetime as dt
import html
import math
import re


def esc(text) -> str:
    """فرار دادن کاراکترهای خاص HTML برای parse_mode=HTML."""
    return html.escape(text or "", quote=False)


# ==================== MarkdownV2 helpers ====================

_MDV2_SPECIAL = re.compile(r'([_*\[\]()~`>#+\-=|{}.!\\])')


def escape_mdv2(text: str) -> str:
    """Escape all MarkdownV2 special characters with backslash."""
    return _MDV2_SPECIAL.sub(r'\\\1', text or "")


def code_html(text: str) -> str:
    """بلوک <code> در HTML: در تلگرام مونواسپیس و «تپ برای کپی» نمایش داده می‌شود
    (نسخه‌ی جدید تلگرام). جایگزین mono() برای پیام‌هایی که parse_mode=HTML دارند."""
    return f"<code>{esc(text)}</code>"


def pre_html(text: str, language: str = "") -> str:
    """بلوک <pre> (چندخطی، با دکمه‌ی کپی در بالای بلوک در کلاینت‌های جدید تلگرام)."""
    lang_attr = f' language="{esc(language)}"' if language else ""
    return f"<pre{lang_attr}>{esc(text)}</pre>"


def mono(text: str) -> str:
    """Wrap text in MarkdownV2 inline code (monospace) with proper escaping."""
    escaped = (text or "").replace("\\", "\\\\").replace("`", "\\`")
    return f"`{escaped}`"


def config_delivery_text(config: str, pretty_sub_link: str, lang: str) -> str:
    """بلوک واحد تحویل لینک: لینک خام + لینک ساب هوشمند (اگر موجود باشد) در یک پیام،
    با فرمت‌بندی HTML جدید تلگرام (کد تپ-برای-کپی + بلاک‌کوت)."""
    # فقط یک لینک تحویل داده می‌شود: ساب هوشمند (اگر باشد)، وگرنه لینک مستقیم
    if pretty_sub_link:
        label = ("🔗 لینک اشتراک" if lang == "fa" else "🔗 Subscription link")
        hint = ("خودش آپدیت می‌مونه؛ هم تو اپ VPN هم تو مرورگر کار می‌کنه"
                if lang == "fa" else
                "Self-updating; works both in your VPN app and browser")
        return (f"<b>{label}</b>\n{code_html(pretty_sub_link)}"
                f"\n<blockquote>💡 {hint}</blockquote>")
    return f"🔗 <b>{'لینک اشتراک' if lang == 'fa' else 'Subscription link'}</b>\n{code_html(config)}"


def expandable_quote(text: str) -> tuple[str, list]:
    """ساخت Expandable Blockquote با MessageEntity مستقیم (بدون parse_mode).

    خروجی: (text_plain, [MessageEntity(type='expandable_blockquote', ...)])
    مثال:
        body, entities = expandable_quote(long_text)
        await message.answer(body, entities=entities)
    """
    from aiogram.types import MessageEntity
    plain = text or ""
    entity = MessageEntity(type="expandable_blockquote", offset=0, length=len(plain))
    return plain, [entity]


# ============================================================


def human_bytes(num: float) -> str:
    if not num:
        return "0 B"
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if abs(num) < 1024:
            return f"{num:.2f} {unit}"
        num /= 1024
    return f"{num:.2f} PB"


def progress_bar(fraction: float, length: int = 10) -> str:
    """نوار پیشرفت متنی (مثلاً برای مصرف حجم/باقی‌مانده‌ی سرویس).
    fraction بین ۰ و ۱ (سهم مصرف‌شده). خروجی مثل: ▓▓▓▓▓▓░░░░ 60%"""
    fraction = max(0.0, min(1.0, fraction or 0.0))
    filled = round(fraction * length)
    bar = "▓" * filled + "░" * (length - filled)
    pct = round(fraction * 100)
    return f"{bar} {pct}%"


def format_toman(amount: float) -> str:
    try:
        val = float(amount)
    except (TypeError, ValueError):
        return "—"
    if not math.isfinite(val):
        return "—"
    return f"{int(val):,}"


# ==================== اعتبارسنجی عددی ورودی‌ها ====================

def is_finite_number(value) -> bool:
    """True فقط برای عدد واقعی و متناهی (NaN/inf/رشته/bool رد می‌شوند)."""
    if isinstance(value, bool) or value is None:
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def parse_amount(text, *, min_value: float = 0.0,
                 max_value: float = 1e12) -> float | None:
    """parse مبلغ/قیمت تایپ‌شده توسط کاربر یا ادمین.

    خروجی None یعنی نامعتبر: خالی، غیرعددی، NaN/inf، یا خارج از بازه‌ی
    [min_value, max_value]. کاما و جداکننده‌ی فارسی حذف می‌شوند.
    """
    if text is None:
        return None
    raw = str(text).replace(",", "").replace("،", "").strip()
    if not raw:
        return None
    try:
        val = float(raw)
    except ValueError:
        return None
    if not math.isfinite(val) or val < min_value or val > max_value:
        return None
    return val


def parse_int_in_range(text, *, min_value: int, max_value: int) -> int | None:
    """parse عدد صحیح داخل بازه؛ هر چیز دیگر None."""
    if text is None:
        return None
    raw = str(text).replace(",", "").replace("،", "").strip()
    if not raw.lstrip("+-").isdigit():
        return None
    val = int(raw)
    return val if min_value <= val <= max_value else None


def jalali_or_iso(d: dt.datetime | None) -> str:
    if not d:
        return "—"
    try:
        import jdatetime
        jd = jdatetime.datetime.fromgregorian(datetime=d)
        return jd.strftime("%Y/%m/%d")
    except Exception:
        return d.strftime("%Y-%m-%d")


def days_until(d: dt.datetime | None) -> int:
    if not d:
        return 9999
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.UTC)
    delta = d - dt.datetime.now(dt.UTC)
    return max(0, delta.days)


def log_action(actor_id: int, action: str, detail: str = "") -> None:
    from app.database.db import get_session
    from app.database.models import Log
    try:
        with get_session() as s:
            s.add(Log(actor_id=actor_id, action=action, detail=detail))
    except Exception:
        pass
