# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""بررسی سلامت/سرعت آی‌پی‌های تمیز (clean_ips) پیش از انتخاب برای ساب.

قبلاً pick_clean_ips به‌صورت کاملاً رندوم از لیست انتخاب می‌کرد، بدون اینکه
بداند آن IP الان بالاست یا نه. این ماژول یک TCP-connect ساده (سریع‌تر از
هندشیک کامل TLS) به هر IP می‌زند و فقط IPهای سالم را، مرتب‌شده بر اساس
تأخیر (سریع‌ترین اول)، برمی‌گرداند.

برای جلوگیری از فشار زیاد روی سرور (هر بازدید صفحه‌ی ساب یعنی یک دور
health-check)، نتیجه به ازای هر پنل چند دقیقه در حافظه کش می‌شود.
"""
from __future__ import annotations

import asyncio
import time
from typing import Dict, List, Optional, Tuple

# کش ساده‌ی درون‌حافظه‌ای: panel_id -> (timestamp, [ip1, ip2, ...] مرتب‌شده)
_CACHE: Dict[int, Tuple[float, List[str]]] = {}
_CACHE_TTL_SECONDS = 150  # ۲.۵ دقیقه


async def check_ip_health(ip: str, port: int, timeout: float = 2.5) -> Optional[float]:
    """یک TCP-connect ساده به (ip, port) می‌زند. اگر وصل شد، تأخیر به
    میلی‌ثانیه برمی‌گردد؛ اگر نشد (تایم‌اوت/رد شد/خطا)، None برمی‌گردد."""
    start = time.monotonic()
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(ip, port), timeout=timeout
        )
        elapsed_ms = (time.monotonic() - start) * 1000
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return elapsed_ms
    except Exception:
        return None


async def rank_clean_ips(ips: List[str], port: int, concurrency: int = 10) -> List[str]:
    """همه‌ی ips را موازی (با محدودیت concurrency) چک می‌کند، فقط سالم‌ها را
    نگه می‌دارد و بر اساس تأخیر صعودی مرتب می‌کند. اگر هیچ‌کدام سالم نبودند
    (مثلاً به‌خاطر قطعی موقت شبکه‌ی خودِ سرور)، fail-soft: همان لیست خام
    اولیه برگردانده می‌شود تا کاربر بی‌کانفیگ نماند."""
    if not ips:
        return []
    sem = asyncio.Semaphore(concurrency)

    async def _probe(ip: str) -> Tuple[str, Optional[float]]:
        async with sem:
            latency = await check_ip_health(ip, port)
            return ip, latency

    results = await asyncio.gather(*[_probe(ip) for ip in ips])
    healthy = [(ip, lat) for ip, lat in results if lat is not None]
    if not healthy:
        return list(ips)
    healthy.sort(key=lambda x: x[1])
    return [ip for ip, _ in healthy]


async def get_ranked_clean_ips(panel_id: int, ips: List[str], port: int) -> List[str]:
    """نسخه‌ی کش‌شده‌ی rank_clean_ips به ازای هر پنل. اگر کش تازه باشد
    (کمتر از _CACHE_TTL_SECONDS از آخرین چک گذشته)، بدون درخواست شبکه‌ی
    جدید همان نتیجه‌ی کش‌شده برمی‌گردد."""
    now = time.monotonic()
    cached = _CACHE.get(panel_id)
    if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
        return cached[1]
    ranked = await rank_clean_ips(ips, port)
    _CACHE[panel_id] = (now, ranked)
    return ranked
