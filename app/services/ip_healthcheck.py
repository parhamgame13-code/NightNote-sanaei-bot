# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""بررسی سلامت/سرعت آی‌پی‌های تمیز (clean_ips) پیش از انتخاب برای ساب.

یک TCP-connect ساده (سریع‌تر از هندشیک کامل TLS) به هر IP زده می‌شود و
فقط IPهای سالم، مرتب‌شده بر اساس تأخیر (سریع‌ترین اول)، برگردانده
می‌شوند. «سالم» یعنی اتصال برقرار شد و بلافاصله از طرف سرور بسته/ریست
نشد؛ پاسخ مبهم (بسته‌شدن فوری، خطا، تایم‌اوت) سالم حساب نمی‌شود.
اگر هیچ‌کدام سالم نبودند لیست خالی برمی‌گردد تا صدا‌زننده خودش تصمیم
بگیرد (قبلاً لیست خام برگردانده می‌شد و IP مرده «سالم» جا زده می‌شد).

برای جلوگیری از فشار زیاد روی سرور، نتیجه به ازای (پنل، پورت، خودِ
لیست IPها) چند دقیقه در حافظه کش می‌شود و هم‌زمانی/تعداد/تایم‌اوت
همه سقف دارند.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Dict, List, Optional, Tuple

log = logging.getLogger("ip_healthcheck")

# کش درون‌حافظه‌ای: (panel_id, port, ips) -> (timestamp, [ip, ...])
_CACHE: Dict[Tuple[int, int, Tuple[str, ...]], Tuple[float, List[str]]] = {}
_CACHE_TTL_SECONDS = 150  # ۲.۵ دقیقه
_LOCKS: Dict[Tuple[int, int, Tuple[str, ...]], asyncio.Lock] = {}

_MAX_IPS = 100
_MAX_CONCURRENCY = 20
_MIN_TIMEOUT, _MAX_TIMEOUT = 0.2, 5.0
# بعد از connect این‌قدر صبر می‌کنیم؛ اگر سرور فوراً بست/ریست کرد،
# اتصال «مبهم» است و سالم حساب نمی‌شود.
_CLOSE_GRACE_SECONDS = 0.05


async def check_ip_health(ip: str, port: int, timeout: float = 2.5) -> Optional[float]:
    """یک TCP-connect ساده به (ip, port) می‌زند. اگر وصل شد و باز ماند،
    تأخیر به میلی‌ثانیه برمی‌گردد؛ در غیر این صورت None."""
    ip = (ip or "").strip().strip("[]")
    if not ip or not (1 <= int(port or 0) <= 65535):
        return None
    timeout = min(max(float(timeout), _MIN_TIMEOUT), _MAX_TIMEOUT)
    start = time.monotonic()
    writer = None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(ip, int(port)), timeout=timeout)
        elapsed_ms = (time.monotonic() - start) * 1000
        # سرور سالمِ TLS/WS اول چیزی نمی‌فرستد ولی اتصال را هم فوراً
        # نمی‌بندد. EOF/ریست فوری یعنی مقصد واقعی نیست (مثلاً فیلترینگ
        # یا پورت اشتباه) — سالم حسابش نکن.
        try:
            data = await asyncio.wait_for(reader.read(1), _CLOSE_GRACE_SECONDS)
            if data == b"":
                return None
        except asyncio.TimeoutError:
            pass  # باز و ساکت = رفتار مورد انتظار
        except Exception:
            return None
        return elapsed_ms
    except Exception:
        return None
    finally:
        if writer is not None:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass


async def rank_clean_ips(ips: List[str], port: int, concurrency: int = 10,
                         timeout: float = 2.5) -> List[str]:
    """همه‌ی ips را موازی (با سقف هم‌زمانی/تعداد/تایم‌اوت) چک می‌کند،
    فقط سالم‌ها را نگه می‌دارد و بر اساس تأخیر صعودی مرتب می‌کند.
    اگر هیچ‌کدام سالم نبودند، لیست خالی برمی‌گردد."""
    # یکتا، بدون خالی، با سقف تعداد
    unique = list(dict.fromkeys(
        (ip or "").strip() for ip in (ips or []) if (ip or "").strip()))[:_MAX_IPS]
    if not unique:
        return []
    concurrency = min(max(int(concurrency or 1), 1), _MAX_CONCURRENCY)
    sem = asyncio.Semaphore(concurrency)

    async def _probe(ip: str) -> Tuple[str, Optional[float]]:
        async with sem:
            return ip, await check_ip_health(ip, port, timeout=timeout)

    results = await asyncio.gather(*[_probe(ip) for ip in unique],
                                   return_exceptions=True)
    healthy: List[Tuple[str, float]] = []
    for r in results:
        if isinstance(r, Exception):
            continue
        ip, lat = r
        if lat is not None:
            healthy.append((ip, lat))
    if not healthy:
        log.warning("clean-ip healthcheck: none of %d ip(s) healthy on port %s",
                    len(unique), port)
        return []
    healthy.sort(key=lambda x: x[1])
    return [ip for ip, _ in healthy]


async def get_ranked_clean_ips(panel_id: int, ips: List[str], port: int) -> List[str]:
    """نسخه‌ی کش‌شده‌ی rank_clean_ips. کلید کش شامل خود لیست IPها و
    پورت است تا تغییر لیست پنل، نتیجه‌ی کهنه ندهد؛ قفل per-key هم
    جلوی stampede (چند درخواست هم‌زمان = چند دور چک) را می‌گیرد."""
    key = (int(panel_id or 0), int(port or 0),
           tuple((ip or "").strip() for ip in (ips or []) if (ip or "").strip()))
    now = time.monotonic()
    cached = _CACHE.get(key)
    if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
        return list(cached[1])
    lock = _LOCKS.setdefault(key, asyncio.Lock())
    async with lock:
        now = time.monotonic()
        cached = _CACHE.get(key)
        if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
            return list(cached[1])
        ranked = await rank_clean_ips(list(key[2]), port)
        _CACHE[key] = (now, list(ranked))
        if len(_CACHE) > 256:  # سقف حافظه‌ی کش/قفل‌ها
            for old in [k for k, (ts, _) in _CACHE.items()
                        if now - ts > _CACHE_TTL_SECONDS]:
                _CACHE.pop(old, None)
                _LOCKS.pop(old, None)
        return ranked
