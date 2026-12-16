# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""ساخت، تمدید، ارتقاء سرویس + انتخاب هوشمند سرور + رفرش حجم"""
from __future__ import annotations

import datetime as dt
import random
import re
import secrets
import string
from typing import Optional

from app.config import settings
from app.database.db import get_session
from app.database.models import Panel, Plan, PlanPanel, Service, TrafficSnapshot, User
from app.panel.xui import make_client_from_panel, build_client_configs


def _new_sub_token() -> str:
    return secrets.token_urlsafe(16)


def pretty_sub_link(token: str) -> str:
    """لینک ساب زیبای وب‌سرور داخلی ربات (صفحه‌ی HTML + QR + متن Base64 برای اپ‌ها).
    اگر PUBLIC_BASE_URL در .env تنظیم نشده باشد، رشته‌ی خالی برمی‌گردد."""
    if not settings.PUBLIC_BASE_URL or not token:
        return ""
    return f"{settings.PUBLIC_BASE_URL}/sub/{token}"


async def fetch_orphan_clients(panel_id: int) -> list[dict]:
    """کلاینت‌های موجود روی پنل که در دیتابیس بات (جدول services) رکوردی ندارند
    (یعنی قبل از راه‌اندازی بات یا دستی توی پنل ساخته شده‌اند)."""
    with get_session() as s:
        panel = s.query(Panel).filter_by(id=panel_id).first()
        if not panel:
            return []
        known_uuids = {
            u for (u,) in s.query(Service.client_uuid).filter_by(panel_id=panel_id)
            if u
        }
        inbound_id = panel.inbound_id
        s.expunge(panel)

    client = make_client_from_panel(panel)
    try:
        all_clients = await client.get_all_clients(inbound_id)
    finally:
        await client.close()

    return [c for c in all_clients if c["uuid"] not in known_uuids]


async def import_orphan_client(panel_id: int, client_info: dict, tg_id: int) -> int:
    """یک کلاینت یتیمِ پنل را به کاربر تلگرامی مشخص‌شده متصل و در دیتابیس بات
    به‌عنوان Service ثبت می‌کند (بدون ساخت کلاینت جدید روی پنل — همان کلاینت
    موجود صرفاً به بات معرفی می‌شود)."""
    with get_session() as s:
        user = s.query(User).filter_by(tg_id=tg_id).first()
        panel = s.query(Panel).filter_by(id=panel_id).first()
        if not user:
            raise ValueError("کاربر یافت نشد")
        if not panel:
            raise ValueError("پنل یافت نشد")
        user_id, inbound_id = user.id, panel.inbound_id
        s.expunge(panel)

    xclient = make_client_from_panel(panel)
    try:
        sub_link = await xclient.build_sub_link(
            inbound_id, client_info["uuid"], client_info["email"])
    finally:
        await xclient.close()

    expire_at = None
    if client_info.get("expiry_ms"):
        expire_at = dt.datetime.fromtimestamp(
            client_info["expiry_ms"] / 1000, tz=dt.timezone.utc)
    total_gb = 0
    if client_info.get("total_gb_bytes"):
        total_gb = round(client_info["total_gb_bytes"] / (1024 ** 3))
    sub_token = _new_sub_token()

    with get_session() as s:
        svc = Service(
            user_id=user_id, panel_id=panel_id, plan_id=None,
            remark=client_info["email"], client_uuid=client_info["uuid"],
            client_email=client_info["email"], sub_link=sub_link, sub_token=sub_token,
            total_gb=total_gb, expire_at=expire_at, status="active",
        )
        s.add(svc)
        p = s.query(Panel).filter_by(id=panel_id).first()
        if p:
            p.active_clients = (p.active_clients or 0) + 1
        s.flush()
        svc_id = svc.id
    return svc_id


def sanitize_custom_name(raw: str) -> str:
    """فقط حروف انگلیسی، عدد، خط فاصله/زیرخط مجاز است (برای سازگاری با فیلد email/subId پنل)."""
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", (raw or "").strip())
    return cleaned[:24]


