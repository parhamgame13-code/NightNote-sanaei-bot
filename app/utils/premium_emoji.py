# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""ایموجی‌های پریمیوم — یک سیستم یکپارچه و خودکار برای کل ربات.

طراحی: به‌جای این‌که هر جای کد مجبور باشد صریحاً بگوید «اینجا از فلان
ایموجی پریمیوم استفاده کن»، این ماژول یک نگاشتِ «کاراکتر ایموجی معمولی
← custom_emoji_id پریمیوم» نگه می‌دارد (مثلاً "✅" → "536832...").
هر جا همان کاراکتر ✅ در هر متن یا دکمه‌ای (چه هاردکد در کد، چه از پنل
«ویرایش متن‌ها» ویرایش‌شده باشد) ظاهر شود، به‌صورت خودکار به نسخه‌ی
پریمیومش تبدیل می‌شود — بدون نیاز به تغییر دستیِ هیچ کدام از ~۱۰۰ متن
ربات یکی‌یکی.

دو نقطه‌ی اتصال مرکزی این نگاشت را واقعاً اعمال می‌کنند:
  • app.utils.i18n.t()      → روی متن پیام‌ها (خروجی HTML، با تگ <tg-emoji>)
  • app.keyboards.styled.ikb/kbtn → روی متن دکمه‌ها (کاراکتر از متن حذف و
    به‌جایش icon_custom_emoji_id ست می‌شود)
یعنی همین که یک ایموجی را از پنل ادمین ثبت کنی، همه‌جای ربات (پیام‌ها،
دکمه‌ها، متن‌های ادمین، متن‌های کاربر) خودکار پوشش داده می‌شود.

سوییچ سراسری (is_premium_active) کنترل می‌کند که این تبدیل اصلاً انجام
شود یا نه — پیش‌فرض خاموش. وقتی خاموش است (یا وقتی پریمیوم مالک ربات
تمام شود و ادمین از پنل خاموشش کند)، همه‌جا دقیقاً همان کاراکتر یونیکدِ
اصلی (fallback) بدون هیچ تگی نمایش داده می‌شود — نه حذف می‌شود و نه با
نسخه‌ی پریمیوم قاطی نشان داده می‌شود.

