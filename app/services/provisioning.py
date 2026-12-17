# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""ساخت، تمدید، ارتقاء سرویس + انتخاب هوشمند سرور + رفرش حجم"""
from __future__ import annotations

import asyncio
import datetime as dt
import re
import secrets
import time
from contextlib import asynccontextmanager

from app.config import settings
from app.database.db import get_session
from app.database.models import Panel, Plan, PlanPanel, Service, TrafficSnapshot, User
from app.panel.xui import XUIError, build_client_configs, make_client_from_panel

# مهلت بعد از انقضا/اتمام حجم: سرویس اول غیرفعال می‌شود و فقط بعد از این
# مدت از پنل حذف می‌شود تا کاربر فرصت تمدید داشته باشد (حذف فوری ممنوع).
GRACE_DAYS = 7
# پنجره‌ی ضد تمدید خودکار تکراری (ثانیه)
AUTO_RENEW_DEDUPE_SECONDS = 600

_service_locks: dict[int, asyncio.Lock] = {}
_last_auto_renew: dict[int, float] = {}


@asynccontextmanager
async def service_lock(service_id: int):
    """قفل per-service برای تمدید/ارتقاء: تمدید همزمان (دابل‌کلیک، خودکار+
    دستی) سریالی می‌شود و وسط کار پنل/DB قاطی نمی‌شود."""
    lock = _service_locks.setdefault(int(service_id), asyncio.Lock())
    async with lock:
        yield


def recently_auto_renewed(service_id: int) -> bool:
    ts = _last_auto_renew.get(int(service_id))
    return bool(ts and time.monotonic() - ts < AUTO_RENEW_DEDUPE_SECONDS)


def _aware(value: dt.datetime | None) -> dt.datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=dt.UTC)
    return value


def compute_renew_expiry(old_expire: dt.datetime | None, days: int,
                         now: dt.datetime | None = None) -> dt.datetime | None:
    """انقضای تمدید: max(now, انقضای قبلی) + days — روزهای باقی‌مانده‌ی
    پرداخت‌شده نمی‌سوزد (تمدید زودهنگام خودکار هم). days<=0 یعنی نامحدود."""
    if not days or days <= 0:
        return None
    now = now or dt.datetime.now(dt.UTC)
    base = max(now, _aware(old_expire) or now)
    return base + dt.timedelta(days=days)


def should_delete_expired(expire_at: dt.datetime | None,
                          now: dt.datetime | None = None,
                          grace_days: int = GRACE_DAYS,
                          expired_at: dt.datetime | None = None) -> bool:
    """حذف نهایی از پنل فقط وقتی مهلت GRACE_DAYS بعد از انقضا گذشته باشد.

    مبنا زودترِ expire_at و expired_at است: اتمام حجم با expire_at آینده
    هم ۷ روز بعد از لحظه‌ی اتمام (expired_at) حذف می‌شود؛ ردیف‌های قدیمی
    بدون expired_at با همان expire_at سنجیده می‌شوند."""
    now = now or dt.datetime.now(dt.UTC)
    cutoff = now - dt.timedelta(days=grace_days)
    for candidate in (expire_at, expired_at):
        exp = _aware(candidate)
        if exp is not None and exp <= cutoff:
            return True
    return False


def _recount_panel(s, panel_id: int) -> int:
    """شمارنده‌ی ظرفیت پنل را از روی DB بازشماری می‌کند (نه ++/-- کور که
    با هر خطای وسط کار drift می‌گرفت)."""
    count = (s.query(Service)
             .filter(Service.panel_id == panel_id, Service.status == "active")
             .count())
    panel = s.query(Panel).filter_by(id=panel_id).first()
    if panel is not None:
        panel.active_clients = count
    return count


def recount_all_panels() -> None:
    with get_session() as s:
        for (pid,) in s.query(Panel.id).all():
            _recount_panel(s, pid)


def _active_count(panel_id: int) -> int:
    with get_session() as s:
        return (s.query(Service)
                .filter(Service.panel_id == panel_id, Service.status == "active")
                .count())


