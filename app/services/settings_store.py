# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""تنظیمات کسب‌وکار قابل‌ویرایش از پنل مدیریت."""
from __future__ import annotations

from app.config import settings
from app.database.db import get_setting, set_setting

_ENV_FALLBACK = {
    "card_number": "CARD_NUMBER",
    "card_holder": "CARD_HOLDER",
    "support_username": "SUPPORT_USERNAME",
    "ton_wallet": "CRYPTO_WALLET",
    "force_channels": "FORCE_JOIN_CHANNEL",
    "receipt_channel_id": "RECEIPT_CHANNEL_ID",
}

LABELS = {
    "card_number": "💳 شماره کارت",
    "card_holder": "👤 صاحب کارت",
    "support_username": "🆘 آیدی پشتیبانی",
    "ton_wallet": "🪙 آدرس کیف‌پول Gram",
    "force_channels": "📢 کانال‌های عضویت اجباری",
    "receipt_channel_id": "🧾 آیدی عددی کانال دریافت فیش",
    "referral_welcome_gb": "🎁 هدیه‌ی خوش‌آمد هر کاربر (گیگ)",
    "referral_per_referral_gb": "🍃 پاداش هر رفرال — عضو کانال (گیگ)",
    "referral_milestone_size": "🎁 تعداد نفرات واجد شرط برای پاداش پلکانی",
    "referral_milestone_days": "🎁 مدت سرویس نامحدود پاداش پلکانی (روز)",
    "notify_days_before": "⏰ اعلان انقضا — چند روز قبل؟",
    "free_trial_enabled": "🎁 تست رایگان فعال باشد؟",
    "free_trial_mb": "📦 حجم تست رایگان (مگابایت)",
    "free_trial_hours": "⏱ مدت تست رایگان (ساعت)",
    "free_trial_max": "🔢 حداکثر دفعات استفاده هر کاربر از تست رایگان",
    "clean_ip_count": "🌐 تعداد کانفیگ اضافه در هر ساب",
    "clean_ip_healthcheck": "🩺 بررسی خودکار سلامت کانفیگ‌ها؟",
    "brand_color_hex": "🎨 رنگ برند صفحه‌ی ساب",
    "sub_announce": "📣 متن اطلاعیه‌ی ساب (داخل اپ کاربر)",
}

# متن اطلاعیه‌ای که اپ‌های VPN (Happ و مشابه) بالای لیست کانفیگ‌ها نشان
# می‌دهند؛ از پنل ادمین قابل تغییر است و خالی‌کردنش همین پیش‌فرض را برمی‌گرداند.
# اگر متن ادمین شامل {name} باشد نام اشتراک همان‌جا می‌نشیند، وگرنه در انتها
# به‌صورت «نام اشتراک شما: ...» اضافه می‌شود.
DEFAULT_SUB_ANNOUNCE = (
    "برای بهبود و عملکرد و پایداری بهتر است هر روز لینک اشتراک خودتون رو "
    "آپدیت کنید.\n"
    "اگر کانفیگ‌ها براتون متصل نشدن، با آپدیت کردن مجدداً متصل میشن.\n"
    "اگر باز هم وصل نشد به پشتیبانی اطلاع بدید."
)

_NUMERIC_DEFAULTS = {
    "referral_welcome_gb": "1",
    "referral_per_referral_gb": "2",
    "referral_milestone_size": "5",
    "referral_milestone_days": "30",
    "notify_days_before": "3",
    "clean_ip_count": "5",
    "clean_ip_healthcheck": "1",
}

EDITABLE_KEYS = list(LABELS.keys())

# گروه‌بندی صفحه‌ی تنظیمات ادمین: به‌جای دیوار بلند دکمه‌ها، اول گروه‌ها دیده می‌شوند.
SETTINGS_GROUPS = {
    "payment": ("💳 پرداخت", ["card_number", "card_holder", "ton_wallet",
                               "receipt_channel_id"]),
    "referral": ("🎁 رفرال و هدیه", ["referral_welcome_gb",
                                     "referral_per_referral_gb",
                                     "referral_milestone_size",
                                     "referral_milestone_days"]),
    "trial": ("🎁 تست رایگان", ["free_trial_enabled", "free_trial_mb",
                                "free_trial_hours", "free_trial_max"]),
    "channels": ("📢 کانال‌ها و پشتیبانی", ["support_username",
                                            "force_channels",
                                            "notify_days_before"]),
    "appearance": ("🎨 ظاهر و ساب", ["clean_ip_count",
                                     "clean_ip_healthcheck",
                                     "brand_color_hex",
                                     "sub_announce"]),
}

_BOOL_KEYS = {"free_trial_enabled", "clean_ip_healthcheck"}
_PLACEHOLDERS = {"6037-9911-xxxx-xxxx", "YourSupport", "نام صاحب کارت"}


