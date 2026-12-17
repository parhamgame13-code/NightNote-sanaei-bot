# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""وب‌سرور داخلی ربات برای ساب دائمی: /sub/{token}

بر اساس User-Agent (تشخیص واحد در app.panel.sub_formats) مشخص می‌شود
درخواست از اپ VPN آمده (base64 خام / Clash YAML / sing-box JSON) یا از
مرورگر معمولی (صفحه‌ی HTML شیشه‌ای/دارک با QR و آمار مصرف). کنار
Polling ربات (در bot.py) بالا می‌آید و جلوی آن باید Nginx با HTTPS
پراکسی کند.

سخت‌گیری‌های امنیتی:
  • سرویس منقضی/غیرفعال/حجم‌تمام‌شده هیچ کانفیگ قابل‌استفاده‌ای نمی‌گیرد
    (نه کانفیگ پنل، نه بک‌آپ شخصی) — در هر فرمت؛ صفحه‌ی HTML هم فقط
    اطلاعیه‌ی وضعیت نشان می‌دهد.
  • توکن ساب هرگز لاگ نمی‌شود (access log هم redact می‌شود).
  • rate-limit به ازای IP و توکن؛ کش کوتاه‌مدت کانفیگ/ترافیک تا هر
    درخواست یعنی یک لاگین جدید به پنل نباشد.
  • GET هیچ تغییری در دیتابیس/پنل نمی‌دهد (auto-heal فقط در حافظه).
  • Cache-Control: no-store روی همه‌ی پاسخ‌های ساب و هدرهای امنیتی
    روی صفحه‌ی HTML.
"""
from __future__ import annotations

import asyncio
import base64
import datetime as dt
import hashlib
import json
import logging
import math
import re
import time
from collections import defaultdict, deque

from aiohttp import web
from aiohttp.web_log import AccessLogger

from app.config import settings
from app.database.db import get_session
from app.database.models import Panel, Service
from app.panel.sub_formats import (
    build_clash_yaml,
    build_singbox_json,
    detect_client_format,
)
from app.panel.xui import build_client_configs, make_client_from_panel
from app.webserver.template import render_sub_page

log = logging.getLogger("webserver")

# ── محدودیت‌ها ─────────────────────────────────────────────────────────
_MAX_TOKEN_LEN = 128
_MAX_CONFIGS = 200
_MAX_CONFIG_LEN = 8192
_MAX_BODY_BYTES = 1024 * 1024
_CACHE_TTL = 60.0          # ثانیه — کش کانفیگ/ترافیک هر سرویس
_RATE_WINDOW = 60.0        # ثانیه
_RATE_PER_IP = 60          # درخواست در دقیقه به ازای هر IP
_RATE_PER_TOKEN = 30       # درخواست در دقیقه به ازای هر توکن

# وضعیت‌هایی که در آن‌ها هیچ کانفیگی داده نمی‌شود
_BLOCKED_STATUSES = {"expired", "disabled", "deleted", "suspended", "quota"}


def _token_key(token: str) -> str:
    """کلید غیرقابل‌برگشت توکن برای rate-limit/لاگ — خود توکن هرگز
    ذخیره یا چاپ نمی‌شود."""
    return hashlib.sha256((token or "").encode()).hexdigest()[:16]


class _RedactingAccessLogger(AccessLogger):
    """access log پیش‌فرض aiohttp مسیر کامل (شامل توکن ساب) را چاپ
    می‌کند؛ اینجا توکن قبل از لاگ redact می‌شود."""

    _SUB_RE = re.compile(r"(/sub/)[^/\s\"']+")

    def log(self, request, response, time):  # noqa: A002 - امضای aiohttp
        try:
            request = request.clone(rel_url=request.rel_url.with_path(
                self._SUB_RE.sub(r"\1<redacted>", request.path)))
        except Exception:
            pass
        super().log(request, response, time)


class _RateLimiter:
    """sliding-window ساده‌ی درون‌حافظه‌ای."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def allow(self, key: str, limit: int) -> bool:
        now = time.monotonic()
        async with self._lock:
            q = self._hits[key]
            while q and now - q[0] > _RATE_WINDOW:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            # جلوگیری از رشد بی‌نهایت دیکشنری با کلیدهای یک‌بارمصرف
            if len(self._hits) > 10000:
                stale = [k for k, v in self._hits.items()
                         if not v or now - v[-1] > _RATE_WINDOW]
                for k in stale:
                    del self._hits[k]
            return True


_rate_limiter = _RateLimiter()

