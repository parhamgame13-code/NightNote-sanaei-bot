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
می‌خواهی به یک مشتری خاص کانفیگ اضافه بدهی.

امنیت واکشی لینک زنده (ضد SSRF): فقط http/https، فقط هاست عمومی
(private/loopback/link-local/reserved مسدود، شامل ریدایرکت به آن‌ها)،
resolver پین‌شده روی IPهای اعتبارسنجی‌شده (ضد DNS-rebinding)، تایم‌اوت
و سقف حجم و بررسی content-type.
"""
from __future__ import annotations

import asyncio
import base64
import ipaddress
import logging
import re
import socket
from typing import List, Optional
from urllib.parse import urljoin, urlparse

import aiohttp
from aiohttp.abc import AbstractResolver

from app.database.db import get_session
from app.database.models import SubBackup
from app.panel.xui import set_remark

log = logging.getLogger("sub_backup")

_SCHEME_RE = re.compile(r"^[a-zA-Z0-9+.\-]+://")
_KNOWN_PREFIXES = ("vless://", "vmess://", "trojan://", "ss://", "ssr://",
                   "hysteria://", "hysteria2://", "hy2://", "tuic://", "wireguard://")

_MAX_FETCH_BYTES = 1024 * 1024       # ۱ مگابایت برای یک ساب بیش از کافی است
_MAX_CONFIGS = 200
_MAX_LINE_LEN = 8192
_MAX_REDIRECTS = 3
_FETCH_TIMEOUT = aiohttp.ClientTimeout(total=10, connect=5, sock_read=5)
# content-typeهای واضحاً باینری/نامربوط رد می‌شوند؛ بقیه (text/plain،
# application/json/yaml، octet-stream و...) با پارس واقعی سنجیده می‌شوند.
_BLOCKED_CONTENT_TYPES = (
    "image/", "video/", "audio/", "font/", "application/pdf",
    "application/zip", "application/gzip", "application/x-tar",
    "application/x-executable", "application/x-msdownload",
)


def _looks_like_configs(text: str) -> bool:
    t = (text or "").strip()
    return any(t.startswith(p) for p in _KNOWN_PREFIXES)


def parse_config_lines(text: str) -> List[str]:
    """متن (چه خامِ کانفیگ‌ها، چه یک بلاک base64 مثل خروجی ساب پنل‌ها) را به
    لیست خط‌به‌خط کانفیگ تبدیل می‌کند. اگر خودِ متن base64 بود، دیکد می‌شود."""
    stripped = (text or "").strip()[:_MAX_FETCH_BYTES]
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
    return [ln for ln in lines
            if _SCHEME_RE.match(ln) and len(ln) <= _MAX_LINE_LEN][:_MAX_CONFIGS]


def parse_ids_csv(raw: str) -> List[int]:
    ids: List[int] = []
    for part in (raw or "").split(","):
        part = part.strip()
        if part.isdigit():
            v = int(part)
            if v not in ids:
                ids.append(v)
    return ids


# ── ضد SSRF ────────────────────────────────────────────────────────────

def _is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    return bool(ip.is_global) and not (
        ip.is_private or ip.is_loopback or ip.is_link_local
        or ip.is_multicast or ip.is_reserved or ip.is_unspecified)


def validate_backup_url(url: str) -> Optional[str]:
    """بررسی ایستای URL قبل از هر واکشی. None یعنی مجاز؛ وگرنه دلیل رد.
    (بررسی IP نهایی در resolver انجام می‌شود.)"""
    try:
        u = urlparse((url or "").strip())
    except Exception:
        return "unparseable url"
    if u.scheme not in ("http", "https"):
        return f"scheme not allowed: {u.scheme!r}"
    if u.username or u.password:
        return "credentials in url not allowed"
    host = (u.hostname or "").strip().lower()
    if not host:
        return "missing host"
    if host in ("localhost",) or host.endswith((".localhost", ".local", ".internal")):
        return "local hostname not allowed"
    try:
        ipaddress.ip_address(host)
        if not _is_public_ip(host):
            return "non-public ip literal"
    except ValueError:
        pass  # نام دامنه است؛ IPها در resolver چک می‌شوند
    return None


class _PublicOnlyResolver(AbstractResolver):
    """resolverی که فقط IP عمومی برمی‌گرداند و همان‌ها را به aiohttp
    می‌دهد تا اتصال دقیقاً به IP اعتبارسنجی‌شده برود (بدون پنجره‌ی
    DNS-rebinding بین چک و اتصال)."""

    async def resolve(self, host, port=0, family=socket.AF_INET):
        loop = asyncio.get_running_loop()
        infos = await loop.getaddrinfo(host, port, family=socket.AF_UNSPEC,
                                       type=socket.SOCK_STREAM)
        out = []
        for fam, _type, proto, _canon, sockaddr in infos:
            ip = sockaddr[0]
            if not _is_public_ip(ip):
                raise OSError(f"blocked non-public address for {host!r}")
            out.append({
                "hostname": host, "host": ip, "port": sockaddr[1],
                "family": fam, "proto": proto, "flags": socket.AI_NUMERICHOST,
            })
        if not out:
            raise OSError(f"no public address for {host!r}")
        return out

    async def close(self) -> None:
        pass


async def _fetch_url_text(url: str) -> str:
    """واکشی امن متن ساب با ریدایرکت دستی (هر مقصد دوباره اعتبارسنجی
    می‌شود) و سقف حجم. در هر خطا/رد، رشته‌ی خالی."""
    current = url
    connector = aiohttp.TCPConnector(resolver=_PublicOnlyResolver(),
                                     family=socket.AF_UNSPEC, ssl=True)
    async with aiohttp.ClientSession(timeout=_FETCH_TIMEOUT,
                                     connector=connector) as session:
        for _ in range(_MAX_REDIRECTS + 1):
            reason = validate_backup_url(current)
            if reason:
                log.warning("sub-backup fetch blocked (%s)", reason)
                return ""
            async with session.get(current, allow_redirects=False) as resp:
                if resp.status in (301, 302, 303, 307, 308):
                    location = resp.headers.get("Location", "")
                    if not location:
                        return ""
                    current = urljoin(current, location)
                    continue
                if resp.status != 200:
                    log.warning("sub-backup fetch status=%s", resp.status)
                    return ""
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if any(ctype.startswith(b) for b in _BLOCKED_CONTENT_TYPES):
                    log.warning("sub-backup fetch blocked content-type=%s", ctype)
                    return ""
                body = bytearray()
                async for chunk in resp.content.iter_chunked(65536):
                    body.extend(chunk)
                    if len(body) > _MAX_FETCH_BYTES:
                        log.warning("sub-backup fetch exceeded size cap")
                        return ""
                return bytes(body).decode("utf-8", "ignore")
    log.warning("sub-backup fetch: too many redirects")
    return ""


async def fetch_backup_raw_configs(backup: SubBackup) -> List[str]:
    """کانفیگ‌های خامِ یک بک‌آپ را برمی‌گرداند (بدون نام‌گذاری هنوز)."""
    if backup.source_type == "raw":
        return parse_config_lines(backup.raw_configs or "")
    url = (backup.source_url or "").strip()
    if not url:
        return []
    try:
        text = await _fetch_url_text(url)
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
    return all_configs[:_MAX_CONFIGS]