def display_value(key: str) -> str:
    """مقدار قابل‌نمایش تنظیم: بله/خیر برای کلیدهای بولی، و «تنظیم نشده»
    برای مقادیر placeholder پیش‌فرض تا ادمین گول نخورد."""
    val = (get_biz(key) or "").strip()
    if key in _BOOL_KEYS:
        if key == "free_trial_enabled":
            return "✅ بله" if free_trial_enabled() else "❌ خیر"
        return "✅ بله" if clean_ip_healthcheck_enabled() else "❌ خیر"
    if not val or val in _PLACEHOLDERS:
        return "⚠️ تنظیم نشده"
    return val[:40] + "…" if len(val) > 40 else val


def get_biz(key: str) -> str:
    val = get_setting(key, "")
    if val:
        return val
    env_attr = _ENV_FALLBACK.get(key)
    if env_attr:
        return str(getattr(settings, env_attr, "") or "")
    if key == "sub_announce":
        return DEFAULT_SUB_ANNOUNCE
    return _NUMERIC_DEFAULTS.get(key, "")


def set_biz(key: str, value: str) -> None:
    set_setting(key, (value or "").strip())


def get_force_channels() -> list[str]:
    raw = get_biz("force_channels")
    out = []
    for part in raw.replace(" ", "").split(","):
        part = part.lstrip("@").strip()
        if part:
            out.append(part)
    return out


def notify_days_before() -> int:
    try:
        return max(1, int(get_biz("notify_days_before")))
    except (ValueError, TypeError):
        return 3


def sale_mode() -> str:
    """حالت فروش: 'plan' (پلن ثابت) | 'volume' (گیگ آزاد) | 'both' (هر دو)."""
    val = get_setting("sale_mode", "plan")
    return val if val in ("plan", "volume", "both") else "plan"


# ── وضعیت روشن/خاموش ربات ─────────────────────────────────────────────

def get_bot_active() -> bool:
    return get_setting("bot_active", "1") != "0"


def set_bot_active(active: bool) -> None:
    set_setting("bot_active", "1" if active else "0")


# ── تست رایگان (قابل تنظیم از پنل) ────────────────────────────────────

def free_trial_enabled() -> bool:
    """آیا تست رایگان برای کاربران فعال است؟"""
    val = get_setting("free_trial_enabled", "")
    if val == "":
        return bool(settings.FREE_TRIAL_ENABLED)
    return val != "0"


def free_trial_mb() -> int:
    """حجم تست رایگان به مگابایت."""
    val = get_setting("free_trial_mb", "")
    try:
        return int(val) if val else int(settings.FREE_TRIAL_MB)
    except (ValueError, TypeError):
        return int(settings.FREE_TRIAL_MB)


def free_trial_hours() -> float:
    """مدت تست رایگان به ساعت."""
    val = get_setting("free_trial_hours", "")
    try:
        return float(val) if val else float(settings.FREE_TRIAL_HOURS)
    except (ValueError, TypeError):
        return float(settings.FREE_TRIAL_HOURS)


def free_trial_max() -> int:
    """حداکثر دفعات استفاده هر کاربر."""
    val = get_setting("free_trial_max", "")
    try:
        return int(val) if val else int(settings.FREE_TRIAL_MAX)
    except (ValueError, TypeError):
        return int(settings.FREE_TRIAL_MAX)


def clean_ip_count() -> int:
    """تعداد کانفیگ‌های آی‌پی‌تمیز که برای پنل‌های پشت-کلادفلر به هر ساب اضافه می‌شود."""
    val = get_setting("clean_ip_count", "")
    try:
        n = int(val) if val else int(settings.CLEAN_IP_COUNT)
    except (ValueError, TypeError):
        n = int(settings.CLEAN_IP_COUNT)
    return max(0, min(n, 50))


def clean_ip_healthcheck_enabled() -> bool:
    """آیا قبل از انتخاب IPهای تمیز برای ساب، سلامت/سرعت‌شان چک شود؟
    پیش‌فرض: بله. از پنل ادمین قابل خاموش‌کردن است (مثلاً اگر سرور بات
    دسترسی خروجی محدودی دارد و TCP-connect مستقیم کند/غیرممکن است)."""
    val = get_setting("clean_ip_healthcheck", "")
    if val == "":
        return True
    return val != "0"


def brand_color_hex() -> str:
    """رنگ برند صفحه‌ی وب ساب (کد HEX). اگر تنظیم نشده باشد، مقدار پیش‌فرض
    بنفش/آبی قبلی برگردانده می‌شود (رفتار قبل از افزودن این تنظیم)."""
    val = get_biz("brand_color_hex").strip()
    return val or "#6366f1"


def sub_announce() -> str:
    """متن اطلاعیه‌ی ساب برای هدر announce (پیش‌فرض فارسی اگر ادمین
    چیزی تنظیم نکرده باشد)."""
    return get_biz("sub_announce").strip() or DEFAULT_SUB_ANNOUNCE