def _gen_email(tg_id: int, custom_name: str = "", fallback: str = "") -> str:
    """شناسه‌ی واقعی کلاینت روی پنل (email/subId) را می‌سازد — یکتا اما خوانا:
    اسم دلخواه (یا در نبودش fallback مثل عنوان پلن) + یک پسوند کوتاه رندوم
    برای یکتا ماندن. دیگر آیدی تلگرام یا فرم زشتِ u{id}_xxxx تولید نمی‌شود؛
    فقط اگر هیچ‌کدام (نه اسم دلخواه نه fallback) موجود نبود، به user{tg_id}
    برمی‌گردد."""
    custom_name = sanitize_custom_name(custom_name)
    base = custom_name or sanitize_custom_name(fallback) or f"user{tg_id}"
    suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=4))
    return f"{base}-{suffix}"


def display_name_for(remark: str, panel_name: str = "") -> str:
    """نام تمیزِ نهایی که در کانفیگ‌های تولیدی نمایش داده می‌شود:
    برند + اسم پنل (همونی که در مدیریت پنل‌ها ست شده) + اسم سرویس/کاربر —
    بدون آیدی تلگرام یا کد رندوم اضافه."""
    parts = [p.strip() for p in (settings.SUB_BRAND_NAME, panel_name, remark) if p and p.strip()]
    return "-".join(parts) if parts else "config"


async def _get_client_configs(panel: Panel, sub_link: str, display_name: str = "") -> tuple[list, str]:
    """کانفیگ خام کلاینت (vless/vmess/...) را best-effort از روی لینک ساب می‌سازد.

    اگر پنل پشت کلادفلر باشد (panel.is_cf) و آی‌پی تمیز ثبت شده باشد، آدرس با
    یکی از آی‌پی‌های تمیز جایگزین می‌شود. در صورت هر خطایی، لیست خالی برمی‌گردد
    و باقی فرآیند ساخت سرویس (که مهم‌تر است) مختل نمی‌شود.
    """
    try:
        configs = await build_client_configs(panel, sub_link, display_name=display_name or None)
    except Exception:
        configs = []
    text = "\n\n".join(configs) if configs else ""
    return configs, text


def select_best_panel(plan_id: int) -> Optional[Panel]:
    """انتخاب هوشمند سرور: کم‌بارترین پنل فعالِ متصل به پلن."""
    with get_session() as s:
        links = s.query(PlanPanel).filter_by(plan_id=plan_id).all()
        panel_ids = [l.panel_id for l in links]
        q = s.query(Panel).filter(Panel.is_active.is_(True))
        if panel_ids:
            q = q.filter(Panel.id.in_(panel_ids))
        panels = q.all()
        if not panels:
            return None
        # کمترین نسبت پرشدگی
        panels.sort(key=lambda p: (p.active_clients or 0) / max(1, p.capacity or 1))
        chosen = panels[0]
        # detach: مقادیر لازم را برگردان
        s.expunge(chosen)
        return chosen