def _ensure_capacity(panel: Panel) -> None:
    """اگر پنل پر است قبل از ساخت کلاینت روی پنل رد می‌کند. capacity<=0
    یعنی نامحدود (همان قرارداد هشدار ظرفیت در scheduler)."""
    capacity = int(getattr(panel, "capacity", 0) or 0)
    if capacity > 0 and _active_count(panel.id) >= capacity:
        raise RuntimeError("ظرفیت این سرور تکمیل است؛ لطفاً سرور دیگری انتخاب کنید یا بعداً تلاش کنید.")


def _panel_limit_ip(panel: Panel) -> int:
    return int(getattr(panel, "limit_ip", 0) or 0)


def _sub_id_from_link(sub_link: str) -> str | None:
    tail = (sub_link or "").rstrip("/").rsplit("/", 1)[-1].strip()
    return tail or None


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
            inbound_id, client_info["uuid"], client_info["email"],
            sub_id=client_info.get("subId") or None)
    finally:
        await xclient.close()

    expire_at = None
    if client_info.get("expiry_ms"):
        expire_at = dt.datetime.fromtimestamp(
            client_info["expiry_ms"] / 1000, tz=dt.UTC)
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
        s.flush()
        _recount_panel(s, panel_id)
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
    # پسوند ۱۶ کاراکتری با secrets (قبلاً ۴ کاراکتر random و قابل حدس بود)
    suffix = secrets.token_hex(8)
    return f"{base}-{suffix}"


def plan_display_name(gb: int, days: int) -> str:
    """اسم انگلیسی تمیز پلن برای کانفیگ، وقتی کاربر اسم دلخواه نزده است؛
    عنوان فارسی پلن (مثل «نامحدود سه‌ماهه») در برنامه‌ها بد دیده می‌شود."""
    base = "Unlimited" if not gb else f"{gb}GB"
    return f"{base}-{days}d" if days else base


def display_name_for(remark: str, panel_name: str = "") -> str:
    """بخش <name> اسم کانفیگ: فقط اسم دلخواه کاربر (یا fallback انگلیسی پلن)،
    بدون برند NightNote و اسم پنل — سبک نهایی Note01-<name> و
    Note02-CDN-<name> در apply_display_name ساخته می‌شود. فقط حروف انگلیسی/
    عدد/خط‌فاصله می‌ماند؛ remark فارسیِ سرویس‌های قدیمی خالی برمی‌گردد تا
    اسم کانفیگ در برنامه‌ها خراب دیده نشود. panel_name برای سازگاری
    فراخوانی‌های قبلی نگه داشته شده و استفاده نمی‌شود."""
    return re.sub(r"[^A-Za-z0-9_-]+", "-", (remark or "").strip()).strip("-")


async def _get_client_configs(panel: Panel, sub_link: str, display_name: str = "") -> tuple[list, str]:
    """کانفیگ خام کلاینت (vless/vmess/...) را best-effort از روی لینک ساب می‌سازد.

    اگر پنل پشت کلادفلر باشد (panel.is_cf) و آی‌پی تمیز ثبت شده باشد، آدرس با
    یکی از آی‌پی‌های تمیز جایگزین می‌شود. در صورت هر خطایی، لیست خالی برمی‌گردد
    و باقی فرآیند ساخت سرویس (که مهم‌تر است) مختل نمی‌شود.
    """
    try:
        # display_name خالی هم معتبر است (اسم Note01 بدون <name>)؛ فقط None یعنی دست نزن
        configs = await build_client_configs(panel, sub_link, display_name=display_name)
    except Exception:
        configs = []
    text = "\n\n".join(configs) if configs else ""
    return configs, text


