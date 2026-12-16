# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""رمزنگاریِ متقارن (Fernet) برای فیلدهای حساس دیتابیس (پسورد/توکن پنل‌ها).

کلید از ENCRYPTION_KEY در .env خوانده می‌شود و **اجباری** است (fail-closed):
اگر تنظیم نشده باشد، ماژول با خطای واضح بالا نمی‌آید — دیگر کلید موقتِ
تصادفی ساخته نمی‌شود، چون با ری‌استارت ربات پسورد/توکن پنل‌های ذخیره‌شده
برای همیشه غیرقابل‌بازیابی می‌شدند و خطا بی‌سروصدا پنهان می‌ماند.

تولید یک کلید جدید (setup.sh خودش این کار را می‌کند):
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
و مقدار خروجی را در .env بگذارید:  ENCRYPTION_KEY=<خروجی>
این کلید را هرگز عوض نکنید و از آن بکاپ امن نگه دارید؛ بدون آن داده‌های
رمزشده‌ی دیتابیس قابل خواندن نیستند.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os

from cryptography.fernet import Fernet, InvalidToken

log = logging.getLogger(__name__)


class EncryptionKeyError(RuntimeError):
    """ENCRYPTION_KEY تنظیم نشده یا نامعتبر است — ربات نباید بالا بیاید."""


class DecryptionError(RuntimeError):
    """رمزگشایی ناموفق بود (کلید اشتباه/عوض‌شده یا داده‌ی خراب).

    قبلاً در این حالت خودِ متن رمزشده برگردانده می‌شد و مثلاً به‌عنوان پسورد
    پنل استفاده می‌شد؛ حالا خطا صریح است تا مشکل دیده و اصلاح شود.
    """


_MISSING_MSG = (
    "ENCRYPTION_KEY در .env تنظیم نشده است و ربات بدون آن بالا نمی‌آید "
    "(برای جلوگیری از ذخیره‌ی پسورد/توکن پنل‌ها با کلید موقت و از دست "
    "رفتنشان بعد از ری‌استارت). یک کلید بسازید:\n"
    "  python -c \"from cryptography.fernet import Fernet; "
    "print(Fernet.generate_key().decode())\"\n"
    "و خروجی را در .env بگذارید: ENCRYPTION_KEY=<خروجی>"
)


def _derive_key(raw: str) -> bytes:
    """اگر مقدار ENCRYPTION_KEY یک کلید معتبر Fernet (۴۴ کاراکتر urlsafe-base64)
    نبود، برای سازگاری با نصب‌های قدیمی از آن با SHA-256 کلید ساخته می‌شود.
    نصب‌های جدید باید کلید واقعی Fernet داشته باشند (setup.sh همان را می‌سازد)."""
    try:
        Fernet(raw.encode())
        return raw.encode()
    except Exception:
        log.warning(
            "ENCRYPTION_KEY قالب کلید Fernet ندارد؛ برای سازگاری با نصب "
            "قدیمی از آن کلید مشتق شد. پیشنهاد: با کلید واقعی Fernet "
            "جایگزینش کنید (فقط وقتی هیچ داده‌ی رمزشده‌ای با کلید فعلی "
            "ندارید، وگرنه داده‌های قبلی خوانده نمی‌شوند).")
        digest = hashlib.sha256(raw.encode()).digest()
        return base64.urlsafe_b64encode(digest)


def load_fernet(raw: str | None = None) -> Fernet:
    """ساخت Fernet از ENCRYPTION_KEY؛ نبود کلید = خطای صریح (fail-closed)."""
    if raw is None:
        raw = os.getenv("ENCRYPTION_KEY", "")
    raw = (raw or "").strip()
    if not raw:
        raise EncryptionKeyError(_MISSING_MSG)
    return Fernet(_derive_key(raw))


def validate_encryption_key() -> None:
    """بررسی وجود کلید هنگام استارت (از app.config.Settings.validate)."""
    load_fernet()


# ساخت در زمان import عمدی است: اگر کلید نباشد، هر مسیری که به رمزنگاری
# نیاز دارد همان اول با خطای واضح متوقف می‌شود، نه وسط کار با داده‌ی خراب.
_fernet = load_fernet()


def encrypt_str(value: str) -> str:
    """رمزنگاری یک رشته؛ رشته‌ی خالی بدون رمزنگاری برمی‌گردد."""
    if not value:
        return ""
    return _fernet.encrypt(value.encode()).decode()


def decrypt_str(token: str) -> str:
    """رمزگشایی؛ شکست = DecryptionError (هرگز خودِ متن رمزشده برنمی‌گردد)."""
    if not token:
        return ""
    try:
        return _fernet.decrypt(token.encode()).decode()
    except (InvalidToken, ValueError, TypeError) as e:
        raise DecryptionError(
            "رمزگشایی داده‌ی حساس ناموفق بود — احتمالاً ENCRYPTION_KEY "
            "عوض شده یا با کلید دیگری ذخیره شده است. کلید اصلی را در "
            ".env برگردانید.") from e