async def create_service(tg_id: int, plan_id: int, custom_name: str = "") -> dict:
    """ساخت سرویس روی بهترین سرور و ثبت در دیتابیس"""
    with get_session() as s:
        user = s.query(User).filter_by(tg_id=tg_id).first()
        plan = s.query(Plan).filter_by(id=plan_id).first()
        if not user or not plan:
            raise ValueError("کاربر یا پلن نامعتبر است")
        user_id, plan_gb, plan_days = user.id, plan.gb, plan.days
        plan_title, post_text = plan.title, plan.post_purchase_text

    panel = select_best_panel(plan_id)
    if not panel:
        raise RuntimeError("هیچ سرور فعالی برای این پلن موجود نیست")

    fallback = "unlimited" if not plan_gb else f"{plan_gb}gb"
    fallback += f"-{plan_days}d" if plan_days else ""
    email = _gen_email(tg_id, custom_name, fallback=fallback)
    client = make_client_from_panel(panel)
    try:
        res = await client.add_client(
            inbound_id=panel.inbound_id,
            email=email,
            total_gb=plan_gb,
            expire_days=plan_days,
            extra_inbound_ids=panel.active_inbound_ids,
        )
        sub_link = await client.build_sub_link(panel.inbound_id, res["uuid"], email)
    except Exception:
        await client.close()
        raise

    expire_at = None
    if plan_days > 0:
        expire_at = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=plan_days)

    display_name = sanitize_custom_name(custom_name) or plan_title
    sub_token = _new_sub_token()
    try:
        with get_session() as s:
            svc = Service(
                user_id=user_id, panel_id=panel.id, plan_id=plan_id,
                remark=display_name, client_uuid=res["uuid"],
                client_email=email, sub_link=sub_link, sub_token=sub_token,
                total_gb=plan_gb, expire_at=expire_at, status="active",
            )
            s.add(svc)
            # افزایش شمارنده کاربران فعال پنل
            p = s.query(Panel).filter_by(id=panel.id).first()
            p.active_clients = (p.active_clients or 0) + 1
            s.flush()
            svc_id = svc.id
    except Exception:
        # ثبت در دیتابیس شکست خورد؛ کلاینتی که روی پنل ساخته شده را حذف کن تا
        # سرویس یتیم (بدون رکورد و بدون انقضای خودکار) روی پنل باقی نماند.
        try:
            await client.delete_client(panel.inbound_id, email)
        except Exception:
            pass
        await client.close()
        raise

    await client.close()
    configs, configs_text = await _get_client_configs(panel, sub_link, display_name_for(display_name, panel.name))
    return {
        "service_id": svc_id, "config": sub_link or "(لینک در پنل موجود است)",
        "pretty_sub_link": pretty_sub_link(sub_token),
        "email": email, "post_text": post_text,
        "client_configs": configs, "client_configs_text": configs_text,
    }


def _select_any_active_panel() -> Optional[Panel]:
    """انتخاب کم‌بارترین پنل فعال (برای تست رایگان که به پلن خاصی وصل نیست)."""
    with get_session() as s:
        panels = s.query(Panel).filter(Panel.is_active.is_(True)).all()
        if not panels:
            return None
        panels.sort(key=lambda p: (p.active_clients or 0) / max(1, p.capacity or 1))
        chosen = panels[0]
        s.expunge(chosen)
        return chosen


