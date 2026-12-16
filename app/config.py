# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""بارگذاری تنظیمات از فایل .env"""
from __future__ import annotations

import math
import os
from functools import lru_cache
from typing import List

from dotenv import load_dotenv

load_dotenv()


def _int_env(name: str, default: int) -> int:
    """خواندن عدد صحیح از env؛ مقدار خراب/خالی = پیش‌فرض (نه کرش استارت)."""
    try:
        return int((os.getenv(name, "") or "").strip() or default)
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    """خواندن عدد اعشاری از env؛ مقدار خراب/NaN/inf = پیش‌فرض."""
    try:
        val = float((os.getenv(name, "") or "").strip() or default)
    except ValueError:
        return default
    return val if math.isfinite(val) else default


def _ids(raw: str) -> List[int]:
    out = []
    for part in (raw or "").replace(" ", "").split(","):
        if part.isdigit():
            out.append(int(part))
    return out


class Settings:
    # Telegram
    BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")
    ADMIN_IDS: List[int] = _ids(os.getenv("ADMIN_IDS", ""))

    # Database
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///data/bot.db")

    # General
    DEFAULT_LANG: str = os.getenv("DEFAULT_LANG", "fa")
    FORCE_JOIN_CHANNEL: str = os.getenv("FORCE_JOIN_CHANNEL", "").lstrip("@")
    SUPPORT_USERNAME: str = os.getenv("SUPPORT_USERNAME", "").lstrip("@")

    # Payments
    CARD_NUMBER: str = os.getenv("CARD_NUMBER", "")
    CARD_HOLDER: str = os.getenv("CARD_HOLDER", "")
    CRYPTO_WALLET: str = os.getenv("CRYPTO_WALLET", "")
    RECEIPT_CHANNEL_ID: str = os.getenv("RECEIPT_CHANNEL_ID", "")

    # Backups
    BACKUP_INTERVAL_HOURS: int = _int_env("BACKUP_INTERVAL_HOURS", 12)
    BACKUP_CHAT_ID: str = os.getenv("BACKUP_CHAT_ID", "")

    # ====== بررسی انقضای سرویس‌ها ======
    # هر چند دقیقه جاب غیرفعال‌سازی سرویس‌های منقضی اجرا شود (پیش‌فرض ۵ دقیقه).
    EXPIRE_CHECK_MINUTES: int = _int_env("EXPIRE_CHECK_MINUTES", 5)

    # ====== CoinGecko (قیمت زنده رمزارز مثل TON) ======
    # کلید را در .env بگذارید (روی سرور خارجی هم کار می‌کند)
    COINGECKO_API_KEY: str = os.getenv("COINGECKO_API_KEY", "").strip()
    # کلید Demo(رایگان): https://api.coingecko.com/api/v3
    # کلید Pro(پولی):    https://pro-api.coingecko.com/api/v3
    COINGECKO_API_BASE: str = os.getenv(
        "COINGECKO_API_BASE", "https://api.coingecko.com/api/v3").strip()
    # هدر کلید: رایگان = x-cg-demo-api-key ، پولی = x-cg-pro-api-key
    COINGECKO_KEY_HEADER: str = os.getenv(
        "COINGECKO_KEY_HEADER", "x-cg-demo-api-key").strip()
    # هر چند دقیقه قیمت رمزارزها به‌روزرسانی شوند
    PRICE_REFRESH_MINUTES: int = _int_env("PRICE_REFRESH_MINUTES", 10)

    # ====== بیت‌پین Bitpin (نرخ زنده دلار→تومان) ======
    # نرخ دلار از قیمت لحظه‌ای جفت‌ارز USDT/تومان در صرافی بیت‌پین خوانده می‌شود.
    # این اندپوینت کاملاً پابلیک است و نیازی به کلید/ثبت‌نام ندارد، و روی سرور خارجی هم کار می‌کند.
    BITPIN_ENABLED: bool = (
        os.getenv("BITPIN_ENABLED", "true").lower() in ("1", "true", "yes", "on")
    )
    BITPIN_API_BASE: str = os.getenv(
        "BITPIN_API_BASE", "https://api.bitpin.ir/api/v1").strip()
    # نماد جفت‌ارز تتر/تومان در بیت‌پین (IRT = تومان، نه ریال؛ تقسیم بر ۱۰ لازم نیست)
    BITPIN_USDT_SYMBOL: str = os.getenv("BITPIN_USDT_SYMBOL", "USDT_IRT").strip()
    # ضریب کالیبراسیون (پیش‌فرض 1.0 = بدون تغییر). اگر خواستید کمی بالاتر/پایین‌تر از نرخ تتر باشد تنظیم کنید
    BITPIN_FACTOR: float = _float_env("BITPIN_FACTOR", 1.0)

    # ====== TON (تأیید خودکار پرداخت روی بلاکچین) ======
    # آدرس دریافت TON از تنظیمات کسب‌وکار (ton_wallet) خوانده می‌شود؛ CRYPTO_WALLET هم fallback آن است.
    # toncenter.com API عمومی است؛ کلید اختیاری فقط برای افزایش سقف نرخ درخواست لازم است.
    TON_API_BASE: str = os.getenv("TON_API_BASE", "https://toncenter.com/api/v2").strip()
    TONCENTER_API_KEY: str = os.getenv("TONCENTER_API_KEY", "").strip()
    # درصد تلورانس مبلغ TON (به‌خاطر نوسان لحظه‌ای قیمت و کارمزد). 3% پیش‌فرض.
    TON_TOLERANCE_PCT: float = _float_env("TON_TOLERANCE_PCT", 3)
    # هر چند دقیقه پرداخت‌های TON در انتظار، روی بلاکچین بررسی شوند
    TON_CHECK_MINUTES: int = _int_env("TON_CHECK_MINUTES", 2)
    # حداکثر سن (ساعت) یک پرداخت TON در انتظار قبل از انقضای خودکار آن
    TON_PENDING_MAX_HOURS: int = _int_env("TON_PENDING_MAX_HOURS", 2)

    # ====== ضد اسپم/فلود ======
    # حداقل فاصله‌ی زمانی (ثانیه) بین دو پیام/کلیک متوالی هر کاربر
    THROTTLE_RATE: float = _float_env("THROTTLE_RATE", 0.6)

    # ====== تست رایگان ======
    FREE_TRIAL_ENABLED: bool = (
        os.getenv("FREE_TRIAL_ENABLED", "true").lower() in ("1", "true", "yes", "on")
    )
    FREE_TRIAL_MB: int = _int_env("FREE_TRIAL_MB", 100)        # حجم تست (مگابایت)
    FREE_TRIAL_HOURS: float = _float_env("FREE_TRIAL_HOURS", 2)  # مدت تست (ساعت)
    FREE_TRIAL_MAX: int = _int_env("FREE_TRIAL_MAX", 3)          # حداکثر دفعات هر کاربر
    # اگر بخواهید تست فقط روی یک پنل خاص ساخته شود، آیدی آن پنل را بگذارید (0 = هر پنل فعال)
    FREE_TRIAL_PANEL_ID: int = _int_env("FREE_TRIAL_PANEL_ID", 0)

    # ====== ساب‌سرور (لینک اشتراک دائمی با صفحه‌ی HTML + آی‌پی‌های تمیز) ======
    # روشن/خاموش‌بودن وب‌سرور داخلی ربات (کنار Polling بالا می‌آید)
    WEB_ENABLED: bool = (
        os.getenv("WEB_ENABLED", "true").lower() in ("1", "true", "yes", "on")
    )
    # روی این هاست/پورت داخلی گوش می‌دهد؛ در جلو، Nginx با دامنه/HTTPS پراکسی می‌کند
    WEB_HOST: str = os.getenv("WEB_HOST", "127.0.0.1").strip()
    WEB_PORT: int = _int_env("WEB_PORT", 8080)
    # آدرس عمومیِ نهایی (دامنه‌ای که روی آن Nginx/HTTPS تنظیم کرده‌اید)، بدون اسلش پایانی
    # مثال: https://sub.example.com — اگر خالی بماند، لینک ساب زیبا ساخته نمی‌شود.
    PUBLIC_BASE_URL: str = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
    # نام برند/بات که در صفحه‌ی HTML ساب نمایش داده می‌شود
    SUB_BRAND_NAME: str = os.getenv("SUB_BRAND_NAME", "My VPN").strip()
    # پیش‌فرض تعداد کانفیگ‌های آی‌پی‌تمیز که به هر ساب اضافه می‌شود (از پنل مدیریت هم قابل تغییر است)
    CLEAN_IP_COUNT: int = _int_env("CLEAN_IP_COUNT", 5)

    def validate(self) -> None:
        if not self.BOT_TOKEN:
            raise RuntimeError("BOT_TOKEN در فایل .env تنظیم نشده است")
        if not self.ADMIN_IDS:
            raise RuntimeError("حداقل یک ADMIN_IDS در فایل .env لازم است")
        # fail-closed: بدون ENCRYPTION_KEY ربات بالا نمی‌آید (کلید موقت
        # تصادفی یعنی از دست رفتن پسورد/توکن پنل‌ها بعد از ری‌استارت).
        from app.utils.crypto import validate_encryption_key
        validate_encryption_key()


@lru_cache
def get_settings() -> "Settings":
    s = Settings()
    return s


settings = get_settings()