def select_best_panel(plan_id: int) -> Panel | None:
    """انتخاب هوشمند سرور: کم‌بارترین پنل فعالِ متصل به پلن."""
    with get_session() as s:
        links = s.query(PlanPanel).filter_by(plan_id=plan_id).all()
        panel_ids = [ln.panel_id for ln in links]
        q = s.query(Panel).filter(Panel.is_active.is_(True))
        if panel_ids:
            q = q.filter(Panel.id.in_(panel_ids))
        panels = q.all()
        if not panels:
            return None
        # شمارش واقعی از DB (نه شمارنده‌ی driftگرفته) + حذف پنل‌های پر
        counts = {p.id: _recount_panel(s, p.id) for p in panels}
        panels = [p for p in panels
                  if not (p.capacity and p.capacity > 0
                          and counts[p.id] >= p.capacity)]
        if not panels:
            return None
        # کمترین نسبت پرشدگی
        panels.sort(key=lambda p: counts[p.id] / max(1, p.capacity or 1))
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
        post_text = plan.post_purchase_text

    panel = select_best_panel(plan_id)
    if not panel:
        raise RuntimeError("هیچ سرور فعالی برای این پلن موجود نیست")

    fallback = "unlimited" if not plan_gb else f"{plan_gb}gb"
    fallback += f"-{plan_days}d" if plan_days else ""
    _ensure_capacity(panel)
    email = _gen_email(tg_id, custom_name, fallback=fallback)
    client = make_client_from_panel(panel)
    try:
        res = await client.add_client(
            inbound_id=panel.inbound_id,
            email=email,
            total_gb=plan_gb,
            expire_days=plan_days,
            extra_inbound_ids=panel.active_inbound_ids,
            limit_ip=_panel_limit_ip(panel),
        )
        sub_link = await client.build_sub_link(panel.inbound_id, res["uuid"], email, sub_id=res.get("subId"))
    except Exception:
        await client.close()
        raise

    expire_at = None
    if plan_days > 0:
        expire_at = dt.datetime.now(dt.UTC) + dt.timedelta(days=plan_days)

    display_name = sanitize_custom_name(custom_name) or plan_display_name(plan_gb, plan_days)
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
            s.flush()
            _recount_panel(s, panel.id)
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


def _select_any_active_panel() -> Panel | None:
    """انتخاب کم‌بارترین پنل فعال (برای تست رایگان که به پلن خاصی وصل نیست)."""
    with get_session() as s:
        panels = s.query(Panel).filter(Panel.is_active.is_(True)).all()
        if not panels:
            return None
        counts = {p.id: _recount_panel(s, p.id) for p in panels}
        panels = [p for p in panels
                  if not (p.capacity and p.capacity > 0
                          and counts[p.id] >= p.capacity)]
        if not panels:
            return None
        panels.sort(key=lambda p: counts[p.id] / max(1, p.capacity or 1))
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

    _ensure_capacity(panel)
    email = _gen_email(tg_id, "trial")
    client = make_client_from_panel(panel)
    try:
        res = await client.add_client(
            inbound_id=panel.inbound_id,
            email=email,
            total_mb=ft_mb,
            expire_hours=ft_hours,
            extra_inbound_ids=panel.active_inbound_ids,
            limit_ip=_panel_limit_ip(panel),
        )
        sub_link = await client.build_sub_link(panel.inbound_id, res["uuid"], email, sub_id=res.get("subId"))
    except Exception:
        await client.close()
        raise

    expire_at = dt.datetime.now(dt.UTC) + dt.timedelta(hours=ft_hours)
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
            s.flush()
            _recount_panel(s, panel.id)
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
    # اسم کانفیگ تست هم انگلیسی تمیز؛ remark فارسی فقط برای نمایش در ربات است
    configs, configs_text = await _get_client_configs(panel, sub_link, display_name_for("FreeTrial", panel.name))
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

    _ensure_capacity(panel)
    email = _gen_email(tg_id, label)
    client = make_client_from_panel(panel)
    try:
        res = await client.add_client(
            inbound_id=panel.inbound_id,
            email=email,
            total_gb=gb,
            expire_days=days,
            extra_inbound_ids=panel.active_inbound_ids,
            limit_ip=_panel_limit_ip(panel),
        )
        sub_link = await client.build_sub_link(panel.inbound_id, res["uuid"], email, sub_id=res.get("subId"))
    except Exception:
        await client.close()
        raise

    expire_at = None
    if days > 0:
        expire_at = dt.datetime.now(dt.UTC) + dt.timedelta(days=days)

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
            s.flush()
            _recount_panel(s, panel.id)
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

    _ensure_capacity(panel_obj)
    email = _gen_email(tg_id, custom_name, fallback=f"vol{total_gb}gb")
    client = make_client_from_panel(panel_obj)
    try:
        res = await client.add_client(
            inbound_id=panel_obj.inbound_id,
            email=email,
            total_gb=total_gb,
            expire_days=expire_days,
            extra_inbound_ids=panel_obj.active_inbound_ids,
            limit_ip=_panel_limit_ip(panel_obj),
        )
        sub_link = await client.build_sub_link(panel_obj.inbound_id, res["uuid"], email, sub_id=res.get("subId"))
    except Exception:
        await client.close()
        raise

    expire_at = None
    if expire_days > 0:
        expire_at = dt.datetime.now(dt.UTC) + dt.timedelta(days=expire_days)

    display_name = sanitize_custom_name(custom_name) or plan_display_name(total_gb, expire_days)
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
            s.flush()
            _recount_panel(s, panel_id)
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