async def create_free_trial(tg_id: int) -> dict:
    """ساخت سرویس تست رایگان برای کاربر (حجم/زمان کوتاه از تنظیمات .env).

    محدودیت تعداد دفعات هر کاربر در همین‌جا بررسی و شمارنده افزایش می‌یابد.
    """
    from app.services import settings_store as _ss

    ft_max = _ss.free_trial_max()
    ft_mb = _ss.free_trial_mb()
    ft_hours = _ss.free_trial_hours()

    with get_session() as s:
        user = s.query(User).filter_by(tg_id=tg_id).first()
        if not user:
            raise ValueError("کاربر نامعتبر است")
        used = user.free_trials_used or 0
        if used >= ft_max:
            raise PermissionError("سقف استفاده از تست رایگان پر شده است")
        user_id = user.id
        user_lang = user.lang or "fa"

    # انتخاب پنل: یا پنل مشخص‌شده در .env یا کم‌بارترین پنل فعال
    from app.config import settings as _cfg
    panel = None
    if _cfg.FREE_TRIAL_PANEL_ID:
        with get_session() as s:
            p = s.query(Panel).filter_by(id=_cfg.FREE_TRIAL_PANEL_ID,
                                         is_active=True).first()
            if p:
                s.expunge(p)
                panel = p
    if not panel:
        panel = _select_any_active_panel()
    if not panel:
        raise RuntimeError("هیچ سرور فعالی برای تست رایگان موجود نیست")

    email = _gen_email(tg_id, "trial")
    client = make_client_from_panel(panel)
    try:
        res = await client.add_client(
            inbound_id=panel.inbound_id,
            email=email,
            total_mb=ft_mb,
            expire_hours=ft_hours,
            extra_inbound_ids=panel.active_inbound_ids,
        )
        sub_link = await client.build_sub_link(panel.inbound_id, res["uuid"], email)
    except Exception:
        await client.close()
        raise

    expire_at = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=ft_hours)
    sub_token = _new_sub_token()
    try:
        with get_session() as s:
            svc = Service(
                user_id=user_id, panel_id=panel.id, plan_id=None,
                remark=("تست رایگان" if user_lang != "en" else "Free Trial"),
                client_uuid=res["uuid"],
                client_email=email, sub_link=sub_link, sub_token=sub_token,
                total_gb=0, expire_at=expire_at, status="active", is_trial=True,
            )
            s.add(svc)
            p = s.query(Panel).filter_by(id=panel.id).first()
            p.active_clients = (p.active_clients or 0) + 1
            u = s.query(User).filter_by(id=user_id).first()
            u.free_trials_used = (u.free_trials_used or 0) + 1
            s.flush()
            svc_id = svc.id
            remaining = max(0, ft_max - (u.free_trials_used or 0))
    except Exception:
        # ثبت در دیتابیس شکست خورد؛ کلاینت ساخته‌شده روی پنل را حذف کن تا یتیم نماند.
        try:
            await client.delete_client(panel.inbound_id, email)
        except Exception:
            pass
        await client.close()
        raise

    await client.close()
    trial_remark = "تست رایگان" if user_lang != "en" else "Free Trial"
    configs, configs_text = await _get_client_configs(panel, sub_link, display_name_for(trial_remark, panel.name))
    return {
        "service_id": svc_id,
        "config": sub_link or "(لینک در پنل موجود است)",
        "pretty_sub_link": pretty_sub_link(sub_token),
        "email": email,
        "remaining": remaining,
        "client_configs": configs, "client_configs_text": configs_text,
    }


async def create_reward_service(tg_id: int, gb: int = 60, days: int = 30,
                                label: str = "gift") -> dict:
    """ساخت یک سرویس پاداش رایگان و مستقل روی پنل (مثلاً پاداش پلکانی ۶۰گیگ رفرال).

    این سرویس به‌صورت یک کلاینت مستقل ساخته می‌شود (نه افزایش حجم پلن فعلی کاربر) و
    به پلن خاصی وصل نیست (plan_id=None). در «سرویس‌های من» با دکمه‌ی دریافت کانفیگ نمایش
    داده می‌شود (بدون تمدید/ارتقا، چون پلن ندارد).
    """
    with get_session() as s:
        user = s.query(User).filter_by(tg_id=tg_id).first()
        if not user:
            raise ValueError("کاربر نامعتبر است")
        user_id = user.id

    panel = _select_any_active_panel()
    if not panel:
        raise RuntimeError("هیچ سرور فعالی برای ساخت سرویس پاداش موجود نیست")

    email = _gen_email(tg_id, label)
    client = make_client_from_panel(panel)
    try:
        res = await client.add_client(
            inbound_id=panel.inbound_id,
            email=email,
            total_gb=gb,
            expire_days=days,
            extra_inbound_ids=panel.active_inbound_ids,
        )
        sub_link = await client.build_sub_link(panel.inbound_id, res["uuid"], email)
    except Exception:
        await client.close()
        raise

    expire_at = None
    if days > 0:
        expire_at = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)

    sub_token = _new_sub_token()
    try:
        with get_session() as s:
            svc = Service(
                user_id=user_id, panel_id=panel.id, plan_id=None,
                remark=f"{label} {gb}GB", client_uuid=res["uuid"],
                client_email=email, sub_link=sub_link, sub_token=sub_token,
                total_gb=gb, expire_at=expire_at, status="active",
                is_trial=False,
            )
            s.add(svc)
            p = s.query(Panel).filter_by(id=panel.id).first()
            p.active_clients = (p.active_clients or 0) + 1
            s.flush()
            svc_id = svc.id
    except Exception:
        try:
            await client.delete_client(panel.inbound_id, email)
        except Exception:
            pass
        await client.close()
        raise

    await client.close()
    configs, configs_text = await _get_client_configs(panel, sub_link, display_name_for(f"{label} {gb}GB", panel.name))
    return {
        "service_id": svc_id, "config": sub_link or "(لینک در پنل موجود است)",
        "pretty_sub_link": pretty_sub_link(sub_token),
        "email": email, "gb": gb, "days": days,
        "client_configs": configs, "client_configs_text": configs_text,
    }