نحوه‌ی افزودن ایموجی جدید: از پنل ادمین → تنظیمات → مدیریت ایموجی‌های
پریمیوم → افزودن ایموجی جدید، و همان ایموجی پریمیوم را مستقیماً در چت به
ربات بفرست؛ ربات خودش هم کاراکتر اصلی و هم custom_emoji_id را از پیام
استخراج و ذخیره می‌کند.
"""
from __future__ import annotations

import json
import re

from app.database.db import get_setting, set_setting

_ACTIVE_KEY = "premium_emoji_active"
_MAP_KEY = "premium_emoji_map"  # JSON: {"emoji_char": "custom_emoji_id", ...}

# برای بازکردن تگ‌های <tg-emoji> که ممکن است قبلاً توسط t() روی یک متن اعمال
# شده باشند، قبل از این‌که همان متن به‌عنوان برچسب دکمه استفاده شود (دکمه‌ها
# اصلاً HTML را رندر نمی‌کنند) — این جلوی «قاطی‌شدن» را می‌گیرد.
_TG_EMOJI_TAG_RE = re.compile(r'<tg-emoji emoji-id="\d+">(.*?)</tg-emoji>')

# چند ایموجیِ رایج که مستقیماً در کد (نه از پنل ویرایش متن) استفاده شده‌اند —
# صرفاً برای سازگاری با pemoji("key") در چند نقطه‌ی قدیمی (services.py/scheduler.py).
_LEGACY_FALLBACK: dict[str, str] = {
    "package": "📦", "trial": "🎁", "expiring": "⏰", "disabled": "🟠",
    "renew": "♻️", "warning": "⚠️", "success": "✅", "error": "❌", "money": "💰",
}


def is_premium_active() -> bool:
    """آیا سوییچ سراسری ایموجی پریمیوم از پنل ادمین روشن است؟ (پیش‌فرض: خاموش)."""
    return get_setting(_ACTIVE_KEY, "0") == "1"


def set_premium_active(active: bool) -> None:
    """روشن/خاموش‌کردن سراسری ایموجی پریمیوم — بدون نیاز به ریستارت ربات."""
    set_setting(_ACTIVE_KEY, "1" if active else "0")


def valid_emoji_id(emoji_id) -> bool:
    """custom_emoji_id تلگرام یک عدد صحیح مثبت است (رشته‌ی رقمی).
    هر مقدار دیگری (متن، HTML، عدد منفی/اعشاری) رد می‌شود تا داخل تگ
    <tg-emoji emoji-id="..."> تزریق نشود."""
    return (isinstance(emoji_id, str) and emoji_id.isdigit()
            and 1 <= len(emoji_id) <= 25 and int(emoji_id) > 0)


def valid_emoji_char(char) -> bool:
    """کاراکتر ثبت‌شده باید یک ایموجی کوتاه باشد، نه حرف/عدد معمولی —
    وگرنه جایگزینی خودکار، متن‌های عادی را خراب می‌کند."""
    if not isinstance(char, str) or not char or len(char) > 10:
        return False
    return not char.isascii()


def _load_map() -> dict[str, str]:
    raw = get_setting(_MAP_KEY, "")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    # ورودی‌های خراب/دستکاری‌شده در DB هرگز به متن پیام نمی‌رسند.
    return {ch: eid for ch, eid in data.items()
            if valid_emoji_char(ch) and valid_emoji_id(eid)}


def _save_map(m: dict[str, str]) -> None:
    set_setting(_MAP_KEY, json.dumps(m, ensure_ascii=False))


def get_registered_emojis() -> dict[str, str]:
    """نگاشت فعلی {کاراکتر: custom_emoji_id} — برای نمایش در پنل ادمین."""
    return _load_map()


def register_emoji(char: str, emoji_id: str) -> None:
    """ثبت/به‌روزرسانی یک ایموجی — از پنل ادمین صدا زده می‌شود.
    ورودی نامعتبر ValueError می‌دهد و چیزی ذخیره نمی‌شود."""
    emoji_id = str(emoji_id or "").strip()
    if not valid_emoji_char(char):
        raise ValueError("کاراکتر ایموجی نامعتبر است")
    if not valid_emoji_id(emoji_id):
        raise ValueError("custom_emoji_id نامعتبر است (باید عدد باشد)")
    m = _load_map()
    m[char] = emoji_id
    _save_map(m)


def unregister_emoji(char: str) -> None:
    m = _load_map()
    m.pop(char, None)
    _save_map(m)


# بخش‌هایی از متن HTML که نباید داخلشان جایگزینی انجام شود: تگ‌های موجود
# (شامل attributeها)، تگ <tg-emoji> قبلی (جلوگیری از تگ تودرتو) و بلوک‌های
# <code>/<pre> (کانفیگ و لینک باید دقیقاً همان‌طور که هستند بمانند).
_PROTECTED_RE = re.compile(
    r"<tg-emoji\b[^>]*>.*?</tg-emoji>"
    r"|<code\b[^>]*>.*?</code>"
    r"|<pre\b[^>]*>.*?</pre>"
    r"|<[^>]+>",
    re.DOTALL | re.IGNORECASE,
)


def _replace_in_plain(segment: str, items: list[tuple[str, str]]) -> str:
    for ch, emoji_id in items:
        if ch in segment:
            segment = segment.replace(
                ch, f'<tg-emoji emoji-id="{emoji_id}">{ch}</tg-emoji>')
    return segment


def render_message_emoji(text: str) -> str:
    """جایگزینی خودکار هر ایموجیِ ثبت‌شده‌ی داخل متن با تگ <tg-emoji> پریمیومش.

    اگر سوییچ خاموش باشد یا چیزی ثبت نشده باشد، متن بدون تغییر برمی‌گردد
    (همان ایموجی یونیکدِ اصلی، بدون تگ). جایگزینی فقط روی متن ساده انجام
    می‌شود: داخل تگ‌های HTML و attributeهایشان، داخل <code>/<pre> و داخل
    <tg-emoji> موجود دست نمی‌خورد تا پیام خراب یا تگ تودرتو ساخته نشود.
    ایموجی‌های بلندتر اول جایگزین می‌شوند (مثلاً ❤️ قبل از ❤).
    """
    if not text or not is_premium_active():
        return text
    m = _load_map()
    if not m:
        return text
    items = sorted(m.items(), key=lambda kv: len(kv[0]), reverse=True)
    out: list[str] = []
    pos = 0
    for match in _PROTECTED_RE.finditer(text):
        out.append(_replace_in_plain(text[pos:match.start()], items))
        out.append(match.group(0))
        pos = match.end()
    out.append(_replace_in_plain(text[pos:], items))
    return "".join(out)


def render_button_emoji(text: str) -> tuple[str, str | None]:
    """برای متن یک دکمه: اگر یکی از ایموجی‌های ثبت‌شده داخلش باشد و سوییچ روشن
    باشد، آن کاراکتر از متن حذف می‌شود و آی‌دی‌اش برگردانده می‌شود (تا با
    icon_custom_emoji_id روی خودِ دکمه ست شود — جلوی نمایش هم‌زمان کاراکتر و
    آیکن گرفته می‌شود). اگر سوییچ خاموش باشد یا ایموجی‌ای پیدا نشود، متن
    بدون تغییر و None برمی‌گردد.

    اگر متن از قبل حاوی تگ <tg-emoji> باشد (مثلاً چون از t() آمده)، اول به
    کاراکتر ساده‌اش برگردانده می‌شود — دکمه‌ها هرگز HTML رندر نمی‌کنند.
    """
    text = _TG_EMOJI_TAG_RE.sub(r"\1", text)
    if not text or not is_premium_active():
        return text, None
    m = _load_map()
    if not m:
        return text, None
    for ch, emoji_id in sorted(m.items(), key=lambda kv: len(kv[0]),
                               reverse=True):
        if ch and emoji_id and ch in text:
            cleaned = text.replace(ch, "", 1)
            cleaned = re.sub(r"^\s+", "", cleaned)
            return cleaned, emoji_id
    return text, None


def pemoji(key: str) -> str:
    """میان‌بر سازگاری با نسخه‌ی قبلی: برای چند پیام هاردکدشده در
    services.py/scheduler.py که با نام معنایی (مثل "success") به این ایموجی
    اشاره می‌کنند، نه با خودِ کاراکتر. در پشت صحنه از همان نگاشت واحد بالا
    استفاده می‌کند، پس اگر همان کاراکتر (مثلاً ✅) از پنل ادمین ثبت شود،
    اینجا هم خودکار پریمیوم می‌شود.
    """
    char = _LEGACY_FALLBACK.get(key, "")
    if not char:
        return ""
    return render_message_emoji(char)