async def _panel_apply(client, panel_obj, uuid, email, total_gb,
                       expire_at, sub_link) -> bool:
    """تغییر حجم/انقضا/فعال‌سازی روی پنل؛ اگر کلاینت روی پنل نبود (حذف‌شده
    بعد از مهلت یا دستی) با همان email/uuid/subId دوباره ساخته می‌شود.
    خروجی: آیا بازسازی شد؟ خطای پنل raise می‌شود و DB دست نمی‌خورد."""
    expire_ms = int(expire_at.timestamp() * 1000) if expire_at else 0
    try:
        await client.update_client(
            panel_obj.inbound_id, uuid, email, total_gb=total_gb,
            expire_at_ms=expire_ms, enable=True,
            limit_ip=_panel_limit_ip(panel_obj))
        return False
    except XUIError as e:
        if not e.not_found:
            raise
    await client.add_client(
        inbound_id=panel_obj.inbound_id, email=email, total_gb=total_gb,
        expire_at_ms=expire_ms, limit_ip=_panel_limit_ip(panel_obj),
        extra_inbound_ids=panel_obj.active_inbound_ids,
        client_uuid=uuid or None, sub_id=_sub_id_from_link(sub_link))
    return True


async def renew_service(service_id: int, source: str = "manual",
                        _already_locked: bool = False) -> dict:
    """تمدید سرویس بر اساس پلن فعلی (ریست حجم + تمدید زمان).
    انقضای جدید = max(now, انقضای قبلی) + روزهای پلن؛ اول پنل تأیید
    می‌کند، بعد DB عوض می‌شود. source="auto" ضدتکرار دارد."""
    if _already_locked:
        return await _renew_service_locked(service_id, source)
    async with service_lock(service_id):
        return await _renew_service_locked(service_id, source)


async def _renew_service_locked(service_id: int, source: str) -> dict:
    if source == "auto" and recently_auto_renewed(service_id):
        with get_session() as s:
            svc = s.query(Service).filter_by(id=service_id).first()
            return {"service_id": service_id,
                    "expire_at": svc.expire_at if svc else None,
                    "deduplicated": True}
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
        gb, days = plan.gb, plan.days
        old_expire, sub_link = svc.expire_at, svc.sub_link
        panel_obj = panel
        s.expunge(panel_obj)

    new_expire = compute_renew_expiry(old_expire, days)
    client = make_client_from_panel(panel_obj)
    try:
        recreated = await _panel_apply(client, panel_obj, uuid, email, gb,
                                       new_expire, sub_link)
        if not recreated:
            # ریست حجم تمدید؛ اگر پنل رد کند خطا بالا می‌آید و DB عوض نمی‌شود
            await client.reset_client_traffic(panel_obj.inbound_id, email)
    finally:
        await client.close()

    with get_session() as s:
        svc = s.query(Service).filter_by(id=service_id).first()
        svc.expire_at = new_expire
        svc.status = "active"
        svc.expired_at = None
        svc.notified_traffic = False
        svc.notified_expiry = False
        s.flush()
        _recount_panel(s, svc.panel_id)
    if source == "auto":
        _last_auto_renew[int(service_id)] = time.monotonic()
    return {"service_id": service_id, "expire_at": new_expire}