async def create_volume_service(tg_id: int, panel_id: int, total_gb: int,
                                custom_name: str = "", expire_days: int = 30) -> dict:
    """ساخت سرویس حجمی آزاد روی پنل مشخص‌شده (حالت volume sale mode)."""
    with get_session() as s:
        user = s.query(User).filter_by(tg_id=tg_id).first()
        panel = s.query(Panel).filter_by(id=panel_id, is_active=True).first()
        if not user or not panel:
            raise ValueError("کاربر یا پنل نامعتبر است")
        user_id = user.id
        panel_obj = panel
        s.expunge_all()

    email = _gen_email(tg_id, custom_name, fallback=f"vol{total_gb}gb")
    client = make_client_from_panel(panel_obj)
    try:
        res = await client.add_client(
            inbound_id=panel_obj.inbound_id,
            email=email,
            total_gb=total_gb,
            expire_days=expire_days,
            extra_inbound_ids=panel_obj.active_inbound_ids,
        )
        sub_link = await client.build_sub_link(panel_obj.inbound_id, res["uuid"], email)
    except Exception:
        await client.close()
        raise

    expire_at = None
    if expire_days > 0:
        expire_at = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=expire_days)

    display_name = sanitize_custom_name(custom_name) or f"vol{total_gb}gb"
    sub_token = _new_sub_token()
    try:
        with get_session() as s:
            svc = Service(
                user_id=user_id, panel_id=panel_id, plan_id=None,
                remark=display_name, client_uuid=res["uuid"],
                client_email=email, sub_link=sub_link, sub_token=sub_token,
                total_gb=total_gb, expire_at=expire_at, status="active",
            )
            s.add(svc)
            p = s.query(Panel).filter_by(id=panel_id).first()
            p.active_clients = (p.active_clients or 0) + 1
            s.flush()
            svc_id = svc.id
    except Exception:
        try:
            await client.delete_client(panel_obj.inbound_id, email)
        except Exception:
            pass
        await client.close()
        raise

    await client.close()
    configs, configs_text = await _get_client_configs(panel_obj, sub_link, display_name_for(display_name, panel_obj.name))
    return {
        "service_id": svc_id, "config": sub_link or "(لینک در پنل موجود است)",
        "pretty_sub_link": pretty_sub_link(sub_token),
        "email": email,
        "client_configs": configs, "client_configs_text": configs_text,
    }


async def renew_service(service_id: int) -> dict:
    """تمدید سرویس بر اساس پلن فعلی (ریست حجم + تمدید زمان)"""
    with get_session() as s:
        svc = s.query(Service).filter_by(id=service_id).first()
        if not svc:
            raise ValueError("سرویس یافت نشد")
        plan = s.query(Plan).filter_by(id=svc.plan_id).first() if svc.plan_id else None
        panel = s.query(Panel).filter_by(id=svc.panel_id).first()
        if not panel:
            raise ValueError("پنل متصل به این سرویس در دیتابیس یافت نشد")
        if not plan:
            raise ValueError("این سرویس پلن ندارد و قابل تمدید خودکار نیست (تست رایگان یا پاداش)")
        uuid, email = svc.client_uuid, svc.client_email
        gb, days, inbound = plan.gb, plan.days, panel.inbound_id
        panel_obj = panel

    client = make_client_from_panel(panel_obj)
    try:
        await client.update_client(inbound, uuid, email, gb, days, enable=True,
                                   extra_inbound_ids=panel_obj.active_inbound_ids)
        await client.reset_client_traffic(inbound, email)
    finally:
        await client.close()

    new_expire = None
    if days > 0:
        new_expire = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)
    with get_session() as s:
        svc = s.query(Service).filter_by(id=service_id).first()
        svc.expire_at = new_expire
        svc.status = "active"
        svc.notified_traffic = False
        svc.notified_expiry = False
    return {"service_id": service_id, "expire_at": new_expire}


