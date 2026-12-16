# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""بک‌آپ‌های شخصیِ ساب.

ادمین می‌تواند چند «منبع بک‌آپ» بسازد (هرکدام یا یک لینک ساب زنده، یا یک
تکه متن خام کانفیگ که مستقیم پیست شده) و بعد هرکدام را جداگانه به سرویسِ
هر مشتری وصل کند. کانفیگ‌های این بک‌آپ‌ها، با نامِ خودِ همان بک‌آپ (یا
اندیس خودکار اگر اسمی داده نشده)، به لیست کانفیگ‌های ساب هوشمند آن مشتری
اضافه می‌شوند — مثلاً برای وقتی پنل اصلی سرویس از کار افتاده یا صرفاً
می‌خواهی به یک مشتری خاص کانفیگ اضافه بدهی."""
from __future__ import annotations

import base64
import logging
import re
from typing import List

import aiohttp

from app.database.db import get_session
from app.database.models import SubBackup
from app.panel.xui import set_remark

log = logging.getLogger("sub_backup")

_SCHEME_RE = re.compile(r"^[a-zA-Z0-9+.\-]+://")
_KNOWN_PREFIXES = ("vless://", "vmess://", "trojan://", "ss://", "ssr://",
                   "hysteria://", "hysteria2://", "hy2://", "tuic://", "wireguard://")


def _looks_like_configs(text: str) -> bool:
    t = (text or "").strip()
    return any(t.startswith(p) for p in _KNOWN_PREFIXES)


def parse_config_lines(text: str) -> List[str]:
    """متن (چه خامِ کانفیگ‌ها، چه یک بلاک base64 مثل خروجی ساب پنل‌ها) را به
    لیست خط‌به‌خط کانفیگ تبدیل می‌کند. اگر خودِ متن base64 بود، دیکد می‌شود."""
    stripped = (text or "").strip()
    if not stripped:
        return []
    if not _looks_like_configs(stripped):
        try:
            padded = stripped + "=" * (-len(stripped) % 4)
            decoded = base64.b64decode(padded).decode("utf-8", "ignore")
            if _looks_like_configs(decoded):
                stripped = decoded
        except Exception:
            pass
    lines = [ln.strip() for ln in stripped.splitlines() if ln.strip()]
    return [ln for ln in lines if _SCHEME_RE.match(ln)]


def parse_ids_csv(raw: str) -> List[int]:
    ids: List[int] = []
    for part in (raw or "").split(","):
        part = part.strip()
        if part.isdigit():
            v = int(part)
            if v not in ids:
                ids.append(v)
    return ids


async def fetch_backup_raw_configs(backup: SubBackup) -> List[str]:
    """کانفیگ‌های خامِ یک بک‌آپ را برمی‌گرداند (بدون نام‌گذاری هنوز)."""
    if backup.source_type == "raw":
        return parse_config_lines(backup.raw_configs or "")
    url = (backup.source_url or "").strip()
    if not url:
        return []
    try:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as resp:
                text = await resp.text(errors="ignore")
        return parse_config_lines(text)
    except Exception:
        log.warning("fetch_backup_raw_configs failed for backup_id=%s", backup.id, exc_info=True)
        return []


def label_backup_configs(configs: List[str], backup: SubBackup) -> List[str]:
    """اسم نمایشی هر کانفیگ این بک‌آپ را ست می‌کند: اگر ادمین موقع ساخت اسم
    داده (مثلاً «بک‌آپ آلمان ۱»)، همان استفاده می‌شود؛ وگرنه پیش‌فرض
    «بک‌آپ #<id>». اگر بک‌آپ چند کانفیگ داشته باشد، اندیس (#1، #2، ...) هم
    به هرکدام اضافه می‌شود تا با هم قاطی نشوند."""
    label_base = (backup.name or "").strip() or f"بک‌آپ #{backup.id}"
    n = len(configs)
    out = []
    for idx, cfg in enumerate(configs, start=1):
        label = f"{label_base} #{idx}" if n > 1 else label_base
        out.append(set_remark(cfg, label))
    return out


async def get_backup_configs_for_ids(backup_ids: List[int]) -> List[str]:
    """برای یک لیست آیدیِ بک‌آپ (که روی یک سرویس مشخص فعال شده)، همه‌ی
    کانفیگ‌های نام‌گذاری‌شده‌ی همه‌ی آن‌ها را برمی‌گرداند. خطای هر بک‌آپ
    جدا مدیریت می‌شود تا یک منبع خراب، بقیه را از کار نیندازد."""
    if not backup_ids:
        return []
    with get_session() as s:
        backups = (s.query(SubBackup)
                   .filter(SubBackup.id.in_(backup_ids), SubBackup.is_active.is_(True))
                   .all())
        s.expunge_all()
    all_configs: List[str] = []
    for b in backups:
        try:
            raw = await fetch_backup_raw_configs(b)
            all_configs.extend(label_backup_configs(raw, b))
        except Exception:
            log.warning("processing backup_id=%s failed", getattr(b, "id", None), exc_info=True)
    return all_configs