# کش کوتاه‌مدت: service_id -> (timestamp, configs) / (timestamp, traffic)
_config_cache: dict[int, tuple[float, list[str]]] = {}
_traffic_cache: dict[int, tuple[float, dict | None]] = {}


def _client_ip(request: web.Request) -> str:
    remote = request.remote or ""
    # فقط وقتی همسایه‌ی مستقیم loopback است (Nginx روی همان ماشین)
    # به X-Forwarded-For اعتماد می‌کنیم؛ وگرنه قابل جعل است.
    if remote in ("127.0.0.1", "::1"):
        xff = request.headers.get("X-Forwarded-For", "")
        if xff:
            return xff.split(",")[0].strip() or remote
    return remote or "unknown"


def _security_headers(resp: web.Response, *, html: bool = False) -> web.Response:
    resp.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    resp.headers["Pragma"] = "no-cache"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    # توکن در URL است؛ نباید در Referer به سایت‌های دیگر نشت کند
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["X-Frame-Options"] = "DENY"
    if html:
        resp.headers["Content-Security-Policy"] = (
            "default-src 'none'; "
            "style-src 'unsafe-inline' https://cdn.jsdelivr.net; "
            "font-src https://cdn.jsdelivr.net data:; "
            "img-src data:; "
            "script-src 'unsafe-inline'; "
            "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        )
        resp.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=(), payment=()")
    return resp


def build_info_config(*, disp_name: str, traffic: dict | None,
                      total_gb: int, expire_at) -> str | None:
    """کانفیگ اطلاعاتی اول ساب (JSON کامل Xray، فقط نمایشی): remarks آن
    حجم و روزهای باقی‌مانده را داخل اپ نشان می‌دهد، مثل فروشنده‌های
    حرفه‌ای. خروجی socks محلی است و کانفیگ واقعی کاربر را دست نمی‌زند.
    اگر نه traffic پنل باشد نه حجم سرویس، None برمی‌گردد (بدون آیتم)."""
    if traffic:
        total = int(traffic.get("total") or 0)
        if total <= 0 and total_gb:
            total = int(total_gb) * 1024 ** 3
        used = int(traffic.get("up") or 0) + int(traffic.get("down") or 0)
        remaining = "∞" if total <= 0 else f"{max(total - used, 0) / 1024 ** 3:.2f}GB"
    elif total_gb:
        remaining = f"{float(total_gb):.2f}GB"
    else:
        return None
    if expire_at:
        exp_utc = expire_at if expire_at.tzinfo else expire_at.replace(tzinfo=dt.UTC)
        days = max(math.ceil((exp_utc - dt.datetime.now(dt.UTC)).total_seconds() / 86400), 0)
        days_text = f"{days}Day"
    else:
        days_text = "∞Day"
    name = disp_name or "NightNote"
    cfg = {
        "dns": {"queryStrategy": "UseIP",
                "servers": [{"address": "8.8.8.8", "skipFallback": False}],
                "tag": "dns_out"},
        "inbounds": [
            {"listen": "127.0.0.1", "port": 10808, "protocol": "socks",
             "settings": {"auth": "noauth", "udp": True, "userLevel": 8},
             "sniffing": {"destOverride": ["http", "tls", "quic", "fakedns"],
                          "enabled": True},
             "tag": "mixed"},
            {"listen": "127.0.0.1", "port": 10809, "protocol": "http",
             "settings": {"userLevel": 8}, "tag": "http"},
        ],
        "log": {"loglevel": "warning"},
        "outbounds": [
            {"protocol": "socks",
             "settings": {"servers": [{"address": "127.0.0.1", "port": 1080}]},
             "tag": "proxy"},
            {"protocol": "freedom", "settings": {"redirect": ""}, "tag": "direct"},
            {"protocol": "blackhole",
             "settings": {"response": {"type": "http"}}, "tag": "block"},
        ],
        "policy": {"levels": {"8": {"connIdle": 300, "downlinkOnly": 1,
                                     "handshake": 4, "uplinkOnly": 1}},
                   "system": {"statsOutboundDownlink": True,
                              "statsOutboundUplink": True}},
        "remarks": f"{name} ❪{remaining}❫-❪{days_text}❫",
        "routing": {"domainStrategy": "AsIs",
                    "rules": [{"network": "tcp,udp", "outboundTag": "proxy",
                               "type": "field"}]},
        "stats": {},
    }
    return json.dumps(cfg, ensure_ascii=False, separators=(",", ":"))


def _apply_sub_headers(resp: web.Response, *, traffic: dict | None, total_gb: int,
                        expire_at, disp_name: str, token: str = "") -> None:
    """هدرهای استاندارد ساب (خوانده‌شده توسط اکثر اپ‌های v2ray/Clash/sing-box):
    Subscription-Userinfo، Profile-Update-Interval، Profile-Title و
    هدرهای اطلاعیه/پشتیبانی به سبک فروشنده‌های حرفه‌ای (announce،
    profile-web-page-url، support-url). اگر traffic لحظه‌ای در دسترس
    نبود، Subscription-Userinfo کلاً اضافه نمی‌شود (بهتر از نمایش عدد
    غلط/صفر داخل اپ کاربر است)."""
    if traffic:
        up = int(traffic.get("up") or 0)
        down = int(traffic.get("down") or 0)
        total_from_panel = int(traffic.get("total") or 0)
        total = total_from_panel or (int(total_gb) * 1024 ** 3 if total_gb else 0)
        parts = [f"upload={up}", f"download={down}", f"total={total}"]
        if expire_at:
            exp_utc = expire_at if expire_at.tzinfo else expire_at.replace(tzinfo=dt.UTC)
            parts.append(f"expire={int(exp_utc.timestamp())}")
        resp.headers["Subscription-Userinfo"] = "; ".join(parts)
    resp.headers["Profile-Update-Interval"] = "12"
    brand = (settings.SUB_BRAND_NAME or "NightNote").strip()
    if disp_name and brand.lower() not in disp_name.lower():
        title = f"{brand}-{disp_name}"
    else:
        title = disp_name or brand
    if title:
        title_b64 = base64.b64encode(title.encode()).decode()
        resp.headers["Profile-Title"] = f"base64:{title_b64}"
    # اطلاعیه‌ی بالای لیست کانفیگ‌ها در اپ (Happ/v2ray): متن فارسی
    # base64 با پیشوند base64: — قابل‌ویرایش از پنل ادمین (sub_announce).
    try:
        from app.services.settings_store import get_biz, sub_announce
        announce = sub_announce()[:1000]
        if "{name}" in announce:
            announce = announce.replace("{name}", disp_name or "")
        elif disp_name:
            announce = f"{announce}\n\nنام اشتراک شما: {disp_name}"
        if announce.strip():
            resp.headers["announce"] = (
                "base64:" + base64.b64encode(announce.encode()).decode())
        support = (get_biz("support_username") or "").strip().lstrip("@")
        if (support and support.lower() != "yoursupport"
                and re.fullmatch(r"[A-Za-z0-9_]{5,32}", support)):
            resp.headers["support-url"] = f"https://t.me/{support}"
    except Exception:
        log.warning("sub announce/support headers failed", exc_info=True)
    if settings.PUBLIC_BASE_URL and token:
        resp.headers["profile-web-page-url"] = (
            f"{settings.PUBLIC_BASE_URL}/sub/{token}")


def effective_service_status(status: str, expire_at, traffic: dict | None) -> str:
    """وضعیت واقعی سرویس: دیتابیس + تاریخ انقضا + وضعیت لحظه‌ای پنل
    (enable=False یا اتمام حجم). خروجی یکی از active/expired/disabled/
    quota/deleted/... است؛ هر چیزی غیر از active یعنی بدون کانفیگ."""
    st = (status or "").strip().lower() or "active"
    if st in _BLOCKED_STATUSES:
        return st
    if expire_at:
        exp_utc = expire_at if expire_at.tzinfo else expire_at.replace(tzinfo=dt.UTC)
        if exp_utc <= dt.datetime.now(dt.UTC):
            return "expired"
    if traffic:
        total = int(traffic.get("total") or 0)
        used = int(traffic.get("used") or
                   (int(traffic.get("up") or 0) + int(traffic.get("down") or 0)))
        if total > 0 and used >= total:
            return "quota"
        if traffic.get("enable") is False:
            return "disabled"
    return "active" if st == "active" else st


async def _get_traffic(service_id: int) -> dict | None:
    """ترافیک لحظه‌ای با کش ۶۰ ثانیه‌ای — refresh_traffic هر بار به پنل
    لاگین می‌کند و نباید به ازای هر درخواست ساب اجرا شود."""
    now = time.monotonic()
    cached = _traffic_cache.get(service_id)
    if cached and now - cached[0] < _CACHE_TTL:
        return cached[1]
    traffic = None
    try:
        from app.services.provisioning import refresh_traffic
        traffic = await refresh_traffic(service_id)
    except Exception:
        log.warning("refresh_traffic failed for service_id=%s", service_id, exc_info=True)
    _traffic_cache[service_id] = (now, traffic)
    return traffic


async def _get_configs(service_id: int, panel_obj, sub_link, disp_name: str,
                       client_uuid, client_email, backup_ids_csv: str) -> list[str]:
    """کانفیگ‌های پنل + بک‌آپ شخصی، با کش ۶۰ ثانیه‌ای. فقط برای سرویس
    فعال صدا زده می‌شود. هیچ نوشتنی در دیتابیس/پنل انجام نمی‌شود."""
    now = time.monotonic()
    cached = _config_cache.get(service_id)
    if cached and now - cached[0] < _CACHE_TTL:
        return list(cached[1])

    configs: list[str] = []
    try:
        configs = await build_client_configs(
            panel_obj, sub_link, display_name=disp_name) if (panel_obj and sub_link) else []
    except Exception:
        log.exception("build_client_configs failed for service_id=%s", service_id)
        configs = []

    if not configs and panel_obj and client_uuid and client_email:
        # لینک ساب ذخیره‌شده جواب نمی‌دهد. در GET فقط در حافظه از روی
        # پنل بازسازی می‌کنیم و سرو می‌کنیم؛ ذخیره در دیتابیس یا اصلاح
        # subId روی پنل (تغییر وضعیت) کارِ GET نیست و اینجا انجام نمی‌شود.
        try:
            xclient = make_client_from_panel(panel_obj)
            try:
                fresh_link = await xclient.build_sub_link(
                    panel_obj.inbound_id, client_uuid, client_email)
            finally:
                await xclient.close()
            if fresh_link and fresh_link != sub_link:
                fresh_configs = await build_client_configs(
                    panel_obj, fresh_link, display_name=disp_name)
                if fresh_configs:
                    configs = fresh_configs
                    log.info("sub_link stale for service_id=%s; served rebuilt "
                             "link in-memory (persisting is not a GET job)",
                             service_id)
        except Exception:
            log.exception("sub_link in-memory rebuild failed for service_id=%s",
                          service_id)

    if backup_ids_csv:
        try:
            from app.services.sub_backup import get_backup_configs_for_ids, parse_ids_csv
            backup_configs = await get_backup_configs_for_ids(parse_ids_csv(backup_ids_csv))
            configs = configs + backup_configs
        except Exception:
            log.exception("merging sub-backups failed for service_id=%s", service_id)

    # سقف اندازه/تعداد: پاسخ ساب نباید بی‌نهایت بزرگ شود
    configs = [c for c in configs if c and len(c) <= _MAX_CONFIG_LEN][:_MAX_CONFIGS]
    _config_cache[service_id] = (now, list(configs))
    return configs


def _cap_body(text: str) -> str:
    encoded = text.encode("utf-8", "ignore")
    if len(encoded) <= _MAX_BODY_BYTES:
        return text
    return encoded[:_MAX_BODY_BYTES].decode("utf-8", "ignore")


async def handle_sub(request: web.Request) -> web.Response:
    token = request.match_info.get("token", "")
    if not token or len(token) > _MAX_TOKEN_LEN:
        return _security_headers(web.Response(status=404, text="Not found"))

    ip = _client_ip(request)
    if not await _rate_limiter.allow(f"ip:{ip}", _RATE_PER_IP) or \
            not await _rate_limiter.allow(f"tok:{_token_key(token)}", _RATE_PER_TOKEN):
        resp = web.Response(status=429, text="Too many requests")
        resp.headers["Retry-After"] = "60"
        return _security_headers(resp)

    with get_session() as s:
        svc = s.query(Service).filter_by(sub_token=token).first()
        if not svc or svc.status == "deleted":
            return _security_headers(web.Response(status=404, text="Not found"))
        panel = s.query(Panel).filter_by(id=svc.panel_id).first() if svc.panel_id else None
        service_id = svc.id
        sub_link = svc.sub_link
        client_uuid = svc.client_uuid
        client_email = svc.client_email
        total_gb = svc.total_gb
        expire_at = svc.expire_at
        status = svc.status
        remark = svc.remark
        panel_obj = panel
        user_lang = svc.user.lang if svc.user else settings.DEFAULT_LANG
        backup_ids_csv = svc.backup_ids or ""
        s.expunge_all()

    from app.services.provisioning import display_name_for
    disp_name = display_name_for(remark, panel_obj.name if panel_obj else "")

    # اول وضعیت واقعی (شامل حجم/فعال‌بودن پنل)، بعد — فقط اگر فعال بود —
    # کانفیگ. سرویس منقضی/غیرفعال/حجم‌تمام‌شده نه کانفیگ پنل می‌گیرد نه
    # بک‌آپ شخصی، در هیچ فرمتی.
    traffic = await _get_traffic(service_id)
    effective_status = effective_service_status(status, expire_at, traffic)
    is_active = effective_status == "active"
    if not is_active:
        _config_cache.pop(service_id, None)
    configs = await _get_configs(
        service_id, panel_obj, sub_link, disp_name,
        client_uuid, client_email, backup_ids_csv) if is_active else []

    ua = request.headers.get("User-Agent", "")
    fmt = detect_client_format(ua)

    if fmt != "browser":
        if fmt == "clash":
            body_text = build_clash_yaml(configs, remark_prefix=disp_name)
            resp = web.Response(text=_cap_body(body_text), content_type="text/yaml")
        elif fmt == "singbox":
            body_text = build_singbox_json(configs, remark_prefix=disp_name)
            resp = web.Response(text=_cap_body(body_text),
                                content_type="application/json")
        else:
            lines = list(configs)
            if is_active and lines:
                info = build_info_config(
                    disp_name=disp_name, traffic=traffic,
                    total_gb=total_gb, expire_at=expire_at)
                if info:
                    lines.insert(0, info)
            body_text = "\n".join(lines)
            b64 = base64.b64encode(body_text.encode()).decode()
            resp = web.Response(text=_cap_body(b64), content_type="text/plain")
        _apply_sub_headers(resp, traffic=traffic, total_gb=total_gb,
                            expire_at=expire_at, disp_name=disp_name,
                            token=token)
        return _security_headers(resp)

    # مرورگر معمولی → صفحه‌ی HTML (برای سرویس غیرفعال: فقط اطلاعیه‌ی
    # وضعیت، بدون QR/Import/دانلود کانفیگ)
    if settings.PUBLIC_BASE_URL:
        sub_url = f"{settings.PUBLIC_BASE_URL}/sub/{token}"
    else:
        # request.url با هدر Host پورت‌دار در بعضی نسخه‌های aiohttp
        # خطا می‌دهد؛ دستی و با اعتبارسنجی هاست می‌سازیم.
        host = request.headers.get("Host", "")
        if not re.fullmatch(r"[A-Za-z0-9.\-\[\]:]+", host or ""):
            host = f"{settings.WEB_HOST}:{settings.WEB_PORT}"
        scheme = "https" if request.headers.get(
            "X-Forwarded-Proto", "").lower() == "https" else request.scheme
        sub_url = f"{scheme}://{host}/sub/{token}"

    history = []
    try:
        from app.services.provisioning import get_traffic_history
        history = get_traffic_history(service_id)
    except Exception:
        log.warning("get_traffic_history failed for service_id=%s", service_id, exc_info=True)

    brand_color = None
    try:
        from app.services.settings_store import brand_color_hex
        brand_color = brand_color_hex()
    except Exception:
        pass

    html = render_sub_page(
        brand=remark or settings.SUB_BRAND_NAME,
        sub_url=sub_url,
        status=effective_status,
        total_gb=total_gb,
        expire_at=expire_at,
        traffic=traffic,
        configs_count=len(configs),
        configs=configs if is_active else [],
        lang=(user_lang or settings.DEFAULT_LANG or "fa"),
        history=history,
        brand_color_hex=brand_color,
    )
    return _security_headers(
        web.Response(text=_cap_body(html), content_type="text/html"), html=True)


async def handle_health(request: web.Request) -> web.Response:
    return _security_headers(web.Response(text="ok"))


def build_app() -> web.Application:
    # client_max_size: بدنه‌ی درخواست ساب اصلاً لازم نیست؛ سقف کوچک
    app = web.Application(client_max_size=64 * 1024)
    app.router.add_get("/sub/{token}", handle_sub)
    app.router.add_get("/health", handle_health)
    return app


async def start_webserver() -> web.AppRunner:
    """وب‌سرور را روی WEB_HOST:WEB_PORT بالا می‌آورد و AppRunner را برمی‌گرداند
    (برای cleanup هنگام خاموش‌شدن ربات نگه دارید)."""
    app = build_app()
    runner = web.AppRunner(app, access_log_class=_RedactingAccessLogger)
    await runner.setup()
    site = web.TCPSite(runner, settings.WEB_HOST, settings.WEB_PORT)
    await site.start()
    log.info("Webserver listening on %s:%s", settings.WEB_HOST, settings.WEB_PORT)
    return runner