async def upgrade_service(service_id: int, new_plan_id: int) -> dict:
    """ارتقاء سرویس به پلن جدید"""
    with get_session() as s:
        svc = s.query(Service).filter_by(id=service_id).first()
        plan = s.query(Plan).filter_by(id=new_plan_id).first()
        panel = s.query(Panel).filter_by(id=svc.panel_id).first()
        if not (svc and plan and panel):
            raise ValueError("اطلاعات نامعتبر")
        uuid, email = svc.client_uuid, svc.client_email
        gb, days, inbound = plan.gb, plan.days, panel.inbound_id
        panel_obj = panel

    client = make_client_from_panel(panel_obj)
    try:
        await client.update_client(inbound, uuid, email, gb, days, enable=True,
                                   extra_inbound_ids=panel_obj.active_inbound_ids)
    finally:
        await client.close()
    new_expire = None
    if days > 0:
        new_expire = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=days)
    with get_session() as s:
        svc = s.query(Service).filter_by(id=service_id).first()
        svc.plan_id = new_plan_id
        svc.total_gb = gb
        svc.expire_at = new_expire
        svc.status = "active"
    return {"service_id": service_id, "plan_id": new_plan_id}


async def sync_service_status(service_id: int) -> str:
    """وضعیت لحظه‌ای سرویس را از پنل می‌خواند و اگر منقضی/غیرفعال بود
    فوراً در دیتابیس status='expired' ثبت می‌کند؛ بدون انتظار برای جاب دوره‌ای."""
    with get_session() as s:
        svc = s.query(Service).filter_by(id=service_id).first()
        if not svc or svc.status != "active":
            return svc.status if svc else "unknown"
        panel = s.query(Panel).filter_by(id=svc.panel_id).first()
        email = svc.client_email
        expire_at = svc.expire_at

    now = dt.datetime.now(dt.timezone.utc)
    exp = expire_at
    if exp and exp.tzinfo is None:
        exp = exp.replace(tzinfo=dt.timezone.utc)
    expired_by_time = bool(exp and exp < now)

    disabled_on_panel = False
    if panel is not None:
        client = make_client_from_panel(panel)
        try:
            obj = await client.get_client_traffic(email)
        except Exception:
            obj = None
        finally:
            await client.close()
        disabled_on_panel = bool(obj and obj.get("enable") is False)

    if expired_by_time or disabled_on_panel:
        with get_session() as s:
            svc = s.query(Service).filter_by(id=service_id).first()
            if svc and svc.status == "active":
                svc.status = "expired"
        return "expired"
    return "active"


async def refresh_traffic(service_id: int) -> Optional[dict]:
    """دریافت مصرف لحظه‌ای از پنل"""
    with get_session() as s:
        svc = s.query(Service).filter_by(id=service_id).first()
        if not svc:
            return None
        panel = s.query(Panel).filter_by(id=svc.panel_id).first()
        if not panel:
            return None
        email = svc.client_email
        panel_obj = panel

    client = make_client_from_panel(panel_obj)
    try:
        obj = await client.get_client_traffic(email)
    finally:
        await client.close()
    if not obj:
        return None
    up = obj.get("up", 0)
    down = obj.get("down", 0)
    total = obj.get("total", 0)
    used = up + down
    remain = (total - used) if total else None
    return {"up": up, "down": down, "used": used, "total": total, "remain": remain,
            "enable": obj.get("enable")}