async def upgrade_service(service_id: int, new_plan_id: int) -> dict:
    """ارتقاء سرویس به پلن جدید. قیمت ارتقاء فقط اختلاف دو پلن است، پس
    زمان باقی‌مانده حفظ می‌شود (ریست انقضا به now+روزها تمدید رایگان بود)؛
    سرویس منقضی‌شده با ارتقاء یک دوره‌ی کامل از الان می‌گیرد."""
    async with service_lock(service_id):
        with get_session() as s:
            svc = s.query(Service).filter_by(id=service_id).first()
            plan = s.query(Plan).filter_by(id=new_plan_id).first()
            panel = s.query(Panel).filter_by(id=svc.panel_id).first() if svc else None
            if not (svc and plan and panel):
                raise ValueError("اطلاعات نامعتبر")
            uuid, email = svc.client_uuid, svc.client_email
            gb, days = plan.gb, plan.days
            old_expire, sub_link = svc.expire_at, svc.sub_link
            panel_obj = panel
            s.expunge(panel_obj)

        now = dt.datetime.now(dt.UTC)
        old = _aware(old_expire)
        if not days or days <= 0:
            new_expire = None
        elif old and old > now:
            new_expire = old
        else:
            new_expire = now + dt.timedelta(days=days)

        client = make_client_from_panel(panel_obj)
        try:
            await _panel_apply(client, panel_obj, uuid, email, gb,
                               new_expire, sub_link)
        finally:
            await client.close()

        with get_session() as s:
            svc = s.query(Service).filter_by(id=service_id).first()
            svc.plan_id = new_plan_id
            svc.total_gb = gb
            svc.expire_at = new_expire
            svc.status = "active"
            svc.expired_at = None
            s.flush()
            _recount_panel(s, svc.panel_id)
        return {"service_id": service_id, "plan_id": new_plan_id}


async def sync_service_status(service_id: int) -> str:
    """وضعیت لحظه‌ای سرویس را از پنل می‌خواند و اگر زمانش گذشته یا حجمش
    تمام شده فوراً در دیتابیس status='expired' ثبت می‌کند (غیرفعال‌سازی
    دستی ادمین به‌تنهایی سرویس را منقضی نمی‌کند). حذف از پنل اینجا اتفاق
    نمی‌افتد؛ بعد از مهلت GRACE_DAYS با جاب حذف است."""
    with get_session() as s:
        svc = s.query(Service).filter_by(id=service_id).first()
        if not svc or svc.status != "active":
            return svc.status if svc else "unknown"
        panel = s.query(Panel).filter_by(id=svc.panel_id).first()
        email = svc.client_email
        expire_at = svc.expire_at
        if panel is not None:
            s.expunge(panel)

    now = dt.datetime.now(dt.UTC)
    exp = _aware(expire_at)
    expired_by_time = bool(exp and exp < now)

    quota_exhausted = False
    if panel is not None and not expired_by_time:
        client = make_client_from_panel(panel)
        try:
            obj = await client.get_client_traffic(email)
        except Exception:
            obj = None
        finally:
            await client.close()
        if obj and obj.get("total"):
            quota_exhausted = (obj.get("up", 0) + obj.get("down", 0)) >= obj["total"]

    if expired_by_time or quota_exhausted:
        with get_session() as s:
            svc = s.query(Service).filter_by(id=service_id).first()
            if svc and svc.status == "active":
                svc.status = "expired"
                if getattr(svc, "expired_at", None) is None:
                    svc.expired_at = now
                s.flush()
                _recount_panel(s, svc.panel_id)
        return "expired"
    return "active"


async def refresh_traffic(service_id: int) -> dict | None:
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

    cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(days=90)
    with get_session() as s:
        s.query(TrafficSnapshot).filter(TrafficSnapshot.taken_at < cutoff).delete()


def get_traffic_history(service_id: int, days: int = 14) -> list[dict]:
    """مصرف روزانه (نه تجمعی) یک سرویس در `days` روز اخیر را از روی
    TrafficSnapshotهای ذخیره‌شده محاسبه می‌کند: هر روز = تفاضل مصرف تجمعی
    آخرین snapshot آن روز نسبت به آخرین snapshot روز قبل. خروجی:
    [{"date": "1405-05-02", "gb": 1.3}, ...] مرتب‌شده از قدیم به جدید.
    اگر داده‌ی کافی نباشد (سرویس تازه ساخته‌شده)، لیست کوتاه‌تر/خالی
    برمی‌گردد — خطا نمی‌دهد."""
    cutoff = dt.datetime.now(dt.UTC) - dt.timedelta(days=days + 1)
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
    prev_val: int | None = None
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
    """حذف کامل یک سرویس توسط ادمین: اول حذف از پنل، فقط بعد از تأیید پنل
    علامت‌گذاری deleted در دیتابیس. خطای پنل raise می‌شود و رکورد می‌ماند
    (موفقیت الکی نداریم)."""
    with get_session() as s:
        svc = s.query(Service).filter_by(id=service_id).first()
        if not svc:
            raise ValueError("سرویس یافت نشد")
        panel = s.query(Panel).filter_by(id=svc.panel_id).first()
        email, inbound = svc.client_email, (panel.inbound_id if panel else 1)
        panel_obj = panel
        already_gone = svc.status == "deleted"
        if panel_obj is not None:
            s.expunge(panel_obj)

    if panel_obj and not already_gone:
        client = make_client_from_panel(panel_obj)
        try:
            await client.delete_client(inbound, email)
        finally:
            await client.close()

    with get_session() as s:
        svc = s.query(Service).filter_by(id=service_id).first()
        if svc and svc.status != "deleted":
            svc.status = "deleted"
            s.flush()
            _recount_panel(s, svc.panel_id)
    return {"service_id": service_id, "status": "deleted"}


