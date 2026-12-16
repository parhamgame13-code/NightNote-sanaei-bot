# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""رمزنگاریِ متقارن (Fernet) برای فیلدهای حساس دیتابیس (پسورد/توکن پنل‌ها).

کلید از ENCRYPTION_KEY در .env خوانده می‌شود. اگر تنظیم نشده باشد، یک کلید موقت
تصادفی در حافظه ساخته می‌شود (فقط برای جلوگیری از کرش) و در لاگ هشدار داده
می‌شود — چون با ری‌استارت ربات، مقادیر رمزشده‌ی قبلی دیگر قابل بازیابی نیستند.
برای production حتماً ENCRYPTION_KEY را در .env ثابت نگه دارید.

تولید یک کلید جدید:
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os

from cryptography.fernet import Fernet, InvalidToken

log = logging.getLogger(__name__)

_RAW_KEY = os.getenv("ENCRYPTION_KEY", "").strip()


def _derive_key(raw: str) -> bytes:
    """اگر مقدار ENCRYPTION_KEY یک کلید معتبر Fernet (۴۴ کاراکتر urlsafe-base64) نبود،
    از آن یک کلید ۳۲ بایتی معتبر با هش SHA-256 می‌سازیم تا کاربر مجبور به تولید
    دستیِ کلید با فرمت خاص نباشد."""
    try:
        Fernet(raw.encode())
        return raw.encode()
    except Exception:
        digest = hashlib.sha256(raw.encode()).digest()
        return base64.urlsafe_b64encode(digest)


if _RAW_KEY:
    _KEY = _derive_key(_RAW_KEY)
else:
    log.warning(
        "ENCRYPTION_KEY در .env تنظیم نشده! یک کلید موقت تصادفی ساخته شد — "
        "با ری‌استارت ربات، پسورد/توکن پنل‌های ذخیره‌شده قابل بازیابی نخواهند بود. "
        "لطفاً هرچه سریع‌تر یک ENCRYPTION_KEY ثابت در .env تنظیم کنید."
    )
    _KEY = Fernet.generate_key()

_fernet = Fernet(_KEY)


def encrypt_str(value: str) -> str:
    """رمزنگاری یک رشته؛ رشته‌ی خالی بدون رمزنگاری برمی‌گردد."""
    if not value:
        return ""
    return _fernet.encrypt(value.encode()).decode()


def decrypt_str(token: str) -> str:
    """رمزگشایی؛ اگر مقدار قابل رمزگشایی نبود (مثلاً داده‌ی قدیمیِ plain-text)
    خودِ مقدار را بدون تغییر برمی‌گرداند تا از کرش جلوگیری شود."""
    if not token:
        return ""
    try:
        return _fernet.decrypt(token.encode()).decode()
    except (InvalidToken, ValueError, Exception):
        return token