async def snapshot_traffic_all() -> None:
    """برای هر سرویس فعال، مصرف لحظه‌ای پنل را می‌گیرد و یک ردیف TrafficSnapshot
    ثبت می‌کند. با یک جاب زمان‌بندی‌شده (app/scheduler.py) صدا زده می‌شود.
    عمداً fail-soft است: خطا در یک سرویس باعث توقف بقیه نمی‌شود. همچنین
    snapshotهای قدیمی‌تر از ۹۰ روز پاک‌سازی می‌شوند تا جدول بی‌رویه رشد نکند."""
    with get_session() as s:
        service_ids = [
            sid for (sid,) in s.query(Service.id)
            .filter(Service.status == "active")
            .all()
        ]
    for sid in service_ids:
        try:
            traffic = await refresh_traffic(sid)
        except Exception:
            continue
        if not traffic:
            continue
        with get_session() as s:
            s.add(TrafficSnapshot(
                service_id=sid,
                up=int(traffic.get("up") or 0),
                down=int(traffic.get("down") or 0),
            ))

    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=90)
    with get_session() as s:
        s.query(TrafficSnapshot).filter(TrafficSnapshot.taken_at < cutoff).delete()


def get_traffic_history(service_id: int, days: int = 14) -> list[dict]:
    """مصرف روزانه (نه تجمعی) یک سرویس در `days` روز اخیر را از روی
    TrafficSnapshotهای ذخیره‌شده محاسبه می‌کند: هر روز = تفاضل مصرف تجمعی
    آخرین snapshot آن روز نسبت به آخرین snapshot روز قبل. خروجی:
    [{"date": "1405-05-02", "gb": 1.3}, ...] مرتب‌شده از قدیم به جدید.
    اگر داده‌ی کافی نباشد (سرویس تازه ساخته‌شده)، لیست کوتاه‌تر/خالی
    برمی‌گردد — خطا نمی‌دهد."""
    cutoff = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days + 1)
    with get_session() as s:
        rows = (
            s.query(TrafficSnapshot)
            .filter(TrafficSnapshot.service_id == service_id,
                    TrafficSnapshot.taken_at >= cutoff)
            .order_by(TrafficSnapshot.taken_at.asc())
            .all()
        )
        # آخرین snapshot هر روز (کلید: تاریخ شمسی/میلادی رشته‌ای ساده YYYY-MM-DD)
        last_of_day: dict[str, int] = {}
        order: list[str] = []
        for r in rows:
            key = r.taken_at.strftime("%Y-%m-%d")
            total_used = int(r.up or 0) + int(r.down or 0)
            if key not in last_of_day:
                order.append(key)
            last_of_day[key] = total_used  # آخرین مقدار همان روز باقی می‌ماند (rows مرتب صعودی است)

    history: list[dict] = []
    prev_val: Optional[int] = None
    for key in order:
        cur_val = last_of_day[key]
        if prev_val is None:
            gb = 0.0  # اولین روز، مبنای مقایسه نداریم
        else:
            diff = cur_val - prev_val
            gb = round(max(0, diff) / (1024 ** 3), 3)
        history.append({"date": key, "gb": gb})
        prev_val = cur_val
    return history[-days:]


async def delete_service(service_id: int) -> dict:
    """حذف کامل یک سرویس توسط ادمین: حذف کلاینت از پنل + علامت‌گذاری deleted در دیتابیس."""
    with get_session() as s:
        svc = s.query(Service).filter_by(id=service_id).first()
        if not svc:
            raise ValueError("سرویس یافت نشد")
        panel = s.query(Panel).filter_by(id=svc.panel_id).first()
        email, inbound = svc.client_email, (panel.inbound_id if panel else 1)
        panel_obj = panel
        already_gone = svc.status == "deleted"

    if panel_obj and not already_gone:
        try:
            client = make_client_from_panel(panel_obj)
            await client.delete_client(inbound, email)
        except Exception:
            # حتی اگر حذف از پنل خطا داد، رکورد دیتابیس را علامت‌گذاری می‌کنیم
            pass

    with get_session() as s:
        svc = s.query(Service).filter_by(id=service_id).first()
        if svc and svc.status != "deleted":
            svc.status = "deleted"
            p = s.query(Panel).filter_by(id=svc.panel_id).first()
            if p and (p.active_clients or 0) > 0:
                p.active_clients -= 1
    return {"service_id": service_id, "status": "deleted"}


