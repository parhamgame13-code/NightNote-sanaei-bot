# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""مبدّل قیمت زنده: تومان ⇄ TON ⇄ Telegram Stars

منابع نرخ:
  • قیمت لحظه‌ای TON به دلار  → از CoinGecko (با کلید .env؛ روی سرور خارجی هم کار می‌کند)
  • نرخ دلار/تومان            → از قیمت لحظه‌ای جفت‌ارز USDT/تومان در صرافی بیت‌پین (Bitpin)
  • قیمت هر Star به دلار       → دستی توسط ادمین با /setrate star_usd

نکته: اندپوینت بیت‌پین پابلیک است و کلید/ثبت‌نام لازم ندارد. چون تتر (USDT) همیشه
معادل ۱ دلار آمریکاست، قیمت جفت‌ارز USDT_IRT دقیقاً همان نرخ دلار آزاد به تومان
است (IRT یعنی تومان، نه ریال). در صورت نیاز با BITPIN_FACTOR قابل کالیبره است.
در صورت خطا یا غیرفعال بودن، از آخرین مقدار ذخیره‌شده/تنظیم دستی یا مقدار پیش‌فرض استفاده می‌شود.
"""
from __future__ import annotations

import math
import time
from typing import Optional

import aiohttp

from app.config import settings
from app.database.db import get_setting, set_setting

# مقادیر پیش‌فرض (فقط در صورت نبود تنظیم یا خطای شبکه)
DEFAULT_USD_TOMAN = 70000
DEFAULT_STAR_USD = 0.015
DEFAULT_TON_USD = 5.0

_TTL = 120  # ثانیه
_ton_cache = {"price": None, "ts": 0.0}
_usd_cache = {"toman": None, "ts": 0.0}


def _positive_or_default(value, default: float) -> float:
    """نرخ معتبر (مثبت و متناهی) یا مقدار پیش‌فرض؛ نرخ خراب هرگز قیمت را صفر/منفی نمی‌کند."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) and value > 0 else default


def _valid_amount(amount) -> Optional[float]:
    """مبلغ مثبت و متناهی، وگرنه None."""
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return None
    return amount if math.isfinite(amount) and amount > 0 else None


# ---------------- CoinGecko: قیمت TON ----------------
def _cg_headers() -> dict:
    h = {"Accept": "application/json", "User-Agent": "sanaei-bot/1.0"}
    if settings.COINGECKO_API_KEY and settings.COINGECKO_KEY_HEADER:
        h[settings.COINGECKO_KEY_HEADER] = settings.COINGECKO_API_KEY
    return h


async def get_ton_usd() -> float:
    """قیمت لحظه‌ای TON به دلار از CoinGecko با کش ۲ دقیقه‌ای و پشتیبان."""
    now = time.time()
    if _ton_cache["price"] and now - _ton_cache["ts"] < _TTL:
        return _ton_cache["price"]

    base = settings.COINGECKO_API_BASE.rstrip("/")
    url = f"{base}/simple/price?ids=the-open-network&vs_currencies=usd"
    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as s:
            async with s.get(url, headers=_cg_headers()) as resp:
                data = await resp.json(content_type=None)
        price = float(data["the-open-network"]["usd"])
        if math.isfinite(price) and price > 0:
            _ton_cache.update(price=price, ts=now)
            try:
                set_setting("ton_usd_fallback", str(price))
            except Exception:
                pass
            return price
    except Exception:
        pass
    return _positive_or_default(
        get_setting("ton_usd_fallback", str(DEFAULT_TON_USD)), DEFAULT_TON_USD)


# ---------------- بیت‌پین (Bitpin): نرخ دلار→تومان از روی USDT/IRT ----------------
async def fetch_usd_toman_live() -> float:
    """نرخ زنده‌ی دلار/تومان از قیمت لحظه‌ای جفت‌ارز USDT_IRT در صرافی بیت‌پین.

    اندپوینت پابلیک است (بدون نیاز به کلید API). با کش و پشتیبان.
    اگر BITPIN_ENABLED خاموش باشد، مستقیماً مقدار دستی (/setrate usd_toman) برگردانده می‌شود.
    """
    if not settings.BITPIN_ENABLED:
        return get_usd_toman()

    now = time.time()
    if _usd_cache["toman"] and now - _usd_cache["ts"] < _TTL:
        return _usd_cache["toman"]

    base = settings.BITPIN_API_BASE.rstrip("/")
    url = f"{base}/mkt/tickers/"
    symbol = settings.BITPIN_USDT_SYMBOL or "USDT_IRT"
    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as s:
            async with s.get(url, headers={"Accept": "application/json"}) as resp:
                data = await resp.json(content_type=None)
        row = next((d for d in data if d.get("symbol") == symbol), None)
        price_irt = float(row["price"])  # قیمت به تومان (IRT)، نیازی به تبدیل از ریال نیست
        factor = _positive_or_default(settings.BITPIN_FACTOR, 1.0)
        toman = round(price_irt * factor) if math.isfinite(price_irt) else 0
        if toman > 0:
            _usd_cache.update(toman=toman, ts=now)
            try:
                set_setting("usd_toman", str(toman))
            except Exception:
                pass
            return toman
    except Exception:
        pass
    return get_usd_toman()


