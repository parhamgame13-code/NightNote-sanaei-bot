# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""وب‌سرور داخلی ربات برای ساب دائمی: /sub/{token}

بر اساس User-Agent تشخیص می‌دهد که درخواست از اپ VPN آمده (متن ساده‌ی
Base64 برمی‌گرداند) یا از مرورگر معمولی (صفحه‌ی HTML شیشه‌ای/دارک با QR
و آمار مصرف). کنار Polling ربات (در bot.py) بالا می‌آید و جلوی آن باید
Nginx با HTTPS پراکسی کند.
"""
from __future__ import annotations

import base64
import datetime as dt
import logging

from aiohttp import web

from app.config import settings
from app.database.db import get_session
from app.database.models import Panel, Service
from app.panel.xui import build_client_configs, make_client_from_panel
from app.panel.sub_formats import (
    build_clash_yaml, build_singbox_json, detect_client_format,
)
from app.webserver.template import render_sub_page

log = logging.getLogger("webserver")

# بخشی از User-Agent اپ‌های محبوب کلاینت VPN — برای تشخیص «متن خام» در برابر «صفحه‌ی مرورگر»
VPN_APP_MARKERS = (
    "v2ray", "v2rayng", "nekobox", "neko", "streisand", "shadowrocket",
    "hiddify", "clash", "sing-box", "singbox", "karing", "husi",
    "v2box", "loon", "quantumult", "surge", "furious", "nekoray", "matsuri",
    "happ", "flclash",
)


def _is_app_client(user_agent: str) -> bool:
    ua = (user_agent or "").lower()
    if not ua:
        return False
    return any(marker in ua for marker in VPN_APP_MARKERS)


def _apply_sub_headers(resp: web.Response, *, traffic: dict | None, total_gb: int,
                        expire_at, disp_name: str) -> None:
    """هدرهای استاندارد ساب (خوانده‌شده توسط اکثر اپ‌های v2ray/Clash/sing-box)
    را روی پاسخ ست می‌کند: Subscription-Userinfo (مصرف/باقیمانده/انقضا)،
    Profile-Update-Interval و Profile-Title. اگر traffic لحظه‌ای در دسترس
    نبود، Subscription-Userinfo کلاً اضافه نمی‌شود (بهتر از نمایش عدد غلط/صفر
    داخل اپ کاربر است)."""
    if traffic:
        up = int(traffic.get("up") or 0)
        down = int(traffic.get("down") or 0)
        total_from_panel = int(traffic.get("total") or 0)
        # اگر پنل مقدار total نداد (مثلاً کلاینت نامحدود)، از total_gb دیتابیس
        # استفاده می‌کنیم؛ اگر آن هم صفر بود (واقعاً نامحدود)، فیلد total را
        # صفر می‌گذاریم که طبق قرارداد رایج این هدر یعنی «نامحدود».
        total = total_from_panel or (int(total_gb) * 1024 ** 3 if total_gb else 0)
        parts = [f"upload={up}", f"download={down}", f"total={total}"]
        if expire_at:
            exp_utc = expire_at if expire_at.tzinfo else expire_at.replace(tzinfo=dt.timezone.utc)
            parts.append(f"expire={int(exp_utc.timestamp())}")
        resp.headers["Subscription-Userinfo"] = "; ".join(parts)
    resp.headers["Profile-Update-Interval"] = "12"
    if disp_name:
        title_b64 = base64.b64encode(disp_name.encode()).decode()
        resp.headers["Profile-Title"] = f"base64:{title_b64}"


async def handle_sub(request: web.Request) -> web.Response:
    token = request.match_info.get("token", "")

    with get_session() as s:
        svc = s.query(Service).filter_by(sub_token=token).first()
        if not svc or svc.status == "deleted":
            return web.Response(status=404, text="Not found")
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

    try:
        configs = await build_client_configs(panel_obj, sub_link, display_name=disp_name) if (panel_obj and sub_link) else []
    except Exception:
        log.exception("build_client_configs failed for token=%s", token)
        configs = []

    if not configs and panel_obj and client_uuid and client_email:
        # لینک ساب ذخیره‌شده دیگر جواب نمی‌دهد (مثلاً برای سرویس‌های قدیمی که
        # قبل از یک تغییر در پنل/دامنه ساخته شده‌اند). یک‌بار خودکار از روی
        # پنل بازسازی می‌کنیم؛ اگر جواب داد، در دیتابیس هم ذخیره می‌شود تا
        # دفعات بعد مستقیم کار کند و دیگر لازم به بازسازی نباشد.
        try:
            xclient = make_client_from_panel(panel_obj)
            try:
                fresh_link = await xclient.build_sub_link(
                    panel_obj.inbound_id, client_uuid, client_email)
            finally:
                await xclient.close()
            fresh_configs = await build_client_configs(panel_obj, fresh_link, display_name=disp_name) if fresh_link else []
            if not fresh_configs and fresh_link:
                # علت شایع برای کلاینت‌های قدیمی/دستی: subId واقعی روی پنل با
                # email یکی نیست. فقط همین فیلد را روی پنل اصلاح می‌کنیم
                # (بدون دست‌زدن به انقضا/حجم/فعال‌بودن) و دوباره امتحان می‌کنیم.
                try:
                    xclient2 = make_client_from_panel(panel_obj)
                    try:
                        patched = await xclient2.fix_client_sub_id(
                            panel_obj.inbound_id, client_email)
                    finally:
                        await xclient2.close()
                    if patched:
                        fresh_configs = await build_client_configs(panel_obj, fresh_link, display_name=disp_name)
                except Exception:
                    log.exception("fix_client_sub_id failed for service_id=%s", service_id)
            if fresh_configs:
                configs = fresh_configs
                sub_link = fresh_link
                with get_session() as s:
                    svc2 = s.query(Service).filter_by(id=service_id).first()
                    if svc2:
                        svc2.sub_link = fresh_link
        except Exception:
            log.exception("sub_link auto-heal failed for service_id=%s", service_id)

    if backup_ids_csv:
        try:
            from app.services.sub_backup import get_backup_configs_for_ids, parse_ids_csv
            backup_configs = await get_backup_configs_for_ids(parse_ids_csv(backup_ids_csv))
            configs = configs + backup_configs
        except Exception:
            log.exception("merging sub-backups failed for service_id=%s", service_id)

    ua = request.headers.get("User-Agent", "")

    # مصرف لحظه‌ای را همیشه می‌گیریم (هم برای هدر Subscription-Userinfo روی
    # پاسخ‌های اپ، هم برای صفحه‌ی HTML مرورگر) — اگر شکست خورد، None می‌ماند
    # و هیچ‌کدام از دو مصرف‌کننده مقدار غلط/صفر نشان نمی‌دهند.
    traffic = None
    try:
        from app.services.provisioning import refresh_traffic
        traffic = await refresh_traffic(service_id)
    except Exception:
        log.warning("refresh_traffic failed for service_id=%s", service_id, exc_info=True)

    if _is_app_client(ua):
        fmt = detect_client_format(ua)
        if fmt == "clash":
            body_text = build_clash_yaml(configs, remark_prefix=disp_name)
            resp = web.Response(text=body_text, content_type="text/yaml")
        elif fmt == "singbox":
            body_text = build_singbox_json(configs, remark_prefix=disp_name)
            resp = web.Response(text=body_text, content_type="application/json")
        else:
            body_text = "\n".join(configs)
            b64 = base64.b64encode(body_text.encode()).decode()
            resp = web.Response(text=b64, content_type="text/plain")
        _apply_sub_headers(resp, traffic=traffic, total_gb=total_gb,
                            expire_at=expire_at, disp_name=disp_name)
        return resp

    # مرورگر معمولی → صفحه‌ی HTML (traffic از بالا در دسترس است)

    # وضعیت نمایشی واقعی: فیلد status دیتابیس با تأخیر (تا اجرای بعدی
    # scheduler) آپدیت می‌شود، پس این‌جا با تاریخ انقضا و enable لحظه‌ای
    # خود پنل (که با اتمام حجم/تاریخ به‌صورت خودکار توسط xray غیرفعال
    # می‌شود) دوباره محاسبه می‌کنیم تا صفحه همیشه وضعیت واقعی را نشان دهد.
    effective_status = status
    if expire_at:
        exp_utc = expire_at if expire_at.tzinfo else expire_at.replace(tzinfo=dt.timezone.utc)
        if exp_utc <= dt.datetime.now(dt.timezone.utc):
            effective_status = "expired"
    if effective_status == "active" and traffic and traffic.get("enable") is False:
        effective_status = "disabled"

    if settings.PUBLIC_BASE_URL:
        sub_url = f"{settings.PUBLIC_BASE_URL}/sub/{token}"
    else:
        sub_url = str(request.url)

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
        lang=(user_lang or settings.DEFAULT_LANG or "fa"),
        history=history,
        brand_color_hex=brand_color,
    )
    return web.Response(text=html, content_type="text/html")


async def handle_health(request: web.Request) -> web.Response:
    return web.Response(text="ok")


def build_app() -> web.Application:
    app = web.Application()
    app.router.add_get("/sub/{token}", handle_sub)
    app.router.add_get("/health", handle_health)
    return app


async def start_webserver() -> web.AppRunner:
    """وب‌سرور را روی WEB_HOST:WEB_PORT بالا می‌آورد و AppRunner را برمی‌گرداند
    (برای cleanup هنگام خاموش‌شدن ربات نگه دارید)."""
    app = build_app()
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, settings.WEB_HOST, settings.WEB_PORT)
    await site.start()
    log.info("Webserver listening on %s:%s", settings.WEB_HOST, settings.WEB_PORT)
    return runner