async def disable_or_delete_expired(delete: bool = False, trial_only: bool = False) -> int:
    """قطع (یا حذف نهایی) خودکار سرویس‌های منقضی. خروجی: تعداد پردازش‌شده.

    دو مرحله‌ی جدا:
    - delete=False (هر چند دقیقه): سرویس‌های `active`ی که زمانشان گذشته را
      `expired` می‌کند و روی پنل غیرفعال (enable=False) می‌کند. شمارنده‌ی
      ظرفیت پنل همین‌جا یک‌بار کم می‌شود.
    - delete=True: سرویس‌هایی که از قبل `expired` شده‌اند را واقعاً از پنل
      حذف می‌کند و وضعیت را `deleted` می‌کند. شمارنده‌ی ظرفیت پنل قبلاً در
      مرحله‌ی expired کم شده، پس اینجا دوباره کم نمی‌شود.

    نکته‌ی مهم: مرحله‌ی حذف باید سراغ سرویس‌های `expired` برود، نه `active` —
    چون تا وقتی جاب چند‌دقیقه‌ای زودتر آن‌ها را expired کرده، دیگر با فیلتر
    `active` توسط جاب حذف پیدا نمی‌شدند و هیچ‌وقت واقعاً حذف نمی‌شدند.

    trial_only=True: فقط سرویس‌های تست رایگان را هدف می‌گیرد — برای اجرای
    یک جاب حذف سریع‌تر و جداگانه مخصوص تست‌ها (که دلیلی ندارد ۲۴ ساعت در
    آمار/لیست بمانند)، جدا از جاب روزانه‌ی همه‌ی سرویس‌های دیگر.
    """
    now = dt.datetime.now(dt.timezone.utc)
    count = 0
    source_status = "expired" if delete else "active"
    with get_session() as s:
        q = s.query(Service).filter(Service.status == source_status)
        if trial_only:
            q = q.filter(Service.is_trial.is_(True))
        services = q.all()
        if delete:
            # همه‌ی سرویس‌های expired باید حذف نهایی شوند (بدون شرط زمانی
            # دوباره، چون از قبل به‌عنوان منقضی علامت خورده‌اند)
            targets = [svc.id for svc in services]
        else:
            targets = []
            for svc in services:
                exp = svc.expire_at
                if exp and exp.tzinfo is None:
                    exp = exp.replace(tzinfo=dt.timezone.utc)
                if exp and exp < now:
                    targets.append(svc.id)
    for sid in targets:
        try:
            with get_session() as s:
                svc = s.query(Service).filter_by(id=sid).first()
                panel = s.query(Panel).filter_by(id=svc.panel_id).first()
                if not panel:
                    # پنل حذف شده — فقط وضعیت در دیتابیس به‌روز می‌شود
                    svc.status = "deleted" if delete else "expired"
                    count += 1
                    continue
                uuid, email, inbound = svc.client_uuid, svc.client_email, panel.inbound_id
                gb = svc.total_gb
                panel_obj = panel
            client = make_client_from_panel(panel_obj)
            try:
                if delete:
                    await client.delete_client(inbound, email)
                else:
                    await client.set_client_enable(inbound, uuid, email, gb, 0, enable=False)
            finally:
                await client.close()
            with get_session() as s:
                svc = s.query(Service).filter_by(id=sid).first()
                svc.status = "deleted" if delete else "expired"
                if not delete:
                    # ظرفیت پنل فقط یک‌بار، همین‌جا (هنگام expired شدن) کم می‌شود.
                    p = s.query(Panel).filter_by(id=svc.panel_id).first()
                    if p and (p.active_clients or 0) > 0:
                        p.active_clients -= 1
            count += 1
        except Exception:
            continue
    return count
