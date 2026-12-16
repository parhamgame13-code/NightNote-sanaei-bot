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
        if price > 0:
            _ton_cache.update(price=price, ts=now)
            try:
                set_setting("ton_usd_fallback", str(price))
            except Exception:
                pass
            return price
    except Exception:
        pass
    try:
        return float(get_setting("ton_usd_fallback", str(DEFAULT_TON_USD)))
    except Exception:
        return DEFAULT_TON_USD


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
        factor = settings.BITPIN_FACTOR or 1.0
        toman = round(price_irt * factor)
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
    if _usd_cache["toman"]:
        return _usd_cache["toman"]
    try:
        return float(get_setting("usd_toman", str(DEFAULT_USD_TOMAN)))
    except Exception:
        return DEFAULT_USD_TOMAN


def get_star_usd() -> float:
    try:
        return float(get_setting("star_usd", str(DEFAULT_STAR_USD)))
    except Exception:
        return DEFAULT_STAR_USD


async def refresh_rates() -> None:
    """به‌روزرسانی دوره‌ای نرخ‌ها (TON از CoinGecko و دلار از بیت‌پین) — برای زمان‌بند."""
    await get_ton_usd()
    await fetch_usd_toman_live()


# ---------------- توابع تبدیل ----------------
async def toman_to_ton(amount_toman: float) -> float:
    usd_toman = await fetch_usd_toman_live()
    usd = amount_toman / usd_toman if usd_toman else 0
    ton_usd = await get_ton_usd()
    if ton_usd <= 0:
        return 0.0
    return round(usd / ton_usd, 4)


def toman_to_stars(amount_toman: float) -> int:
    star_toman = get_star_usd() * get_usd_toman()
    if star_toman <= 0:
        return 0
    return max(1, round(amount_toman / star_toman))


def stars_to_toman(stars: int) -> float:
    return round(stars * get_star_usd() * get_usd_toman())


async def quote(amount_toman: float) -> dict:
    """خروجی کامل برای نمایش به کاربر (با نرخ‌های زنده)."""
    usd_toman = await fetch_usd_toman_live()
    ton = await toman_to_ton(amount_toman)
    stars = toman_to_stars(amount_toman)
    return {
        "toman": int(amount_toman),
        "ton": ton,
        "stars": stars,
        "usd": round(amount_toman / usd_toman, 2) if usd_toman else 0,
        "ton_usd": await get_ton_usd(),
        "usd_toman": usd_toman,
    }