def get_usd_toman() -> float:
    """نرخ دلار/تومان (نسخه sync): اول کش زنده، سپس تنظیمات دیتابیس (دستی)، سپس پیش‌فرض."""
    cached = _positive_or_default(_usd_cache["toman"], 0)
    if cached:
        return cached
    try:
        raw = get_setting("usd_toman", str(DEFAULT_USD_TOMAN))
    except Exception:
        raw = None
    return _positive_or_default(raw, DEFAULT_USD_TOMAN)


def get_star_usd() -> float:
    try:
        raw = get_setting("star_usd", str(DEFAULT_STAR_USD))
    except Exception:
        raw = None
    return _positive_or_default(raw, DEFAULT_STAR_USD)


async def refresh_rates() -> None:
    """به‌روزرسانی دوره‌ای نرخ‌ها (TON از CoinGecko و دلار از بیت‌پین) — برای زمان‌بند."""
    await get_ton_usd()
    await fetch_usd_toman_live()


# ---------------- توابع تبدیل ----------------
# قاعده‌ی گردکردن پولی: مبلغی که کاربر می‌پردازد (Stars/TON) همیشه به بالا
# (ceil) گرد می‌شود تا هرگز کمتر از معادل تومانی پرداخت نکند؛ مبلغی که به
# کیف‌پولش برمی‌گردد (stars_to_toman) به پایین (floor) تا بیش از حق شارژ نشود.
# قبلاً round بود: شارژ ۱۰۰۰ تومانی با ۱ استار ممکن بود و تکرارش تا ~۵۰٪
# تخفیف سیستماتیک می‌داد.

TON_DECIMALS = 4


def ceil_stars(amount_toman: float, star_toman: float) -> int:
    """تعداد Stars لازم برای مبلغ تومانی؛ همیشه ceil، حداقل ۱. ورودی نامعتبر = ۰."""
    amount = _valid_amount(amount_toman)
    rate = _valid_amount(star_toman)
    if amount is None or rate is None:
        return 0
    return max(1, math.ceil(amount / rate))


def ceil_ton(amount_toman: float, usd_toman: float, ton_usd: float,
             decimals: int = TON_DECIMALS) -> float:
    """مقدار TON لازم برای مبلغ تومانی؛ ceil تا رقم اعشار مشخص. ورودی نامعتبر = ۰.

    با ceil، خطای گردکردن هرگز به نفع پرداخت‌کننده نیست؛ تنها کسر ممکن از
    تلورانس تأیید پرداخت TON (TON_TOLERANCE_PCT در app/services/ton.py) می‌آید
    و گردکردن چیزی به آن اضافه نمی‌کند.
    """
    amount = _valid_amount(amount_toman)
    usd_rate = _valid_amount(usd_toman)
    ton_rate = _valid_amount(ton_usd)
    if amount is None or usd_rate is None or ton_rate is None:
        return 0.0
    raw = (amount / usd_rate) / ton_rate
    factor = 10 ** decimals
    return math.ceil(raw * factor) / factor


async def toman_to_ton(amount_toman: float) -> float:
    if _valid_amount(amount_toman) is None:
        return 0.0
    usd_toman = await fetch_usd_toman_live()
    ton_usd = await get_ton_usd()
    return ceil_ton(amount_toman, usd_toman, ton_usd)


def toman_to_stars(amount_toman: float) -> int:
    if _valid_amount(amount_toman) is None:
        return 0
    return ceil_stars(amount_toman, get_star_usd() * get_usd_toman())


def stars_to_toman(stars: int) -> float:
    """معادل تومانی Stars پرداخت‌شده برای شارژ کیف‌پول؛ floor تا اضافه شارژ نشود."""
    count = _valid_amount(stars)
    if count is None:
        return 0
    return math.floor(count * get_star_usd() * get_usd_toman())


async def quote(amount_toman: float) -> dict:
    """خروجی کامل برای نمایش به کاربر (با نرخ‌های زنده)."""
    amount = _valid_amount(amount_toman) or 0.0
    usd_toman = await fetch_usd_toman_live()
    ton = await toman_to_ton(amount)
    stars = toman_to_stars(amount)
    return {
        "toman": int(amount),
        "ton": ton,
        "stars": stars,
        "usd": round(amount / usd_toman, 2) if usd_toman else 0,
        "ton_usd": await get_ton_usd(),
        "usd_toman": usd_toman,
    }