async def disable_or_delete_expired(delete: bool = False, trial_only: bool = False) -> int:
    """قطع (یا حذف نهایی بعد از مهلت) خودکار سرویس‌های منقضی. خروجی: تعداد.

    - delete=False (هر چند دقیقه): سرویس `active`ی که زمانش گذشته یا حجمش
      تمام شده را روی پنل غیرفعال (فقط enable=False، بقیه‌ی فیلدها حفظ) و
      در DB `expired` می‌کند. حذف نمی‌کند.
    - delete=True: فقط سرویس `expired`ی که GRACE_DAYS از انقضایش گذشته را
      واقعاً از پنل حذف و `deleted` می‌کند؛ بقیه در مهلت می‌مانند تا تمدید
      ممکن باشد. اتمام حجم هم همین مسیر را می‌رود (حذف فوری ندارد).
    trial_only=True: فقط تست‌های رایگان (مهلت برای آن‌ها هم اعمال می‌شود)."""
    now = dt.datetime.now(dt.UTC)
    count = 0
    source_status = "expired" if delete else "active"
    with get_session() as s:
        q = s.query(Service).filter(Service.status == source_status)
        if trial_only:
            q = q.filter(Service.is_trial.is_(True))
        services = q.all()
        if delete:
            targets = [svc.id for svc in services
                       if should_delete_expired(svc.expire_at, now,
                                                expired_at=getattr(svc, 'expired_at', None))]
        else:
            targets = [svc.id for svc in services]  # زمان/حجم در حلقه چک می‌شود
    for sid in targets:
        try:
            with get_session() as s:
                svc = s.query(Service).filter_by(id=sid).first()
                if not svc or svc.status != source_status:
                    continue
                panel = s.query(Panel).filter_by(id=svc.panel_id).first()
                uuid, email = svc.client_uuid, svc.client_email
                expire_at, total_gb = svc.expire_at, svc.total_gb
                panel_obj = panel
                if panel_obj is not None:
                    s.expunge(panel_obj)
            if not delete:
                exp = _aware(expire_at)
                time_expired = bool(exp and exp < now)
                if not time_expired:
                    # اتمام حجم: فقط وقتی پنل مصرف >= سقف را تأیید کند
                    if not panel_obj or not total_gb:
                        continue
                    client = make_client_from_panel(panel_obj)
                    try:
                        obj = await client.get_client_traffic(email)
                    finally:
                        await client.close()
                    if not obj or not obj.get("total") or \
                            (obj.get("up", 0) + obj.get("down", 0)) < obj["total"]:
                        continue
            if panel_obj:
                client = make_client_from_panel(panel_obj)
                try:
                    if delete:
                        await client.delete_client(panel_obj.inbound_id, email)
                    else:
                        try:
                            await client.set_client_enable(
                                panel_obj.inbound_id, uuid, email, enable=False)
                        except XUIError as e:
                            if not e.not_found:
                                raise
                            # کلاینت روی پنل نیست؛ فقط وضعیت DB به‌روز می‌شود
                finally:
                    await client.close()
            with get_session() as s:
                svc = s.query(Service).filter_by(id=sid).first()
                if svc and svc.status == source_status:
                    svc.status = "deleted" if delete else "expired"
                    if not delete and getattr(svc, "expired_at", None) is None:
                        svc.expired_at = now
                    s.flush()
                    _recount_panel(s, svc.panel_id)
                    count += 1
        except Exception:
            continue
    return count
