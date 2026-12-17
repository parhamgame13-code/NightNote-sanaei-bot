# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""پنل مدیریت حرفه‌ای"""
from __future__ import annotations

import asyncio
import datetime as dt
import functools
import json
import re

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramRetryAfter
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardMarkup, Message

from app.config import settings
from app.database.db import get_session, get_setting, set_setting
from app.database.models import (
    BotText,
    DiscountCode,
    Panel,
    Plan,
    PlanPanel,
    Service,
    SubBackup,
    Ticket,
    TicketMessage,
    Transaction,
    User,
)
from app.handlers.states import AdminStates
from app.keyboards.menus import admin_cancel_nav_kb, admin_menu_kb, admin_nav_kb
from app.keyboards.styled import DANGER, PRIMARY, SUCCESS, ikb
from app.panel.xui import XUIClient, build_client_configs, fetch_sub_raw_debug, make_client_from_panel
from app.services import provisioning, repo, wallet
from app.services.settings_store import (
    EDITABLE_KEYS,
    LABELS,
    SETTINGS_GROUPS,
    display_value,
    get_bot_active,
    set_biz,
    set_bot_active,
)
from app.utils.emoji_usage import build_usage_index
from app.utils.helpers import (
    code_html,
    esc,
    format_toman,
    human_bytes,
    is_finite_number,
    jalali_or_iso,
    log_action,
    parse_amount,
    parse_int_in_range,
)
from app.utils.i18n import key_label, list_keys, t
from app.utils.premium_emoji import (
    get_registered_emojis,
    is_premium_active,
    register_emoji,
    set_premium_active,
    unregister_emoji,
)

router = Router()


def _admin_only(func):
    """هر ادمین (owner / full / support) — فقط تیکت و مشاهده (view).
    هر عملیات حساس/مالی/تخریبی باید _manage_only یا _owner_only باشد."""
    @functools.wraps(func)
    async def wrapper(event, *a, **kw):
        if not getattr(event, "from_user", None):
            return
        uid = event.from_user.id
        if not repo.is_admin(uid):
            if isinstance(event, CallbackQuery):
                await event.answer("⛔️", show_alert=True)
            return
        return await func(event, *a, **kw)
    return wrapper


def _manage_only(func):
    """فقط owner یا full — برای عملیات حساس مدیریتی."""
    @functools.wraps(func)
    async def wrapper(event, *a, **kw):
        if not getattr(event, "from_user", None):
            return
        uid = event.from_user.id
        if not repo.can_manage(uid):
            if isinstance(event, CallbackQuery):
                await event.answer(t("adm_no_permission", "fa"), show_alert=True)
            else:
                await event.answer(t("adm_no_permission", "fa"))
            return
        return await func(event, *a, **kw)
    return wrapper


def _owner_only(func):
    """فقط owner — برای مدیریت ادمین‌های دیگر."""
    @functools.wraps(func)
    async def wrapper(event, *a, **kw):
        if not getattr(event, "from_user", None):
            return
        uid = event.from_user.id
        if not repo.is_owner(uid):
            if isinstance(event, CallbackQuery):
                await event.answer(t("adm_no_permission", "fa"), show_alert=True)
            else:
                await event.answer(t("adm_no_permission", "fa"))
            return
        return await func(event, *a, **kw)
    return wrapper


# ── سقف‌ها و اعتبارسنجی ورودی‌های مدیریتی ──
MAX_BALANCE_ADJUST = 100_000_000      # سقف تغییر دستی موجودی در هر عملیات (تومان)
MAX_PLAN_PRICE = 1_000_000_000_000    # سقف قیمت پلن (تومان)
MAX_PRICE_PER_GB = 1_000_000_000      # سقف قیمت هر گیگ (تومان)

# /setrate فقط همین کلیدهای نرخ را با بازه‌ی معقول قبول می‌کند؛ نوشتن هر
# کلید دلخواه در settings (مثل bot_active یا premium_emoji_map) ممنوع است.
RATE_KEYS: dict[str, tuple[float, float]] = {
    "usd_toman": (1_000, 10_000_000),     # نرخ دلار به تومان
    "star_usd": (0.0001, 1.0),            # قیمت هر استار به دلار
    "ton_usd_fallback": (0.01, 100_000),  # قیمت پشتیبان TON به دلار
}


def validate_rate_setting(key: str, raw_value: str) -> tuple[bool, str]:
    """اعتبارسنجی /setrate: کلید در allowlist و مقدار عدد متناهی داخل بازه.
    خروجی: (معتبر؟، مقدار نرمال‌شده یا پیام خطا)."""
    if key not in RATE_KEYS:
        allowed = "، ".join(sorted(RATE_KEYS))
        return False, f"کلید نامعتبر است. کلیدهای مجاز: {allowed}"
    lo, hi = RATE_KEYS[key]
    val = parse_amount(raw_value, min_value=lo, max_value=hi)
    if val is None:
        return False, (f"مقدار نامعتبر است؛ برای {key} عددی بین "
                       f"{lo:g} و {hi:g} بفرستید.")
    return True, f"{val:g}"


# جلوگیری از اجرای هم‌زمان یک عملیات تخریبی با دابل‌کلیک (تمدید/حذف سرویس).
_inflight: set[tuple[str, int]] = set()


def _claim_inflight(action: str, target_id: int) -> bool:
    key = (action, int(target_id))
    if key in _inflight:
        return False
    _inflight.add(key)
    return True


def _release_inflight(action: str, target_id: int) -> None:
    _inflight.discard((action, int(target_id)))


def _require_text(message: Message) -> bool:
    """True اگر پیام متن دارد. ورودی غیرمتنی (عکس/استیکر/...) در ویزاردها
    نباید مثل متن خالی تفسیر شود و داده‌ی قبلی را پاک کند."""
    return bool((message.text or "").strip())


async def _advance(message: Message, state: FSMContext, text: str,
                    *, delete_user_msg: bool = True, **kwargs) -> Message:
    """مرحله‌ی بعدیِ یک فلوی متنی (ویزارد ادمین) را نشان می‌دهد: پیامِ مرحله‌ی قبلی
    و پیامِ تایپ‌شده‌ی ادمین حذف می‌شوند تا همیشه فقط یک پیام «زنده» در چت بماند و
    مراحل ویزارد روی هم انباشته نشوند."""
    data = await state.get_data()
    old_id = data.get("ui_msg_id")
    if old_id:
        try:
            await message.bot.delete_message(message.chat.id, old_id)
        except Exception:
            pass
    if delete_user_msg:
        try:
            await message.delete()
        except Exception:
            pass
    if "reply_markup" not in kwargs and not text.lstrip().startswith("⏳"):
        # هیچ مرحله‌ای بن‌بست نیست: وسط ویزارد لغو+برگشت، پیام پایانی برگشت.
        kwargs["reply_markup"] = admin_cancel_nav_kb() \
            if await state.get_state() else admin_nav_kb()
    sent = await message.answer(text, **kwargs)
    await state.update_data(ui_msg_id=sent.message_id)
    return sent


@router.callback_query(F.data == "menu:admin")
@_admin_only
async def admin_entry_cb(call: CallbackQuery, state: FSMContext):
    await state.clear()
    role = repo.admin_role_for(call.from_user.id)
    try:
        await call.message.edit_text(t("admin_panel", "fa"),
                                     reply_markup=admin_menu_kb("fa", role=role))
    except Exception:
        await call.message.answer(t("admin_panel", "fa"),
                                  reply_markup=admin_menu_kb("fa", role=role))
    await call.answer()


@_admin_only
async def admin_entry(message: Message):
    role = repo.admin_role_for(message.from_user.id)
    await message.answer(t("admin_panel", "fa"), reply_markup=admin_menu_kb("fa", role=role))


# ============ آمار ============
@router.callback_query(F.data == "adm:stats")
@_admin_only
async def adm_stats(call: CallbackQuery, state: FSMContext):
    await state.clear()
    role = repo.admin_role_for(call.from_user.id)
    is_manager = role in ("owner", "full")
    now = dt.datetime.now(dt.UTC)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    week7_ahead = now + dt.timedelta(days=7)
    with get_session() as s:
        users = s.query(User).count()
        active_svc = s.query(Service).filter_by(status="active").count()
        expiring_7d = s.query(Service).filter(
            Service.status == "active",
            Service.expire_at.isnot(None),
            Service.expire_at <= week7_ahead,
        ).count()
        pending_payments = s.query(Transaction).filter_by(status="pending").count()

        # درآمد واقعی = فقط فروش (خرید/تمدید/ارتقا) منهای بازگشت وجه.
        # خریدها با kind="purchase" و مقدار منفی ثبت می‌شوند و refund مثبت است،
        # پس درآمد خالص = -(جمع مقادیر این دو نوع). شارژ کیف‌پول و کمیسیون رفرال
        # دیگر به‌اشتباه جزو «درآمد» حساب نمی‌شوند.
        # تراکنش‌های خودِ ادمین/مالک (برای تست) هرگز جزو گزارش مالی حساب نمی‌شوند
        admin_uids = s.query(User.id).filter(
            User.tg_id.in_(settings.ADMIN_IDS)
            | (User.is_admin.is_(True))
            | (User.admin_role.in_(["full", "support"]))
        )

        def income(since=None):
            q = s.query(Transaction).filter(
                Transaction.kind.in_(["purchase", "refund"]),
                Transaction.status == "approved",
                Transaction.user_id.notin_(admin_uids),
            )
            if since:
                q = q.filter(Transaction.created_at >= since)
            return sum(-(t_.amount or 0) for t_ in q.all())

        # جمع شارژ کیف‌پول تأییدشده (صرفاً اطلاع‌رسانی، نه درآمد فروش)
        def topups(since=None):
            q = s.query(Transaction).filter(
                Transaction.kind.in_(["wallet", "card", "ton", "crypto", "stars"]),
                Transaction.status == "approved",
                Transaction.amount > 0,
                Transaction.user_id.notin_(admin_uids),
            )
            if since:
                q = q.filter(Transaction.created_at >= since)
            return sum(t_.amount for t_ in q.all())

        sales_count = s.query(Transaction).filter(
            Transaction.kind == "purchase",
            Transaction.user_id.notin_(admin_uids),
        ).count()
        inc_today = income(today)
        inc_month = income(month)
        inc_total = income()
        topup_total = topups()
    text = (
        f"📊 <b>آمار کلی</b>\n\n"
        f"👥 کاربران: <b>{users}</b>\n"
        f"📦 سرویس‌های فعال: <b>{active_svc}</b>\n"
        f"⏰ منقضی‌شونده (۷ روز آینده): <b>{expiring_7d}</b>\n"
        f"⏳ پرداخت‌های در انتظار تأیید: <b>{pending_payments}</b>\n"
        f"🛒 تعداد فروش: <b>{sales_count}</b>"
    )
    if is_manager:
        # ارقام مالی فقط برای مدیر؛ پشتیبانی فقط شمارش‌ها را می‌بیند.
        text += (
            f"\n\n─────────────\n"
            f"💵 درآمد فروش امروز: <b>{format_toman(inc_today)} تومان</b>\n"
            f"📅 درآمد فروش این ماه: <b>{format_toman(inc_month)} تومان</b>\n"
            f"💰 درآمد فروش کل: <b>{format_toman(inc_total)} تومان</b>\n\n"
            f"🔋 مجموع شارژ کیف‌پول: <b>{format_toman(topup_total)} تومان</b>"
        )
        finance_kb = InlineKeyboardMarkup(inline_keyboard=[
            [ikb("📈 گزارش مالی تفصیلی", style=PRIMARY, callback_data="adm:finance")],
            [ikb("📊 آمار زنده پنل‌ها", style=PRIMARY, callback_data="adm:panel_stats")],
            [ikb("🖥 تست اتصال پنل‌ها", style=PRIMARY, callback_data="adm:panel_test")],
            [ikb("🔙 بازگشت به منو", style=PRIMARY, callback_data="adm:back")],
        ])
    else:
        finance_kb = InlineKeyboardMarkup(inline_keyboard=[
            [ikb("🔙 بازگشت به منو", style=PRIMARY, callback_data="adm:back")],
        ])
    await call.message.edit_text(text, reply_markup=finance_kb, parse_mode="HTML")
    await call.answer()


@router.message(Command("revenue"))
@_manage_only
async def cmd_revenue(message: Message):
    """میان‌بر سریع: /revenue همان گزارش مالی تفصیلی adm:finance را مستقیم می‌فرستد."""
    await _send_finance_report(message)


async def _send_finance_report(target) -> None:
    """هسته‌ی مشترک گزارش مالی — هم از callback (adm:finance) و هم از /revenue صدا زده می‌شود."""
    now = dt.datetime.now(dt.UTC)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - dt.timedelta(days=1)
    week = today - dt.timedelta(days=7)
    month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    with get_session() as s:
        # تراکنش‌های خودِ ادمین/مالک (برای تست) هرگز جزو گزارش مالی حساب نمی‌شوند
        admin_uids = s.query(User.id).filter(
            User.tg_id.in_(settings.ADMIN_IDS)
            | (User.is_admin.is_(True))
            | (User.admin_role.in_(["full", "support"]))
        )

        def _income(since=None, until=None):
            q = s.query(Transaction).filter(
                Transaction.kind.in_(["purchase", "refund"]),
                Transaction.status == "approved",
                Transaction.user_id.notin_(admin_uids),
            )
            if since:
                q = q.filter(Transaction.created_at >= since)
            if until:
                q = q.filter(Transaction.created_at < until)
            return sum(-(t_.amount or 0) for t_ in q.all())

        inc_today = _income(since=today)
        inc_yesterday = _income(since=yesterday, until=today)
        inc_week = _income(since=week)
        inc_month = _income(since=month)

        def _count(since=None):
            q = s.query(Transaction).filter(
                Transaction.kind == "purchase",
                Transaction.user_id.notin_(admin_uids),
            )
            if since:
                q = q.filter(Transaction.created_at >= since)
            return q.count()

        cnt_today = _count(today)
        cnt_week = _count(week)
        cnt_month = _count(month)

        from sqlalchemy import func as sqlfunc
        plan_counts = (
            s.query(Plan.title, sqlfunc.count(Service.id).label("cnt"))
            .join(Service, Service.plan_id == Plan.id, isouter=True)
            .group_by(Plan.title)
            .order_by(sqlfunc.count(Service.id).desc())
            .limit(8).all()
        )
        new_users_week = s.query(User).filter(User.created_at >= week).count()
        active_svc = s.query(Service).filter_by(status="active").count()

    delta = inc_today - inc_yesterday
    delta_icon = "📈" if delta >= 0 else "📉"
    delta_str = f"{delta_icon} {format_toman(abs(delta))} نسبت به دیروز"

    lines = [
        "📈 <b>گزارش مالی تفصیلی</b>\n",
        f"📅 <b>امروز:</b> {format_toman(inc_today)} ت ({cnt_today} خرید) — {delta_str}",
        f"📆 <b>دیروز:</b> {format_toman(inc_yesterday)} ت",
        f"🗓 <b>۷ روز اخیر:</b> {format_toman(inc_week)} ت ({cnt_week} خرید)",
        f"📊 <b>این ماه:</b> {format_toman(inc_month)} ت ({cnt_month} خرید)",
        f"📦 <b>سرویس‌های فعال هم‌اکنون:</b> {active_svc}",
        "",
        "📦 <b>تعداد سرویس فروخته‌شده به تفکیک پلن:</b>",
    ]
    for title, cnt in plan_counts:
        lines.append(f"  • {title}: {cnt} سرویس")
    lines.append(f"\n👥 کاربران جدید (۷ روز): {new_users_week}")

    back_kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("🗑 ریست آمار مالی", style=DANGER, callback_data="adm:finance_reset_confirm")],
        [ikb("🔙 بازگشت به آمار", style=PRIMARY, callback_data="adm:stats")],
    ])
    if isinstance(target, Message):
        await target.answer("\n".join(lines), reply_markup=back_kb, parse_mode="HTML")
    else:
        await target.message.edit_text("\n".join(lines), reply_markup=back_kb, parse_mode="HTML")


@router.message(Command("health"))
@_manage_only
async def cmd_health(message: Message):
    """وضعیت لحظه‌ای همه‌ی پنل‌ها + آخرین بکاپ + صف پرداخت‌های TON/کارت در انتظار."""
    status_msg = await message.answer("⏳ در حال بررسی وضعیت سیستم...")

    with get_session() as s:
        panels = s.query(Panel).filter_by(is_active=True).all()
        panel_data = [(p.id, p.name, p.active_clients or 0, p.capacity or 0, p) for p in panels]
        pending_ton = s.query(Transaction).filter_by(status="pending", kind="ton").count()
        pending_card = s.query(Transaction).filter(
            Transaction.status == "pending", Transaction.kind.in_(["card", "wallet"])
        ).count()

    import asyncio as _asyncio

    from app.panel.xui import make_client_from_panel

    async def _ping(panel_obj):
        try:
            client = make_client_from_panel(panel_obj)
            await client.list_inbounds()
            await client.close()
            return True
        except Exception:
            return False

    pings = await _asyncio.gather(*[_ping(p) for *_, p in panel_data], return_exceptions=True)

    lines = ["🩺 <b>وضعیت سیستم</b>\n", "🖥 <b>پنل‌ها:</b>"]
    for (_pid, name, active, capacity, _), ok in zip(panel_data, pings, strict=False):
        online = "🟢" if ok is True else "🔴"
        if capacity > 0:
            pct = round(active / capacity * 100)
            warn = " ⚠️" if pct >= 90 else ""
            lines.append(f"  {online} <b>{name}</b> — {active}/{capacity} ({pct}%){warn}")
        else:
            lines.append(f"  {online} <b>{name}</b> — {active} کلاینت (ظرفیت تعریف نشده)")
    if not panel_data:
        lines.append("  هیچ پنل فعالی وجود ندارد.")

    last_backup = get_setting("last_backup_at", "")
    if last_backup:
        try:
            last_dt = dt.datetime.fromisoformat(last_backup)
            hours_ago = round((dt.datetime.now(dt.UTC) - last_dt).total_seconds() / 3600, 1)
            backup_line = f"💾 آخرین بکاپ: {hours_ago} ساعت پیش"
        except Exception:
            backup_line = f"💾 آخرین بکاپ: {last_backup}"
    else:
        backup_line = "💾 آخرین بکاپ: هنوز انجام نشده"

    lines += [
        "",
        backup_line,
        f"⏳ پرداخت‌های Gram در انتظار: <b>{pending_ton}</b>",
        f"⏳ پرداخت‌های کارت/کیف‌پول در انتظار: <b>{pending_card}</b>",
    ]

    await status_msg.edit_text("\n".join(lines), parse_mode="HTML")


def _guess_fixed_remark(remark: str, is_trial: bool, user_lang: str) -> str | None:
    """اسم تمیزشده‌ی یک remark خراب (ساخته‌شده با باگ قدیمی) را حدس می‌زند.
    اگر remark از قبل درست/ناشناخته بود، None برمی‌گرداند (دست‌نخورده می‌ماند)."""
    remark = remark or ""

    # کلاینت‌های import/sync‌شده: پیشوند «imported-» اضافی بود
    if remark.startswith("imported-"):
        cleaned = remark[len("imported-"):]
        return cleaned or None

    # تست‌های رایگان واقعی: همیشه باید برچسب یکسان و تمیز داشته باشند
    if is_trial:
        wanted = "تست رایگان" if user_lang != "en" else "Free Trial"
        return wanted if remark != wanted else None

    # بقیه (خرید پلن / حجمی / پاداش): پسوند فنی ایمیل تصادفی به آخرشان چسبیده بود
    m = re.match(r"^(.*)-u\d+_[a-z0-9]{4}$", remark)
    if not m:
        m = re.match(r"^(.*)-\d+-[a-z0-9]{4}$", remark)
    if not m:
        return None
    candidate = m.group(1)
    if not candidate:
        return None
    # حالت تکراری مثل «foo-foo» (وقتی اسم دلخواه هم در بخش نمایشی و هم در
    # ایمیل فنی تکرار شده بود)
    parts = candidate.split("-", 1)
    if len(parts) == 2 and parts[0] == parts[1] and parts[0]:
        candidate = parts[0]
    return candidate


@router.message(Command("fixremarks"))
@_owner_only
async def cmd_fix_remarks(message: Message):
    """پاکسازی remark سرویس‌های قدیمی که با باگ اسم‌سازی قبلی ساخته شده‌اند
    (فقط ستون remark در دیتابیس تغییر می‌کند؛ به پنل یا هیچ چیز دیگری دست
    نمی‌زند). می‌شود چند بار امن اجرا کرد — سرویس‌های از قبل درست، دست‌نخورده
    می‌مانند."""
    with get_session() as s:
        services = s.query(Service).all()
        lang_by_user = {u.id: (u.lang or "fa") for u in s.query(User).all()}
        changes = []
        for svc in services:
            user_lang = lang_by_user.get(svc.user_id, "fa")
            fixed = _guess_fixed_remark(svc.remark, bool(svc.is_trial), user_lang)
            if fixed and fixed != svc.remark:
                changes.append((svc.id, svc.remark, fixed))
                svc.remark = fixed

    if not changes:
        await message.answer("✅ چیزی برای اصلاح پیدا نشد؛ همه‌ی نام‌ها از قبل تمیز بودند.")
        return

    lines = [f"✅ <b>{len(changes)} سرویس اصلاح شد:</b>\n"]
    for sid, old, new in changes[:30]:
        lines.append(f"#{sid}: {esc(old)} → {esc(new)}")
    if len(changes) > 30:
        lines.append(f"… و {len(changes) - 30} مورد دیگر")
    await message.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("cleanexpired"))
@_owner_only
async def cmd_clean_expired(message: Message):
    """اجرای فوری و دستیِ پاک‌سازی سرویس‌های منقضی (بدون نیاز به منتظرماندن
    برای زمان‌بند). هم مرحله‌ی expired-کردن سرویس‌های active گذشته را اجرا
    می‌کند، هم مرحله‌ی حذف نهاییِ سرویس‌های از قبل expired را."""
    from app.services import provisioning
    wait = await message.answer("⏳ در حال پاک‌سازی...")
    disabled = await provisioning.disable_or_delete_expired(delete=False)
    deleted = await provisioning.disable_or_delete_expired(delete=True)
    await wait.edit_text(
        f"✅ انجام شد.\n"
        f"🔸 {disabled} سرویس منقضی‌شده به expired تغییر وضعیت داد.\n"
        f"🔸 {deleted} سرویس expired به‌صورت نهایی حذف شد (از پنل و دیتابیس).")


@router.message(Command("fixsublinks"))
@_owner_only
async def cmd_fix_sublinks(message: Message):
    """برای سرویس‌های قدیمی که لینک ساب ذخیره‌شده‌شان دیگر کانفیگی برنمی‌گرداند
    (مثلاً بعد از تغییر دامنه/پنل) — از روی uuid/email هر کلاینت، لینک ساب را
    از پنل دوباره می‌سازد، تست می‌کند و در صورت موفقیت در دیتابیس ذخیره می‌کند.
    فقط sub_link را تغییر می‌دهد؛ به هیچ چیز دیگری دست نمی‌زند."""
    with get_session() as s:
        rows = [
            (svc.id, svc.remark, svc.panel_id, svc.client_uuid, svc.client_email)
            for svc in s.query(Service)
            .filter(Service.status.in_(["active", "expired", "disabled"]))
            .filter(Service.client_uuid.isnot(None), Service.client_uuid != "")
            .all()
        ]
    if not rows:
        await message.answer("چیزی برای بررسی پیدا نشد.")
        return

    wait = await message.answer(f"⏳ در حال بررسی {len(rows)} سرویس...")
    fixed, already_ok = 0, 0
    # هر مورد ناموفق را با دلیل مشخصش نگه می‌داریم تا قابل‌بررسی باشد، نه
    # فقط یه عدد خام که معلوم نیست دقیقاً کدوم سرویسه و چرا.
    failed_login: list[str] = []      # ورود به پنل ناموفق بود (پنل در دسترس نیست / یوزر-پس اشتباه)
    failed_missing: list[str] = []    # پنل جواب داد ولی این کلاینت خاص دیگه چیزی برنگردوند
    panels_cache: dict[int, Panel] = {}

    for sid, remark, panel_id, uuid, email in rows:
        label = remark or f"#{sid}"
        if not panel_id or not uuid or not email:
            failed_missing.append(label)
            continue
        panel = panels_cache.get(panel_id)
        if panel is None:
            with get_session() as s:
                p = s.query(Panel).filter_by(id=panel_id).first()
                if p:
                    s.expunge(p)
                    panels_cache[panel_id] = p
                    panel = p
        if panel is None:
            failed_missing.append(label)
            continue
        try:
            with get_session() as s:
                cur_link = s.query(Service.sub_link).filter_by(id=sid).scalar()
            configs = await build_client_configs(panel, cur_link) if cur_link else []
            if configs:
                already_ok += 1
                continue
            xclient = make_client_from_panel(panel)
            try:
                fresh_link = await xclient.build_sub_link(panel.inbound_id, uuid, email)
            finally:
                await xclient.close()
            if not fresh_link:
                # لینک پایه‌ی ساب اصلاً ساخته نشد → یعنی لاگین/دسترسی به پنل
                # ناموفق بوده (نه اینکه این کلاینت خاص گم شده باشد)
                failed_login.append(label)
                continue
            fresh_configs = await build_client_configs(panel, fresh_link)
            if not fresh_configs:
                # علت شایع: کلاینت روی پنل با subId متفاوت از email ساخته
                # شده (مثلاً دستی یا با ابزار دیگری، نه از طریق این بات) —
                # بات همیشه لینک ساب را با فرض subId=email می‌سازد. اینجا
                # فقط همین یک فیلد را روی پنل اصلاح می‌کنیم (بدون دست‌زدن
                # به انقضا/حجم/فعال‌بودن/flow) و یک‌بار دیگر امتحان می‌کنیم.
                try:
                    xclient = make_client_from_panel(panel)
                    try:
                        patched = await xclient.fix_client_sub_id(panel.inbound_id, email)
                    finally:
                        await xclient.close()
                    if patched:
                        fresh_configs = await build_client_configs(panel, fresh_link)
                except Exception:
                    pass
            if fresh_configs:
                with get_session() as s:
                    svc = s.query(Service).filter_by(id=sid).first()
                    if svc:
                        svc.sub_link = fresh_link
                fixed += 1
            else:
                # هنوز چیزی برنگشت — به‌جای حدس زدن، وضعیت واقعیِ کلاینت را
                # مستقیم از پنل می‌خوانیم تا دلیل دقیق مشخص شود.
                diag = ""
                try:
                    xclient = make_client_from_panel(panel)
                    try:
                        info = await xclient.find_client_anywhere(email)
                    finally:
                        await xclient.close()
                    if info is None:
                        diag = " → روی هیچ inbound این پنل پیدا نشد (احتمالاً از پنل حذف شده)"
                    elif not info["enable"]:
                        diag = " → روی پنل غیرفعال (enable=false) است، برای همین ساب چیزی نمی‌دهد"
                    elif info["expiryTime"] and info["expiryTime"] < int(dt.datetime.now(dt.UTC).timestamp() * 1000):
                        diag = " → تاریخ انقضایش روی خودِ پنل گذشته"
                    else:
                        diag = (f" → روی پنل فعال و سالم به‌نظر می‌رسد (inbound #{info['inbound_id']}) "
                                f"ولی سرور ساب چیزی برنمی‌گرداند؛ ممکنه مشکل از سمت تنظیمات ساب/کلادفلر پنل باشه")
                except Exception:
                    diag = " → خواندن وضعیت زنده از پنل هم ناموفق بود"
                failed_missing.append(label + diag)
        except Exception:
            failed_login.append(label)

    lines = [
        "✅ بررسی تمام شد.",
        f"🔸 {already_ok} سرویس از قبل سالم بود.",
        f"🔸 {fixed} سرویس اصلاح شد.",
    ]
    if failed_login:
        lines.append(
            f"🔴 {len(failed_login)} سرویس به‌خاطر مشکل اتصال/لاگین پنل بررسی نشد "
            f"(یوزرپس پنل یا در دسترس‌بودنش رو چک کن):")
        lines.append("، ".join(esc(x) for x in failed_login[:15]))
        if len(failed_login) > 15:
            lines.append(f"… و {len(failed_login) - 15} مورد دیگر")
    if failed_missing:
        lines.append(
            f"🟠 {len(failed_missing)} سرویس حتی بعد از اصلاح خودکار subId هم "
            f"چیزی برنگرداند — دلیل دقیق هرکدوم:")
        for x in failed_missing[:15]:
            lines.append("• " + esc(x))
        if len(failed_missing) > 15:
            lines.append(f"… و {len(failed_missing) - 15} مورد دیگر")

    await wait.edit_text("\n".join(lines))


@router.message(Command("subdebug"))
@_owner_only
async def cmd_sub_debug(message: Message):
    """/subdebug <شماره‌ی سرویس یا بخشی از اسم> — به‌جای حدس زدن، پاسخ خامِ HTTP
    سرور ساب پنل رو برای اون سرویس نشون می‌ده (کد وضعیت + چند خط اول بدنه‌ی
    پاسخ)، تا مشخص بشه دقیقاً چی برمی‌گرده (۴۰۴؟ صفحه‌ی خطا؟ خالی؟ اتصال رد
    شد؟) — به‌جای اینکه فقط بدونیم «خالیه».

    ورودی می‌تونه شماره‌ی سرویس باشه (مثلاً `26` یا `#26`) یا بخشی از اسم
    سرویس (remark) — هرکدوم که باشه تشخیص داده می‌شه."""
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer(
            "فرمت: /subdebug «شماره‌ی سرویس یا بخشی از اسم»\n"
            "مثال: /subdebug 26\nمثال: /subdebug Brah35"
        )
        return
    query = parts[1].strip()
    query_id = query.lstrip("#").strip()

    with get_session() as s:
        svc = None
        if query_id.isdigit():
            svc = s.query(Service).filter_by(id=int(query_id)).first()
        if not svc:
            svc = (s.query(Service)
                   .filter(Service.remark.ilike(f"%{query}%"))
                   .order_by(Service.id.desc())
                   .first())
        if not svc:
            await message.answer("سرویسی با این شماره/اسم پیدا نشد.")
            return
        sid, remark = svc.id, svc.remark
        sub_link = svc.sub_link
        client_email = svc.client_email
        panel_id = svc.panel_id
        panel = s.query(Panel).filter_by(id=panel_id).first() if panel_id else None
        verify_ssl = bool(getattr(panel, "verify_ssl", False)) if panel else False
        inbound_id = panel.inbound_id if panel else None

    if not sub_link:
        await message.answer(f"سرویس «{esc(remark)}» (#{sid}) اصلاً لینک ساب ذخیره‌شده نداره.")
        return

    result = await fetch_sub_raw_debug(sub_link, verify_ssl=verify_ssl)
    lines = [f"🔍 سرویس «{esc(remark)}» (#{sid})", f"لینک: <code>{esc(sub_link)}</code>\n"]
    if not result.get("ok"):
        lines.append(f"❌ خطای اتصال: <code>{esc(result.get('error', ''))}</code>")
    else:
        lines.append(f"کد وضعیت HTTP: <b>{result['status']}</b>")
        lines.append(f"Content-Type: {esc(result.get('content_type', ''))}")
        lines.append(f"طول بدنه: {result['body_len']} کاراکتر")
        preview = result.get("body_preview", "").strip()
        if preview:
            lines.append(f"\n۳۰۰ کاراکتر اول پاسخ:\n<code>{esc(preview)}</code>")
        else:
            lines.append("\n(بدنه‌ی پاسخ کاملاً خالی بود)")

    # مقایسه‌ی مستقیم: subId واقعیِ همین لحظه‌ی این کلاینت روی پنل چیه؟
    if panel and client_email:
        try:
            xclient = make_client_from_panel(panel)
            try:
                sub_info = await xclient.fix_client_sub_id_verbose(inbound_id, client_email)
            finally:
                await xclient.close()
            lines.append("\n🧩 وضعیت subId روی پنل:")
            matches = sub_info.get("matches") or []
            if not sub_info.get("found"):
                lines.append(f"کلاینتی با email=«{esc(client_email)}» روی هیچ inbound این پنل پیدا نشد.")
            else:
                if len(matches) > 1:
                    lines.append(f"⚠️ این کلاینت روی {len(matches)} inbound هم‌زمان پیدا شد:")
                for m in matches:
                    if m.get("already_ok"):
                        lines.append(
                            f"• inbound #{m['inbound_id']}: subId از قبل درست بود "
                            f"(<code>{esc(m['old_sub_id'])}</code>) — مشکلی نداره.")
                    else:
                        lines.append(
                            f"• inbound #{m['inbound_id']}: subId قبلی "
                            f"<code>{esc(m['old_sub_id']) or '(خالی)'}</code> بود، اصلاح شد → "
                            f"success={m.get('api_success')}, msg=<code>{esc(m.get('api_msg', ''))}</code>")
        except Exception as e:
            lines.append(f"\n🧩 بررسی subId روی پنل هم ناموفق بود: <code>{esc(str(e))}</code>")

    await message.answer("\n".join(lines), parse_mode="HTML")


@router.callback_query(F.data == "adm:finance")
@_manage_only
async def adm_finance(call: CallbackQuery):
    """گزارش مالی تفصیلی — درآمد به تفکیک پلن و روزانه/هفتگی/ماهانه."""
    await call.answer("⏳ در حال محاسبه...")
    await _send_finance_report(call)


@router.callback_query(F.data == "adm:finance_reset_confirm")
@_owner_only
async def adm_finance_reset_confirm(call: CallbackQuery):
    """تأیید حذف کامل تاریخچه‌ی تراکنش‌ها (برای پاک کردن آمار تستی)."""
    with get_session() as s:
        count = s.query(Transaction).count()
    await call.message.edit_text(
        f"⚠️ <b>ریست آمار مالی</b>\n\n"
        f"این کار <b>{count} تراکنش</b> ثبت‌شده (خرید، شارژ کیف‌پول، رفرال و...) رو "
        "برای همیشه پاک می‌کنه و گزارش مالی/آمار درآمد از صفر شروع می‌شه.\n\n"
        "🛡 <b>موجودی فعلی کیف‌پول کاربرها دست‌نخورده باقی می‌مونه</b> — فقط تاریخچه و "
        "گزارش درآمد پاک می‌شه.\n\n"
        "این عملیات <b>غیرقابل بازگشت</b> است. مطمئنی؟",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [ikb("✅ بله، همه رو پاک کن", style=DANGER, callback_data="adm:finance_reset_do")],
            [ikb("❌ انصراف", style=PRIMARY, callback_data="adm:finance")],
        ]),
        parse_mode="HTML",
    )
    await call.answer()


@router.callback_query(F.data == "adm:finance_reset_do")
@_owner_only
async def adm_finance_reset_do(call: CallbackQuery):
    with get_session() as s:
        count = s.query(Transaction).delete()
    log_action(call.from_user.id, "finance_reset", f"deleted={count}")
    await call.answer("✅ آمار مالی ریست شد", show_alert=True)
    await _send_finance_report(call)


@router.callback_query(F.data == "adm:panel_test")
@_manage_only
async def adm_panel_test(call: CallbackQuery):
    """تست زنده اتصال به هر پنل."""
    await call.answer("⏳ در حال تست پنل‌ها...")
    await call.message.edit_text("⏳ در حال تست اتصال پنل‌ها...\nممکن است چند ثانیه طول بکشد.")

    with get_session() as s:
        panels = s.query(Panel).filter_by(is_active=True).all()
        panel_data = [(p.id, p.name, p) for p in panels]

    if not panel_data:
        await call.message.edit_text("هیچ پنل فعالی وجود ندارد.",
                                     reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                                         ikb("🔙 بازگشت", style=PRIMARY, callback_data="adm:stats")
                                     ]]))
        return

    import asyncio as _asyncio

    from app.panel.xui import make_client_from_panel

    async def _test_one(panel_obj):
        try:
            client = make_client_from_panel(panel_obj)
            await client.list_inbounds()
            ver = await client.get_openapi_version()
            await client.close()
            return True, ver
        except Exception as ex:
            return False, str(ex)[:60]

    results = await _asyncio.gather(*[_test_one(p) for _, _, p in panel_data],
                                    return_exceptions=True)

    lines = ["🖥 <b>نتیجه تست پنل‌ها:</b>\n"]
    for (_pid, name, _), res in zip(panel_data, results, strict=False):
        if isinstance(res, Exception):
            lines.append(f"❌ <b>{name}</b> — خطا: {str(res)[:50]}")
        elif res[0]:
            ver_txt = f" (نسخه‌ی پنل: {res[1]})" if res[1] else ""
            lines.append(f"✅ <b>{name}</b> — متصل{ver_txt}")
        else:
            lines.append(f"❌ <b>{name}</b> — {res[1]}")

    back_kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("🔄 تست مجدد", style=SUCCESS, callback_data="adm:panel_test")],
        [ikb("🔙 بازگشت به آمار", style=PRIMARY, callback_data="adm:stats")],
    ])
    await call.message.edit_text("\n".join(lines), reply_markup=back_kb, parse_mode="HTML")


# ============ آمار زنده پنل‌ها ============
@router.callback_query(F.data == "adm:panel_stats")
@_manage_only
async def adm_panel_stats(call: CallbackQuery):
    """آمار زنده: کلاینت فعال، ترافیک و وضعیت inboundها به تفکیک هر پنل."""
    await call.answer("⏳ در حال دریافت آمار پنل‌ها...")
    await call.message.edit_text(
        "⏳ در حال دریافت آمار زنده از پنل‌ها...\nممکن است چند ثانیه طول بکشد."
    )

    with get_session() as s:
        panels = s.query(Panel).filter_by(is_active=True).all()
        panel_list = [(p.id, p.name, p) for p in panels]

    if not panel_list:
        await call.message.edit_text(
            "هیچ پنل فعالی وجود ندارد.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                ikb("🔙 بازگشت به آمار", style=PRIMARY, callback_data="adm:stats")
            ]]),
        )
        return

    import asyncio as _asyncio

    from app.panel.xui import make_client_from_panel

    async def _fetch_stats(panel_obj):
        try:
            client = make_client_from_panel(panel_obj)
            inbounds = await client.list_inbounds()
            await client.close()
            return inbounds, None
        except Exception as ex:
            return None, str(ex)[:80]

    results = await _asyncio.gather(
        *[_fetch_stats(p) for _, _, p in panel_list],
        return_exceptions=True,
    )

    lines = ["📊 <b>آمار زنده پنل‌ها</b>\n"]
    total_active = total_inactive = total_bytes = 0

    for (_pid, name, _), res in zip(panel_list, results, strict=False):
        if isinstance(res, Exception):
            lines.append(f"❌ <b>{name}</b> — خطا: {str(res)[:60]}\n")
            continue

        inbounds, err = res
        if err or inbounds is None:
            lines.append(f"❌ <b>{name}</b> — {err or 'خطای ناشناخته'}\n")
            continue

        p_active = p_inactive = 0
        p_up = p_down = 0
        inbound_lines = []

        for ib in inbounds:
            ib_up = int(ib.get("up") or 0)
            ib_down = int(ib.get("down") or 0)
            p_up += ib_up
            p_down += ib_down

            clients = ib.get("clientStats") or []
            ib_active = sum(1 for c in clients if c.get("enable"))
            ib_inactive = len(clients) - ib_active
            p_active += ib_active
            p_inactive += ib_inactive

            ib_status = "🟢" if ib.get("enable") else "🔴"
            ib_name = (ib.get("remark") or f"#{ib.get('id', '?')}")[:20]
            inbound_lines.append(
                f"  {ib_status} <code>{ib_name}</code> — "
                f"👤 {ib_active}/{ib_active + ib_inactive} فعال | "
                f"⬆ {human_bytes(ib_up)} ⬇ {human_bytes(ib_down)}"
            )

        total_active += p_active
        total_inactive += p_inactive
        total_bytes += p_up + p_down

        lines.append(
            f"🖥 <b>{name}</b>\n"
            f"  👥 کلاینت: ✅ {p_active} فعال / ❌ {p_inactive} غیرفعال\n"
            f"  📶 ترافیک: ⬆ {human_bytes(p_up)} | ⬇ {human_bytes(p_down)}\n"
            f"  📡 inbound‌ها ({len(inbounds)}):"
        )
        lines.extend(inbound_lines)
        lines.append("")

    lines.append("─────────────")
    lines.append(
        f"🔢 <b>جمع کل:</b> ✅ {total_active} فعال / ❌ {total_inactive} غیرفعال\n"
        f"📦 <b>ترافیک کل:</b> {human_bytes(total_bytes)}"
    )

    back_kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("🔄 بروزرسانی", style=SUCCESS, callback_data="adm:panel_stats")],
        [ikb("🔙 بازگشت به آمار", style=PRIMARY, callback_data="adm:stats")],
    ])
    await call.message.edit_text("\n".join(lines), reply_markup=back_kb, parse_mode="HTML")


# ============ پیام همگانی ============
@router.callback_query(F.data == "adm:broadcast")
@_manage_only
async def adm_broadcast(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.broadcast)
    await call.message.edit_text(
        "📣 پیام همگانی را ارسال کنید.\n"
        "برای زمان‌بندی، اول تاریخ را به شکل زیر در خط اول بنویسید:\n"
        f"{code_html('SCHEDULE 2026-06-20 09:00')}\nسپس در خطوط بعد متن پیام.",
        parse_mode="HTML", reply_markup=admin_cancel_nav_kb())


@router.message(AdminStates.broadcast)
@_manage_only
async def do_broadcast(message: Message, state: FSMContext):
    if not _require_text(message):
        await message.answer("⚠️ پیام همگانی باید متنی باشد؛ متن را بفرستید یا لغو کنید.",
                             reply_markup=admin_cancel_nav_kb())
        return
    text = message.text or ""
    # زمان‌بندی — مستقیم اجرا میشه بدون preview
    if text.startswith("SCHEDULE"):
        await state.clear()
        try:
            first, body = text.split("\n", 1)
            when = dt.datetime.strptime(first.replace("SCHEDULE", "").strip(),
                                        "%Y-%m-%d %H:%M")
            from app.scheduler import schedule_broadcast
            schedule_broadcast(message.bot, body, when)
            await message.answer(f"⏰ پیام برای {when} زمان‌بندی شد.")
            return
        except Exception as e:
            await message.answer(f"❌ فرمت زمان‌بندی نادرست: {e}")
            return

    # ارسال فوری — ابتدا پیش‌نمایش + تأیید
    with get_session() as s:
        user_count = s.query(User).filter_by(is_banned=False).count()

    # ذخیره مختصات پیام اصلی در state
    await state.update_data(
        bc_msg_id=message.message_id,
        bc_chat_id=message.chat.id,
        bc_user_count=user_count,
    )
    await state.set_state(AdminStates.broadcast_confirm)

    # نمایش پیش‌نمایش
    await message.answer("👁 <b>پیش‌نمایش پیام همگانی:</b>", parse_mode="HTML")
    await message.copy_to(message.chat.id)

    confirm_kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb(f"✅ ارسال به {user_count} کاربر", style=SUCCESS, callback_data="adm:bc_confirm")],
        [ikb("❌ انصراف", style=DANGER, callback_data="adm:bc_cancel")],
    ])
    await message.answer(
        f"⬆️ پیام بالا به <b>{user_count}</b> کاربر ارسال می‌شود.\nتأیید می‌کنید؟",
        reply_markup=confirm_kb,
        parse_mode="HTML",
    )


@router.callback_query(F.data == "adm:bc_confirm", AdminStates.broadcast_confirm)
@_manage_only
async def broadcast_do_send(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    bc_msg_id = data.get("bc_msg_id")
    bc_chat_id = data.get("bc_chat_id")
    user_count = data.get("bc_user_count", 0)
    await state.clear()
    await call.answer()
    await call.message.edit_text(f"⏳ در حال ارسال به {user_count} کاربر...")

    with get_session() as s:
        ids = [u.tg_id for u in s.query(User).filter_by(is_banned=False).all()]
    sent, failed = 0, 0
    for uid in ids:
        try:
            await call.bot.copy_message(uid, from_chat_id=bc_chat_id, message_id=bc_msg_id)
            sent += 1
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            try:
                await call.bot.copy_message(uid, from_chat_id=bc_chat_id, message_id=bc_msg_id)
                sent += 1
            except Exception:
                failed += 1
        except Exception:
            failed += 1
        await asyncio.sleep(0.05)

    await call.message.edit_text(f"✅ ارسال شد به {sent} کاربر، ناموفق: {failed}.")
    log_action(call.from_user.id, "broadcast", f"sent={sent} failed={failed}")


@router.callback_query(F.data == "adm:bc_cancel", AdminStates.broadcast_confirm)
@_manage_only
async def broadcast_cancel(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.answer("ارسال لغو شد.", show_alert=True)
    role = repo.admin_role_for(call.from_user.id)
    await call.message.edit_text("❌ ارسال همگانی لغو شد.",
                                 reply_markup=admin_menu_kb("fa", role=role))


# ============ مدیریت کاربران ============
@router.callback_query(F.data == "adm:users")
@_admin_only
async def adm_users(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.find_user)
    await call.message.edit_text(
        "🔍 آیدی عددی، یوزرنیم یا نام کاربر را ارسال کنید:\n\n"
        "یا اگر اطلاعاتی ندارید، لیست کاربران را ببینید:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [ikb("📋 لیست کاربران", style=PRIMARY, callback_data="adm:users:list:0")],
            [ikb(t("cancel", "fa"), style=DANGER, callback_data="state:cancel")],
        ]),
    )


@router.callback_query(F.data.startswith("adm:users:list:"))
@_admin_only
async def adm_users_list(call: CallbackQuery, state: FSMContext):
    """لیست کاربران بدون نیاز به تایپ چیزی — برای وقتی ادمین اطلاعاتی از کاربر ندارد."""
    page = int(call.data.split(":")[3])
    page_size = 15
    with get_session() as s:
        total = s.query(User).count()
        users = (s.query(User).order_by(User.id.desc())
                 .offset(page * page_size).limit(page_size).all())
        rows = [[ikb(f"{(u.full_name or '—')} (@{u.username})" if u.username
                      else f"{(u.full_name or '—')} — {u.tg_id}",
                      style=PRIMARY, callback_data=f"usr:{u.tg_id}")] for u in users]

    nav = []
    if page > 0:
        nav.append(ikb("◀️ قبلی", style=PRIMARY, callback_data=f"adm:users:list:{page-1}"))
    if (page + 1) * page_size < total:
        nav.append(ikb("بعدی ▶️", style=PRIMARY, callback_data=f"adm:users:list:{page+1}"))
    if nav:
        rows.append(nav)
    rows.append([ikb(t("cancel", "fa"), style=DANGER, callback_data="state:cancel")])

    shown_from = page * page_size + 1
    shown_to = min(total, (page + 1) * page_size)
    await state.clear()
    await call.message.edit_text(
        f"👥 کاربران (نمایش {shown_from}-{shown_to} از {total}):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await call.answer()


@router.message(AdminStates.find_user)
@_admin_only
async def find_user(message: Message, state: FSMContext):
    q = (message.text or "").strip().lstrip("@")
    if not q:
        await message.answer("عبارت جستجو خالی است؛ آیدی/یوزرنیم/نام را متنی بفرستید.")
        return
    await state.clear()
    with get_session() as s:
        if q.isdigit():
            matches = s.query(User).filter_by(tg_id=int(q)).all()
        else:
            # جستجوی واقعی: تطابق جزئی روی یوزرنیم و نام کامل (نه فقط تطابق دقیق)
            like = f"%{q}%"
            matches = (s.query(User)
                       .filter((User.username.ilike(like)) | (User.full_name.ilike(like)))
                       .order_by(User.id.desc()).limit(20).all())
        found = [(u.tg_id, u.full_name or "—", u.username or "") for u in matches]

    if not found:
        await message.answer("کاربری یافت نشد.")
        return
    if len(found) == 1:
        await _show_user(message, found[0][0], viewer_id=message.from_user.id)
        return
    # چند نتیجه: لیست انتخاب
    rows = [[ikb(f"{name} (@{uname})" if uname else f"{name} — {tgid}",
               style=PRIMARY, callback_data=f"usr:{tgid}")] for (tgid, name, uname) in found]
    await message.answer(f"🔎 {len(found)} نتیجه یافت شد. یکی را انتخاب کنید:",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


# ============ جستجوی سرویس ============
@router.callback_query(F.data == "adm:search_service")
@_admin_only
async def adm_search_service(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.search_service)
    await call.message.edit_text(
        "🔍 نام سرویس (remark) یا یوزرنیم/آیدی صاحب سرویس را بفرستید:\n\n"
        "یا اگر اطلاعاتی ندارید، لیست سرویس‌ها را ببینید:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [ikb("📋 لیست سرویس‌ها", style=PRIMARY, callback_data="adm:svc:list:0")],
            [ikb(t("cancel", "fa"), style=DANGER, callback_data="state:cancel")],
        ]),
    )
    await call.answer()


@router.callback_query(F.data.startswith("adm:svc:list:"))
@_admin_only
async def adm_services_list(call: CallbackQuery, state: FSMContext):
    """لیست سرویس‌ها بدون نیاز به تایپ چیزی — برای وقتی ادمین اطلاعاتی از سرویس ندارد."""
    page = int(call.data.split(":")[3])
    page_size = 12
    with get_session() as s:
        total = s.query(Service).count()
        services = (s.query(Service).order_by(Service.id.desc())
                    .offset(page * page_size).limit(page_size).all())
        rows = []
        for svc in services:
            owner = s.query(User).filter_by(id=svc.user_id).first()
            owner_tag = f"@{owner.username}" if owner and owner.username else (
                str(owner.tg_id) if owner else "—")
            label = f"{svc.remark or ('#' + str(svc.id))} — {owner_tag}"
            rows.append([ikb(label, style=PRIMARY, callback_data=f"admsvc:{svc.id}")])

    nav = []
    if page > 0:
        nav.append(ikb("◀️ قبلی", style=PRIMARY, callback_data=f"adm:svc:list:{page-1}"))
    if (page + 1) * page_size < total:
        nav.append(ikb("بعدی ▶️", style=PRIMARY, callback_data=f"adm:svc:list:{page+1}"))
    if nav:
        rows.append(nav)
    rows.append([ikb(t("cancel", "fa"), style=DANGER, callback_data="state:cancel")])

    shown_from = page * page_size + 1
    shown_to = min(total, (page + 1) * page_size)
    await state.clear()
    await call.message.edit_text(
        f"📦 سرویس‌ها (نمایش {shown_from}-{shown_to} از {total}):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await call.answer()


@router.message(AdminStates.search_service)
@_admin_only
async def do_search_service(message: Message, state: FSMContext):
    q = (message.text or "").strip().lstrip("@")
    if not q:
        await message.answer("عبارت جستجو خالی است؛ نام سرویس یا کاربر را متنی بفرستید.")
        return
    await state.clear()

    import datetime as _dt
    now = _dt.datetime.now(_dt.UTC)

    with get_session() as s:
        # جستجو بر اساس remark سرویس
        like = f"%{q}%"
        svc_by_remark = (s.query(Service)
                         .filter(Service.remark.ilike(like))
                         .order_by(Service.id.desc()).limit(15).all())

        # جستجو بر اساس کاربر (آیدی یا یوزرنیم)
        user_ids: list[int] = []
        if q.isdigit():
            u = s.query(User).filter_by(tg_id=int(q)).first()
            if u:
                user_ids = [u.id]
        else:
            users = (s.query(User)
                     .filter((User.username.ilike(like)) | (User.full_name.ilike(like)))
                     .all())
            user_ids = [u.id for u in users]

        svc_by_user = []
        if user_ids:
            svc_by_user = (s.query(Service)
                           .filter(Service.user_id.in_(user_ids))
                           .order_by(Service.id.desc()).limit(15).all())

        # ترکیب و حذف تکراری
        seen: set[int] = set()
        services = []
        for svc in svc_by_remark + svc_by_user:
            if svc.id not in seen:
                seen.add(svc.id)
                services.append(svc)
        services = services[:20]

        if not services:
            await message.answer("🔎 سرویسی یافت نشد.")
            return

        # ساخت لیست با اطلاعات کاربر
        rows = []
        for svc in services:
            owner = s.query(User).filter_by(id=svc.user_id).first()
            owner_tag = f"@{owner.username}" if (owner and owner.username) else (
                str(owner.tg_id) if owner else "؟")
            # وضعیت
            status_icon = {"active": "✅", "disabled": "🔴", "expired": "⏰"}.get(
                svc.status, "❓")
            # انقضا
            if svc.expire_at:
                exp = svc.expire_at
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=_dt.UTC)
                days_left = (exp - now).days
                exp_str = f"{days_left}روز" if days_left >= 0 else "منقضی"
            else:
                exp_str = "∞"
            label = f"{status_icon} {svc.remark[:22]} | {owner_tag} | {exp_str}"
            rows.append([ikb(label, style=PRIMARY, callback_data=f"admsvc:{svc.id}")])

    rows.append([ikb("🔙 بازگشت", style=PRIMARY, callback_data="adm:back")])
    await message.answer(
        f"🔎 {len(seen)} سرویس یافت شد:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data.startswith("admsvc:"))
@_admin_only
async def adm_service_detail(call: CallbackQuery):
    """نمایش جزئیات یک سرویس (از نتایج جستجو) با اکشن‌های مدیریتی."""
    sid = int(call.data.split(":")[1])
    is_manager = repo.can_manage(call.from_user.id)
    import datetime as _dt
    now = _dt.datetime.now(_dt.UTC)

    with get_session() as s:
        svc = s.query(Service).filter_by(id=sid).first()
        if not svc:
            await call.answer("سرویس یافت نشد", show_alert=True)
            return
        owner = s.query(User).filter_by(id=svc.user_id).first()
        plan = s.query(Plan).filter_by(id=svc.plan_id).first() if svc.plan_id else None
        panel = s.query(Panel).filter_by(id=svc.panel_id).first() if svc.panel_id else None

        owner_tag = f"@{owner.username}" if (owner and owner.username) else (
            str(owner.tg_id) if owner else "؟")
        owner_tg = owner.tg_id if owner else 0

        status_map = {"active": "فعال ✅", "disabled": "غیرفعال 🔴", "expired": "منقضی ⏰"}
        status_str = status_map.get(svc.status, svc.status)

        if svc.expire_at:
            exp = svc.expire_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=_dt.UTC)
            days_left = (exp - now).days
            exp_str = jalali_or_iso(exp) + (f" ({days_left} روز)" if days_left >= 0 else " (منقضی)")
        else:
            exp_str = "نامحدود"

        plan_str = plan.title if plan else "بدون پلن (آزمایشی)"
        panel_str = f"{panel.name} (#{panel.id})" if panel else f"#{svc.panel_id}"
        inbound_id = panel.inbound_id if panel else None
        panel_obj = panel
        client_email = svc.client_email

        text = (
            f"🧩 <b>سرویس #{svc.id}</b>\n"
            f"📛 نام: <code>{esc(svc.remark)}</code>\n"
            f"👤 صاحب: {esc(owner_tag)} (ID: {owner_tg})\n"
            f"📦 پلن: {esc(plan_str)}\n"
            f"⚙️ وضعیت: {status_str}\n"
            f"📅 انقضا: {exp_str}\n"
            f"🖥 پنل: {esc(panel_str)}"
            + (f" — inbound #{inbound_id}" if inbound_id is not None else "")
        )
        if is_manager:
            # UUID و Email/Sub ID اعتبارنامه‌ی اتصال‌اند؛ پشتیبانی نمی‌بیند.
            text += (
                f"\n🪪 Email/Sub ID روی پنل: <code>{esc(svc.client_email or '—')}</code>\n"
                f"🔑 UUID: <code>{esc(svc.client_uuid or '—')}</code>"
            )

    # بررسی زنده: همین الان این کلاینت واقعاً روی پنل هست یا نه (نه فقط دیتابیس بات)
    live_line = "\n\n⏳ در حال بررسی زنده‌ی پنل..."
    kb_rows = [[ikb("👤 مشاهده صاحب سرویس", style=PRIMARY, callback_data=f"usr:{owner_tg}")]]
    if is_manager:
        kb_rows.append([ikb("🎒 بک‌آپ‌های این سرویس", style=PRIMARY, callback_data=f"asvcbk:{sid}")])
        kb_rows.append([ikb("🔄 تمدید رایگان", style=PRIMARY, callback_data=f"asvcrenew:{sid}")])
        kb_rows.append([ikb("🗑 حذف سرویس از پنل", style=DANGER, callback_data=f"asvcdel:{sid}")])
    kb_rows.append([ikb("🔙 جستجوی جدید", style=PRIMARY, callback_data="adm:search_service")])
    kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
    await call.message.edit_text(text + live_line, reply_markup=kb, parse_mode="HTML")
    await call.answer()

    live_result = "\n\n⚠️ بررسی زنده‌ی پنل انجام نشد (پنل ثبت نشده)."
    if not is_manager:
        live_result = ""
    elif panel_obj and client_email:
        try:
            xclient = make_client_from_panel(panel_obj)
            try:
                found = await xclient.find_client_anywhere(client_email)
            finally:
                await xclient.close()
            if found:
                live_result = (
                    f"\n\n✅ روی پنل پیدا شد — inbound #{found['inbound_id']} "
                    f"({esc(found.get('inbound_remark', '') or '—')}), "
                    f"enable={found.get('enable')}"
                )
            else:
                live_result = (
                    "\n\n❌ این کلاینت با این email روی هیچ inbound این پنل پیدا نشد!"
                )
        except Exception as e:
            live_result = f"\n\n⚠️ خطا در بررسی زنده‌ی پنل: <code>{esc(str(e))}</code>"

    try:
        await call.message.edit_text(text + live_result, reply_markup=kb, parse_mode="HTML")
    except Exception:
        pass


def _user_detail(uid: int, viewer_id: int | None = None):
    """متن و کیبورد جزئیات کاربر. دکمه‌های حساس (بن/تغییر موجودی/تاریخچه)
    فقط برای مدیر ساخته می‌شوند؛ پشتیبانی فقط مشاهده می‌کند."""
    is_manager = viewer_id is not None and repo.can_manage(viewer_id)
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=uid).first()
        if not u:
            return None, None
        svc_count = s.query(Service).filter_by(user_id=u.id).count()
        active_count = s.query(Service).filter_by(user_id=u.id, status="active").count()
        info = (f"👤 <b>{esc(u.full_name)}</b> (@{esc(u.username)})\n"
                f"🆔 ID: <code>{u.tg_id}</code>\n"
                f"─────────────\n"
                f"👛 موجودی: <b>{format_toman(u.balance)} تومان</b>\n"
                f"🎁 گیگ رایگان: <b>{u.free_gb or 0} گیگ</b>\n"
                f"📦 سرویس‌ها: {svc_count} (فعال: {active_count})\n"
                f"🍃 درآمد رفرال: {format_toman(u.referral_earnings or 0)} تومان\n"
                f"🔵 وضعیت: {'بن 🚫' if u.is_banned else 'فعال ✅'}")
    rows = []
    if is_manager:
        rows.append([ikb("🚫 بن کاربر", style=DANGER, callback_data=f"ban:{uid}"),
                     ikb("✅ آنبن کاربر", style=SUCCESS, callback_data=f"unban:{uid}")])
        rows.append([ikb("💰 تغییر موجودی", style=PRIMARY, callback_data=f"baladj:{uid}"),
                     ikb("📦 سرویس‌ها", style=PRIMARY, callback_data=f"usvc:{uid}")])
        rows.append([ikb("📜 تاریخچه تراکنش", style=PRIMARY, callback_data=f"hist:{uid}")])
    else:
        rows.append([ikb("📦 سرویس‌ها", style=PRIMARY, callback_data=f"usvc:{uid}")])
    rows.append([ikb("🔙 بازگشت", style=PRIMARY, callback_data="adm:users")])
    return info, InlineKeyboardMarkup(inline_keyboard=rows)


async def _show_user(target, uid: int, edit: bool = False,
                     viewer_id: int | None = None):
    info, kb = _user_detail(uid, viewer_id=viewer_id)
    if not info:
        if edit:
            await target.edit_text("❌ کاربر یافت نشد.")
        else:
            await target.answer("❌ کاربر یافت نشد.")
        return
    if edit:
        await target.edit_text(info, reply_markup=kb, parse_mode="HTML")
    else:
        await target.answer(info, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data.startswith("usr:"))
@_admin_only
async def show_user_cb(call: CallbackQuery):
    uid = int(call.data.split(":")[1])
    await _show_user(call.message, uid, edit=True, viewer_id=call.from_user.id)
    await call.answer()


# ---------- تغییر دستی موجودی کیف‌پول ----------
@router.callback_query(F.data.startswith("baladj:"))
@_manage_only
async def balance_adjust_start(call: CallbackQuery, state: FSMContext):
    uid = int(call.data.split(":")[1])
    await state.set_state(AdminStates.adjust_balance)
    await state.update_data(adj_uid=uid, ui_msg_id=call.message.message_id)
    cancel_kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("❌ انصراف", style=DANGER, callback_data=f"usr:{uid}")]])
    txt = (
        "💰 مبلغ تغییر موجودی را بفرستید (تومان):\n\n"
        "➕ عدد مثبت = افزایش (هدیه/جبران)\n"
        "➖ عدد منفی = کسر\n\n"
        "مثال: <code>50000</code> یا <code>-20000</code>"
    )
    try:
        await call.message.edit_text(txt, parse_mode="HTML", reply_markup=cancel_kb)
    except Exception:
        await call.message.answer(txt, parse_mode="HTML", reply_markup=cancel_kb)
    await call.answer()


@router.message(AdminStates.adjust_balance)
@_manage_only
async def balance_adjust_do(message: Message, state: FSMContext):
    """مرحله‌ی اول تغییر موجودی: اعتبارسنجی + نمایش تأیید (هنوز اعمال نمی‌شود)."""
    data = await state.get_data()
    uid = data.get("adj_uid")
    amount = parse_int_in_range(message.text, min_value=-MAX_BALANCE_ADJUST,
                                max_value=MAX_BALANCE_ADJUST)
    cancel_kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("❌ انصراف", style=DANGER, callback_data=f"usr:{uid}" if uid else "adm:users")]])
    if amount is None or amount == 0:
        await _advance(
            message, state,
            f"عدد نامعتبر است. مبلغی غیرصفر بین "
            f"{format_toman(-MAX_BALANCE_ADJUST)} و {format_toman(MAX_BALANCE_ADJUST)} "
            f"تومان بفرستید:", reply_markup=cancel_kb)
        return
    if not uid:
        await state.clear()
        await _advance(message, state, "منقضی شد، دوباره تلاش کنید.")
        return
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=uid).first()
        if not u:
            await state.clear()
            await _advance(message, state, "کاربر یافت نشد.")
            return
        balance = u.balance or 0
    if amount < 0 and balance + amount < 0:
        await _advance(
            message, state,
            f"موجودی کاربر ({format_toman(balance)} تومان) برای کسر "
            f"{format_toman(-amount)} تومان کافی نیست؛ موجودی منفی نمی‌شود. "
            f"مبلغ دیگری بفرستید:", reply_markup=cancel_kb)
        return
    import secrets as _secrets
    nonce = _secrets.token_hex(6)
    await state.set_state(AdminStates.adjust_balance_confirm)
    await state.update_data(adj_uid=uid, adj_amount=amount, adj_nonce=nonce)
    verb = "افزایش" if amount > 0 else "کسر"
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        ikb("✅ تأیید و اعمال", style=SUCCESS, callback_data=f"baladjyes:{nonce}"),
        ikb("❌ انصراف", style=DANGER, callback_data=f"usr:{uid}"),
    ]])
    await _advance(
        message, state,
        f"💰 تأیید تغییر موجودی کاربر <code>{uid}</code>\n"
        f"موجودی فعلی: <b>{format_toman(balance)} تومان</b>\n"
        f"{verb}: <b>{format_toman(abs(amount))} تومان</b>\n"
        f"موجودی بعد از اعمال: <b>{format_toman(balance + amount)} تومان</b>",
        parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("baladjyes:"),
                       AdminStates.adjust_balance_confirm)
@_manage_only
async def balance_adjust_confirm(call: CallbackQuery, state: FSMContext):
    """مرحله‌ی دوم: اعمال یک‌باره با nonce — دابل‌کلیک/ارسال دوباره اعمال دوم ندارد."""
    data = await state.get_data()
    uid = data.get("adj_uid")
    amount = data.get("adj_amount")
    nonce = call.data.split(":", 1)[1]
    if not uid or amount is None or nonce != data.get("adj_nonce"):
        await call.answer("منقضی شد، دوباره تلاش کنید.", show_alert=True)
        return
    # nonce قبل از اعمال مصرف و state پاک می‌شود تا کلیک دوم هیچ اثری نداشته باشد.
    await state.clear()
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    # بازبینی موجودی در لحظه‌ی اعمال (ممکن است بین دو مرحله عوض شده باشد).
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=uid).first()
        if not u:
            await call.answer("کاربر یافت نشد", show_alert=True)
            return
        if amount < 0 and (u.balance or 0) + amount < 0:
            await call.answer(
                "موجودی کاربر دیگر کافی نیست؛ اعمال نشد.", show_alert=True)
            return
    try:
        wallet.add_balance(uid, amount, kind="admin",
                           description=f"تنظیم دستی توسط ادمین {call.from_user.id}")
    except Exception as e:
        await call.message.answer(f"❌ خطا: {e}", parse_mode=None)
        return
    log_action(call.from_user.id, "balance_adjust", f"user={uid} amount={amount}")
    try:
        if amount >= 0:
            await call.bot.send_message(uid, f"🎁 مبلغ <b>{format_toman(amount)} تومان</b> به کیف پول شما اضافه شد. ✅", parse_mode="HTML")
        else:
            await call.bot.send_message(uid, f"➖ مبلغ <b>{format_toman(-amount)} تومان</b> از کیف پول شما کسر شد.", parse_mode="HTML")
    except Exception:
        pass
    await call.answer("اعمال شد ✅")
    await call.message.answer(
        f"✅ موجودی کاربر <code>{uid}</code> به‌اندازه‌ی <b>{format_toman(amount)} تومان</b> تغییر کرد.",
        parse_mode="HTML")
    await _show_user(call.message, uid, viewer_id=call.from_user.id)


# ---------- مدیریت سرویس‌های یک کاربر از پنل ----------
@router.callback_query(F.data.startswith("usvc:"))
@_admin_only
async def user_services(call: CallbackQuery):
    uid = int(call.data.split(":")[1])
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=uid).first()
        if not u:
            await call.answer("یافت نشد", show_alert=True)
            return
        svcs = (s.query(Service)
                .filter(Service.user_id == u.id,
                        Service.status.in_(["active", "expired", "disabled"]))
                .order_by(Service.id.desc()).all())
        rows = [(sv.id, sv.remark, sv.status, sv.expire_at) for sv in svcs]
    if not rows:
        await call.message.answer("این کاربر سرویس فعالی ندارد.")
        await call.answer()
        return
    for sid, remark, status, expire_at in rows:
        info = (f"📦 سرویس #{sid}\n{remark}\nوضعیت: {status}\n"
                f"انقضا: {jalali_or_iso(expire_at)}")
        kb = None
        if repo.can_manage(call.from_user.id):
            kb = InlineKeyboardMarkup(inline_keyboard=[[
                ikb("🔄 تمدید", style=PRIMARY, callback_data=f"asvcrenew:{sid}"),
                ikb("🗑 حذف", style=DANGER, callback_data=f"asvcdel:{sid}"),
            ]])
        await call.message.answer(info, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("asvcrenew:"))
@_manage_only
async def admin_service_renew_ask(call: CallbackQuery):
    """تمدید رایگان — اول تأیید صریح (دابل‌کلیک = تمدید دوباره نمی‌شود)."""
    sid = int(call.data.split(":")[1])
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        ikb("✅ بله، تمدید کن", style=SUCCESS, callback_data=f"asvcrenewyes:{sid}"),
        ikb("❌ انصراف", style=DANGER, callback_data=f"admsvc:{sid}"),
    ]])
    await call.message.answer(
        f"🔄 سرویس #{sid} بدون کسر از کیف‌پول تمدید شود؟", reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("asvcrenewyes:"))
@_manage_only
async def admin_service_renew(call: CallbackQuery):
    sid = int(call.data.split(":")[1])
    if not _claim_inflight("renew", sid):
        await call.answer("⏳ تمدید همین سرویس در حال انجام است.", show_alert=True)
        return
    try:
        await call.answer("در حال تمدید...")
        try:
            await call.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        res = await provisioning.renew_service(sid)
        new_expire = res.get("expire_at")
        expire_txt = f"\nانقضای جدید: {jalali_or_iso(new_expire)}" if new_expire else "\nانقضا: نامحدود"
        await call.message.answer(f"✅ سرویس #{sid} تمدید شد (بدون کسر از کیف‌پول).{expire_txt}")
        log_action(call.from_user.id, "admin_renew", str(sid))
    except Exception as e:
        await call.message.answer(f"❌ خطا در تمدید: {e}", parse_mode=None)
    finally:
        _release_inflight("renew", sid)


@router.callback_query(F.data.startswith("asvcdel:"))
@_manage_only
async def admin_service_delete_ask(call: CallbackQuery):
    """حذف سرویس — اول تأیید صریح."""
    sid = int(call.data.split(":")[1])
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        ikb("🗑 بله، حذف کن", style=DANGER, callback_data=f"asvcdelyes:{sid}"),
        ikb("❌ انصراف", style=PRIMARY, callback_data=f"admsvc:{sid}"),
    ]])
    await call.message.answer(
        f"⚠️ سرویس #{sid} از پنل و دیتابیس حذف شود؟ این کار برگشت‌پذیر نیست.",
        reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("asvcdelyes:"))
@_manage_only
async def admin_service_delete(call: CallbackQuery):
    sid = int(call.data.split(":")[1])
    if not _claim_inflight("delete_service", sid):
        await call.answer("⏳ حذف همین سرویس در حال انجام است.", show_alert=True)
        return
    try:
        await call.answer("در حال حذف...")
        try:
            await call.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await provisioning.delete_service(sid)
        await call.message.answer(f"🗑 سرویس #{sid} از پنل و دیتابیس حذف شد.")
        log_action(call.from_user.id, "admin_delete_service", str(sid))
    except Exception as e:
        await call.message.answer(f"❌ خطا در حذف: {e}", parse_mode=None)
    finally:
        _release_inflight("delete_service", sid)


def _ban_guard(actor_id: int, target_id: int) -> str:
    """دلیل ممنوعیت بن/آنبن یا رشته‌ی خالی: مالک هرگز بن نمی‌شود و بن/آنبن
    ادمین‌ها فقط دست مالک است (مدیر نمی‌تواند ادمین دیگری را قفل کند)."""
    if repo.is_owner(target_id):
        return "مالک ربات قابل بن/آنبن نیست."
    if repo.is_admin(target_id) and not repo.is_owner(actor_id):
        return "بن/آنبن ادمین‌ها فقط توسط مالک انجام می‌شود."
    return ""


@router.callback_query(F.data.startswith("ban:"))
@_manage_only
async def ban_user_ask(call: CallbackQuery):
    uid = int(call.data.split(":")[1])
    reason = _ban_guard(call.from_user.id, uid)
    if reason:
        await call.answer(f"⛔️ {reason}", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        ikb("🚫 بله، بن کن", style=DANGER, callback_data=f"banyes:{uid}"),
        ikb("❌ انصراف", style=PRIMARY, callback_data=f"usr:{uid}"),
    ]])
    await call.message.answer(f"کاربر {uid} بن شود؟", reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("banyes:"))
@_manage_only
async def ban_user(call: CallbackQuery):
    uid = int(call.data.split(":")[1])
    reason = _ban_guard(call.from_user.id, uid)
    if reason:
        await call.answer(f"⛔️ {reason}", show_alert=True)
        return
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=uid).first()
        if u:
            u.is_banned = True
    await call.answer("کاربر بن شد 🚫", show_alert=True)
    log_action(call.from_user.id, "ban", str(uid))
    await _show_user(call.message, uid, edit=True, viewer_id=call.from_user.id)


@router.callback_query(F.data.startswith("unban:"))
@_manage_only
async def unban_user(call: CallbackQuery):
    uid = int(call.data.split(":")[1])
    reason = _ban_guard(call.from_user.id, uid)
    if reason:
        await call.answer(f"⛔️ {reason}", show_alert=True)
        return
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=uid).first()
        if u:
            u.is_banned = False
    await call.answer("کاربر آنبن شد ✅", show_alert=True)
    log_action(call.from_user.id, "unban", str(uid))
    await _show_user(call.message, uid, edit=True, viewer_id=call.from_user.id)


@router.callback_query(F.data.startswith("hist:"))
@_manage_only
async def purchase_history(call: CallbackQuery):
    uid = int(call.data.split(":")[1])
    await call.answer()
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=uid).first()
        if not u:
            await call.message.answer("❌ کاربر در دیتابیس یافت نشد.")
            return
        txs = s.query(Transaction).filter_by(user_id=u.id).order_by(
            Transaction.created_at.desc()).limit(15).all()
        lines = []
        for tx in txs:
            line = (f"{tx.created_at:%Y-%m-%d %H:%M} | {tx.kind} | "
                    f"{format_toman(tx.amount)} | {tx.status}")
            if tx.description:
                line += f"\n  ↳ {tx.description}"
            lines.append(line)
    await call.message.answer("📜 ۱۵ تراکنش اخیر:\n\n" + ("\n\n".join(lines) or "تراکنشی ثبت نشده"))


# ============ مدیریت پنل‌ها (ویزارد قدم‌به‌قدم) ============
def _panel_list_kb(info) -> InlineKeyboardMarkup:
    rows = []
    for (i, *_rest) in info:
        rows.append([ikb(f"✏️ ویرایش #{i}", style=PRIMARY, callback_data=f"editpanel:{i}"),
                     ikb(f"🗑 حذف #{i}", style=DANGER, callback_data=f"delpanel:{i}")])
        rows.append([ikb(f"🧹 آی‌پی‌های تمیز #{i}", style=PRIMARY, callback_data=f"cleanips:{i}")])
        rows.append([ikb(f"🔁 همگام‌سازی کلاینت‌های قدیمی #{i}", style=PRIMARY,
                          callback_data=f"syncpanel:{i}")])
    rows.append([ikb("➕ افزودن پنل جدید", style=SUCCESS, callback_data="panel:addstart")])
    rows.append([ikb("🔙 بازگشت", style=PRIMARY, callback_data="adm:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "adm:panels")
@_manage_only
async def adm_panels(call: CallbackQuery, state: FSMContext):
    await state.clear()
    with get_session() as s:
        info = [(p.id, p.name, p.is_active, p.active_clients, p.capacity)
                for p in s.query(Panel).all()]
        cf_info = {p.id: (bool(getattr(p, "is_cf", False)),
                          len([ln for ln in (getattr(p, "clean_ips", "") or "").splitlines() if ln.strip()]))
                  for p in s.query(Panel).all()}
    lines = []
    for (i, n, act, ac, cap) in info:
        is_cf, ip_count = cf_info.get(i, (False, 0))
        cf_tag = f" | ☁️ پشت کلادفلر ({ip_count} آی‌پی تمیز)" if is_cf else ""
        lines.append(f"#{i} {n} ({'فعال' if act else 'غیرفعال'}) - کاربران: {ac}/{cap}{cf_tag}")
    await call.message.edit_text(
        "🖥 پنل‌های فعلی:\n" + ("\n".join(lines) or "—"),
        reply_markup=_panel_list_kb(info))
    await call.answer()


@router.callback_query(F.data.startswith("cleanips:"))
@_manage_only
async def cleanips_start(call: CallbackQuery, state: FSMContext):
    pid = int(call.data.split(":")[1])
    with get_session() as s:
        p = s.query(Panel).filter_by(id=pid).first()
        if not p:
            await call.answer("یافت نشد", show_alert=True)
            return
        cur_ips = getattr(p, "clean_ips", "") or ""
        is_cf = bool(getattr(p, "is_cf", False))
    await state.set_state(AdminStates.set_clean_ips)
    await state.update_data(panel_id=pid, ui_msg_id=call.message.message_id)
    warn = "" if is_cf else (
        "\n\n⚠️ توجه: این پنل فعلاً «پشت کلادفلر» علامت نخورده، پس این آی‌پی‌ها "
        "استفاده نمی‌شوند مگر این‌که از «ویرایش پنل» گزینه‌ی پشت‌کلادفلر را بله کنید."
    )
    cur_txt = ("\n\nآی‌پی‌های فعلی:\n" + cur_ips) if cur_ips.strip() else ""
    txt = (
        "🧹 آی‌پی‌های تمیز این پنل را بفرستید — هر آی‌پی در یک خط (مثلاً ۵ تا ۶ تا).\n"
        "این آی‌پی‌ها هنگام تحویل کانفیگ به مشتری، جایگزین دامنه (address) می‌شوند تا "
        "اتصال مستقیم و بدون واسطه‌ی کلادفلر برقرار شود؛ sni/host دست‌نخورده می‌ماند." +
        warn + cur_txt +
        "\n\nبرای حذف همه‌ی آی‌پی‌ها بفرستید: -"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("❌ انصراف", style=DANGER, callback_data="panel:wizcancel")]])
    try:
        await call.message.edit_text(txt, reply_markup=kb)
    except Exception:
        await call.message.answer(txt, reply_markup=kb)
    await call.answer()


@router.message(AdminStates.set_clean_ips)
@_manage_only
async def cleanips_save(message: Message, state: FSMContext):
    data = await state.get_data()
    pid = data.get("panel_id")
    text = (message.text or "").strip()
    if not text:
        await _advance(message, state,
                       "⚠️ لیست آی‌پی را متنی بفرستید (یا - برای پاک‌کردن).")
        return
    if text == "-":
        ips_text = ""
    else:
        raw_ips = re.split(r"[\s,]+", text)
        ips = [ip.strip() for ip in raw_ips if ip.strip()]
        ips_text = "\n".join(ips)
    with get_session() as s:
        p = s.query(Panel).filter_by(id=pid).first()
        if not p:
            await state.clear()
            await _advance(message, state, "پنل یافت نشد.")
            return
        p.clean_ips = ips_text
    count = len(ips_text.splitlines()) if ips_text else 0
    if count:
        await _advance(message, state, f"✅ {count} آی‌پی تمیز برای این پنل ثبت شد.")
    else:
        await _advance(message, state, "✅ آی‌پی‌های تمیز این پنل پاک شد.")
    await state.clear()
    log_action(message.from_user.id, "set_clean_ips", f"panel={pid} count={count}")


# ============ همگام‌سازی کلاینت‌های قدیمی پنل ============
def _sync_card_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb("👤 تخصیص به کاربر", style=SUCCESS, callback_data="syncassign:start")],
        [ikb("⏭ رد کردن", style=PRIMARY, callback_data="syncskip")],
        [ikb("❌ پایان", style=DANGER, callback_data="syncdone")],
    ])


async def _sync_render(target, state: FSMContext, edit: bool = True) -> None:
    data = await state.get_data()
    orphans: list = data.get("sync_orphans") or []
    idx: int = data.get("sync_idx", 0)

    if idx >= len(orphans):
        await state.clear()
        text = "✅ همگام‌سازی تمام شد — دیگر کلاینت یتیمی باقی نمانده."
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [ikb("🔙 بازگشت به پنل‌ها", style=PRIMARY, callback_data="adm:panels")]])
        if edit:
            await target.message.edit_text(text, reply_markup=kb)
        else:
            await target.answer(text, reply_markup=kb)
        return

    c = orphans[idx]
    total_gb = round(c["total_gb_bytes"] / (1024 ** 3), 2) if c["total_gb_bytes"] else 0
    expire_txt = "بدون انقضا"
    if c["expiry_ms"]:
        expire_txt = jalali_or_iso(dt.datetime.fromtimestamp(c["expiry_ms"] / 1000, tz=dt.UTC))
    status_txt = "🟢 فعال" if c["enable"] else "🔴 غیرفعال"
    used_txt = human_bytes(c["up"] + c["down"])

    text = (
        f"🔁 <b>کلاینت یتیم {idx + 1}/{len(orphans)}</b>\n\n"
        f"📧 ایمیل/نام: {code_html(c['email'])}\n"
        f"🆔 UUID: {code_html(c['uuid'])}\n"
        f"📦 حجم کل: {total_gb or 'نامحدود'} گیگ\n"
        f"📶 مصرف‌شده: {used_txt}\n"
        f"📅 انقضا: {expire_txt}\n"
        f"وضعیت: {status_txt}\n\n"
        "این کلاینت توی دیتابیس بات نیست. می‌خوای به کدوم کاربر وصلش کنیم؟"
    )
    if edit:
        await target.message.edit_text(text, reply_markup=_sync_card_kb(), parse_mode="HTML")
    else:
        await target.answer(text, reply_markup=_sync_card_kb(), parse_mode="HTML")


@router.callback_query(F.data.startswith("syncpanel:"))
@_manage_only
async def adm_sync_panel_start(call: CallbackQuery, state: FSMContext):
    pid = int(call.data.split(":")[1])
    await state.clear()
    await call.answer("⏳ در حال دریافت لیست کلاینت‌ها از پنل...")
    await call.message.edit_text("⏳ در حال دریافت لیست کلاینت‌ها از پنل...\nممکن است چند ثانیه طول بکشد.")
    try:
        orphans = await provisioning.fetch_orphan_clients(pid)
    except Exception as ex:
        await call.message.edit_text(
            f"❌ خطا در ارتباط با پنل: {str(ex)[:200]}",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                ikb("🔙 بازگشت", style=PRIMARY, callback_data="adm:panels")]]))
        return
    if not orphans:
        await call.message.edit_text(
            "✅ همه‌ی کلاینت‌های این پنل توی دیتابیس بات موجودن — کلاینت یتیمی پیدا نشد.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                ikb("🔙 بازگشت به پنل‌ها", style=PRIMARY, callback_data="adm:panels")]]))
        return
    await state.update_data(sync_panel_id=pid, sync_orphans=orphans, sync_idx=0)
    await _sync_render(call, state)


@router.callback_query(F.data == "syncskip")
@_manage_only
async def adm_sync_skip(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.update_data(sync_idx=data.get("sync_idx", 0) + 1)
    await _sync_render(call, state)
    await call.answer()


@router.callback_query(F.data == "syncdone")
@_manage_only
async def adm_sync_done(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text(
        "همگام‌سازی متوقف شد. هر وقت خواستی می‌تونی دوباره از همین پنل شروع کنی.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            ikb("🔙 بازگشت به پنل‌ها", style=PRIMARY, callback_data="adm:panels")]]))
    await call.answer()


@router.callback_query(F.data == "syncassign:start")
@_manage_only
async def adm_sync_assign_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.sync_assign_user)
    await state.update_data(ui_msg_id=call.message.message_id)
    txt = (
        "👤 آیدی عددی، یوزرنیم یا بخشی از نام کاربر مقصد رو بفرست — اگه چند نفر "
        "منطبق باشن، لیستشون رو نشونت می‌دم که انتخاب کنی.\n"
        "نکته: اگر کاربر قبلاً ربات رو استارت نکرده، فقط با آیدی عددی می‌تونیم ثبتش کنیم."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        ikb("❌ انصراف", style=DANGER, callback_data="syncassign:cancel")]])
    try:
        await call.message.edit_text(txt, reply_markup=kb)
    except Exception:
        await call.message.answer(txt, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data == "syncassign:cancel")
@_manage_only
async def adm_sync_assign_cancel(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.set_state(None)
    await state.update_data(**data)
    await _sync_render(call, state)
    await call.answer()


@router.message(AdminStates.sync_assign_user)
@_manage_only
async def adm_sync_assign_do(message: Message, state: FSMContext):
    data = await state.get_data()
    orphans: list = data.get("sync_orphans") or []
    idx: int = data.get("sync_idx", 0)
    identifier = (message.text or "").strip()
    clean = identifier.lstrip("@")

    if idx >= len(orphans):
        await state.clear()
        await _advance(message, state, "این مرحله منقضی شده — دوباره Sync رو بزن.")
        return

    if clean.isdigit():
        tg_id = int(clean)
        repo.get_or_create_user_minimal(tg_id)
        await _sync_assign_complete(message, state, message.from_user.id, tg_id)
        return

    # جستجوی فازی: تطابق جزئی روی یوزرنیم و نام کامل (نه فقط تطابق دقیق)
    like = f"%{clean}%"
    with get_session() as s:
        matches = (s.query(User)
                   .filter((User.username.ilike(like)) | (User.full_name.ilike(like)))
                   .order_by(User.id.desc()).limit(20).all())
        found = [(u.tg_id, u.full_name or "—", u.username or "") for u in matches]

    if not found:
        await _advance(
            message, state,
            "❌ همچین کاربری پیدا نشد. یا آیدی عددی تلگرامش رو بفرست، یا مطمئن شو "
            "قبلاً ربات رو استارت کرده.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                ikb("❌ انصراف", style=DANGER, callback_data="syncassign:cancel")]]))
        return

    if len(found) == 1:
        await _sync_assign_complete(message, state, message.from_user.id, found[0][0])
        return

    rows = [[ikb(f"{name} (@{uname})" if uname else f"{name} — {tgid}",
               style=PRIMARY, callback_data=f"syncassignpick:{tgid}")]
            for (tgid, name, uname) in found]
    rows.append([ikb("❌ انصراف", style=DANGER, callback_data="syncassign:cancel")])
    await _advance(message, state, f"🔎 {len(found)} نتیجه یافت شد. یکی را انتخاب کنید:",
                   reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data.startswith("syncassignpick:"))
@_manage_only
async def adm_sync_assign_pick(call: CallbackQuery, state: FSMContext):
    tg_id = int(call.data.split(":", 1)[1])
    await call.answer()
    await _sync_assign_complete(call.message, state, call.from_user.id, tg_id)


async def _sync_assign_complete(target: Message, state: FSMContext,
                                admin_id: int, tg_id: int) -> None:
    """اتصال کلاینت یتیمِ فعلی (sync_idx) به tg_id — چه از تایپ مستقیم/فازی بیاد،
    چه از انتخاب دکمه‌ی لیست."""
    data = await state.get_data()
    orphans: list = data.get("sync_orphans") or []
    idx: int = data.get("sync_idx", 0)
    pid = data.get("sync_panel_id")

    if idx >= len(orphans):
        await state.clear()
        await target.answer("این مرحله منقضی شده — دوباره Sync رو بزن.")
        return

    c = orphans[idx]
    try:
        svc_id = await provisioning.import_orphan_client(pid, c, tg_id)
    except Exception as ex:
        await target.answer(f"❌ خطا در ثبت سرویس: {str(ex)[:200]}")
        return

    await state.set_state(None)
    await state.update_data(sync_idx=idx + 1)
    log_action(admin_id, "sync_import_client",
               f"panel={pid} svc={svc_id} tg_id={tg_id} email={c['email']}")
    await target.answer(f"✅ سرویس #{svc_id} برای کاربر <code>{tg_id}</code> ثبت شد.", parse_mode="HTML")
    await _sync_render(target, state, edit=False)


def _panel_wiz_cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb("❌ انصراف", style=DANGER, callback_data="panel:wizcancel")]])


async def _panel_show(src, state: FSMContext, text: str, **kwargs):
    """مرحله‌ی بعدیِ ویزارد پنل را نشان می‌دهد: اگر از دکمه (callback) باشد همون پیام
    ادیت می‌شود؛ اگر از تایپ ادمین باشد پیام قبلی حذف و پیام تازه فرستاده می‌شود —
    تا کل ویزارد همیشه یک پیام «زنده» بماند."""
    if isinstance(src, CallbackQuery):
        try:
            await src.message.edit_text(text, **kwargs)
            await state.update_data(ui_msg_id=src.message.message_id)
            return
        except Exception:
            await _advance(src.message, state, text, delete_user_msg=False, **kwargs)
    else:
        await _advance(src, state, text, **kwargs)


async def _panel_ask_name(target, state: FSMContext, edit_msg: bool = False):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    hint = (f"\n\n(فعلی: {cur.get('name')})\nبرای بدون تغییر بفرست: -") if edit else ""
    await state.update_data(step="name")
    txt = "🖥 نام دلخواه برای پنل را بفرستید." + hint
    if edit_msg:
        try:
            await target.edit_text(txt, reply_markup=_panel_wiz_cancel_kb())
            await state.update_data(ui_msg_id=target.message_id)
        except Exception:
            await _advance(target, state, txt, delete_user_msg=False,
                           reply_markup=_panel_wiz_cancel_kb())
    else:
        await _advance(target, state, txt, delete_user_msg=False,
                       reply_markup=_panel_wiz_cancel_kb())


async def _panel_ask_url(message: Message, state: FSMContext):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    hint = f"\n\n(فعلی: {cur.get('base_url')})\nبرای بدون تغییر بفرست: -" if edit else ""
    await state.update_data(step="url")
    await _panel_show(message, state,
                      "🌐 آدرس کامل پنل را بفرستید — مثل:\nhttps://1.2.3.4:2053" + hint,
                      reply_markup=_panel_wiz_cancel_kb())


async def _panel_ask_auth(message: Message, state: FSMContext):
    await state.update_data(step="auth")
    data = await state.get_data()
    rows = [
        [ikb("👤 یوزرنیم / پسورد", style=PRIMARY, callback_data="panel:auth:userpass")],
        [ikb("🔑 توکن API", style=PRIMARY, callback_data="panel:auth:token")],
    ]
    if data.get("mode") == "edit":
        rows.append([ikb("✅ بدون تغییر (همون قبلی)", style=SUCCESS, callback_data="panel:auth:keep")])
    rows.append([ikb("❌ انصراف", style=DANGER, callback_data="panel:wizcancel")])
    await _panel_show(message, state, "🔐 روش احراز هویت پنل را انتخاب کنید:",
                      reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


async def _panel_ask_username(src, state: FSMContext):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    hint = f"\n\n(فعلی: {cur.get('username') or '-'})\nبرای بدون تغییر بفرست: -" if edit else ""
    await state.update_data(step="username")
    txt = "👤 یوزرنیم پنل را بفرستید." + hint
    await _panel_show(src, state, txt, reply_markup=_panel_wiz_cancel_kb())


async def _panel_ask_password(message: Message, state: FSMContext):
    data = await state.get_data()
    edit = data.get("mode") == "edit"
    hint = "\n\nبرای بدون تغییر بفرست: -" if edit else ""
    await state.update_data(step="password")
    await _panel_show(message, state, "🔒 پسورد پنل را بفرستید." + hint,
                      reply_markup=_panel_wiz_cancel_kb())


async def _panel_ask_token(src, state: FSMContext):
    data = await state.get_data()
    edit = data.get("mode") == "edit"
    hint = "\n\nبرای بدون تغییر بفرست: -" if edit else ""
    await state.update_data(step="token")
    txt = "🔑 API Token پنل را بفرستید." + hint
    await _panel_show(src, state, txt, reply_markup=_panel_wiz_cancel_kb())


def _panel_inbound_select_kb(inbounds: list, selected: set) -> InlineKeyboardMarkup:
    """کیبورد چک‌لیستِ اینباندهای واقعیِ پنل — هر ردیف یک inbound با remark
    خودش، با تاگل روشن/خاموش (شبیه لیست inboundهای خودِ پنل 3x-ui)."""
    rows = []
    for ib in inbounds:
        ib_id = int(ib.get("id"))
        remark = (ib.get("remark") or "").strip() or f"inbound #{ib_id}"
        mark = "✅" if ib_id in selected else "⬜️"
        label = f"{mark} #{ib_id} — {remark}"
        rows.append([ikb(label, callback_data=f"panel:ibtoggle:{ib_id}")])
    rows.append([
        ikb("✅ انتخاب همه", callback_data="panel:ibselall"),
        ikb("⬜️ لغو همه", callback_data="panel:ibselnone"),
    ])
    rows.append([ikb("➡️ تایید و ادامه", style=SUCCESS, callback_data="panel:ibconfirm")])
    rows.append([ikb("❌ انصراف", style=DANGER, callback_data="panel:wizcancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _panel_ask_inbound(src, state: FSMContext):
    """به پنل با اطلاعات اتصالی که تا این‌جای ویزارد جمع شده وصل می‌شود، لیست
    واقعیِ inbound های آن را می‌گیرد و یک چک‌لیست تاگل‌دار نشان می‌دهد تا ادمین
    مشخص کند کدام‌ها «قابل‌فروش» باشند (یک مشتری روی همه‌ی inbound های
    انتخاب‌شده هم‌زمان کلاینت می‌گیرد — برای پنل‌هایی که یک inbound از کشور/نود
    دیگری هم به آن‌ها اضافه شده است). اگر اتصال ناموفق بود، حالت جایگزین
    (تایپ دستیِ آیدی‌ها با کاما) پیشنهاد می‌شود."""
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    url = data.get("url") or cur.get("base_url") or ""
    user = data.get("username") or ""
    pwd = data.get("password") or ""
    token = data.get("token") or ""
    if not token and not (user and pwd):
        # هنوز اطلاعات احراز هویت کامل نیست (نباید برسه اینجا معمولاً)
        await state.update_data(step="inbound_manual")
        await _panel_show(
            src, state,
            "⚠️ اطلاعات احراز هویت ناقص است.\n"
            "آیدی(های) inbound دلخواه را با کاما جدا کرده بفرستید (مثلاً 1 یا 1,3):",
            reply_markup=_panel_wiz_cancel_kb())
        return

    client = XUIClient(url, user, pwd, "", token, False)
    try:
        inbounds = await client.list_inbounds()
        ok = True
    except Exception:
        inbounds = []
        ok = False
    finally:
        await client.close()

    if not ok or not inbounds:
        await state.update_data(step="inbound_manual")
        cur_hint = f" (فعلی: {cur.get('inbound_id', 1)})" if edit else ""
        await _panel_show(
            src, state,
            "⚠️ اتصال به پنل برای گرفتن لیست inbound ها ناموفق بود.\n"
            "آیدی(های) inbound دلخواه را با کاما جدا کرده بفرستید (مثلاً 1 یا 1,3)"
            f"{cur_hint}:",
            reply_markup=_panel_wiz_cancel_kb())
        return

    # پیش‌انتخاب: در حالت ویرایش، همان inbound_id + extra_inbound_ids قبلی پنل
    if edit:
        preselect = {int(cur.get("inbound_id", 1))}
        for part in (cur.get("extra_inbound_ids") or "").split(","):
            part = part.strip()
            if part.isdigit():
                preselect.add(int(part))
    else:
        preselect = set()
    inbounds_min = [{"id": ib.get("id"), "remark": ib.get("remark")} for ib in inbounds]
    await state.update_data(step="inbound_select", ib_options=inbounds_min,
                            ib_selected=sorted(preselect))
    txt = ("🧩 اینباندهای این پنل که می‌خواهی برای فروش قابل‌استفاده باشند را "
           "انتخاب کن (لمس کن تا روشن/خاموش شود).\n"
           "اگر پنل فقط یک inbound دارد، همان را تیک بزن و «تایید و ادامه» را بزن.")
    await _panel_show(src, state, txt,
                      reply_markup=_panel_inbound_select_kb(inbounds, preselect))


async def _panel_ask_capacity(message: Message, state: FSMContext):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    hint = f" (فعلی: {cur.get('capacity', 1000)})" if edit else " (پیش‌فرض: 1000)"
    await state.update_data(step="capacity")
    await _panel_show(message, state, f"📊 حداکثر ظرفیت کاربر را بفرستید{hint}.\nبرای همین مقدار بفرست: -",
                      reply_markup=_panel_wiz_cancel_kb())


async def _panel_ask_sni(message: Message, state: FSMContext):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    hint = f" (فعلی: {cur.get('sni') or '—'})" if edit else " (اختیاری)"
    await state.update_data(step="sni")
    await _panel_show(message, state, f"🌍 SNI را بفرستید{hint}.\nاگر لازم نداری/تغییری نیست بفرست: -",
                      reply_markup=_panel_wiz_cancel_kb())


async def _panel_ask_verify_ssl(message: Message, state: FSMContext):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    cur_val = "بله" if cur.get("verify_ssl") else "خیر"
    hint = f" (فعلی: {cur_val})" if edit else " (پیش‌فرض: خیر)"
    await state.update_data(step="verify_ssl")
    await _panel_show(
        message, state,
        f"🔒 آیا گواهی SSL این پنل معتبر است؟{hint}\n"
        "اگر پنل روی دامنه‌ی واقعی با گواهی معتبر است «بله» بفرستید (بررسی SSL فعال شود).\n"
        "اگر گواهی self-signed دارد «خیر» بفرستید.\n"
        "برای بدون تغییر بفرستید: -",
        reply_markup=_panel_wiz_cancel_kb())


async def _panel_ask_is_cf(message: Message, state: FSMContext):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    cur_val = "بله" if cur.get("is_cf") else "خیر"
    hint = f" (فعلی: {cur_val})" if edit else " (پیش‌فرض: خیر)"
    await state.update_data(step="is_cf")
    await _panel_show(
        message, state,
        f"☁️ آیا اینباند انتخابی این پنل پشت کلادفلر (یا CDN/پروکسی مشابه) است؟{hint}\n"
        "اگر بله، بعداً از لیست پنل‌ها می‌توانید آی‌پی‌های تمیز این پنل را ثبت کنید تا "
        "به‌جای دامنه، در کانفیگ تحویلی به مشتری از آی‌پی مستقیم استفاده شود.\n"
        "«بله» یا «خیر» بفرستید. برای بدون تغییر بفرستید: -",
        reply_markup=_panel_wiz_cancel_kb())


async def _panel_ask_price_per_gb(message: Message, state: FSMContext):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    hint = f" (فعلی: {cur.get('price_per_gb', 0)})" if edit else " (پیش‌فرض: 0 = غیرفعال)"
    await state.update_data(step="price_per_gb")
    await _panel_show(
        message, state,
        f"💰 قیمت هر گیگ (تومان) را برای فروش حجمی بفرستید{hint}.\n"
        "برای غیرفعال کردن فروش حجمی این پنل، 0 بفرستید.\n"
        "برای بدون تغییر: -",
        reply_markup=_panel_wiz_cancel_kb())


async def _panel_ask_min_gb(message: Message, state: FSMContext):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    hint = f" (فعلی: {cur.get('min_gb', 1)})" if edit else " (پیش‌فرض: 1)"
    await state.update_data(step="min_gb")
    await _panel_show(
        message, state,
        f"📦 حداقل گیگ قابل خرید در فروش حجمی را بفرستید{hint}.\n"
        "برای بدون تغییر: -",
        reply_markup=_panel_wiz_cancel_kb())


async def _panel_finalize(message: Message, state: FSMContext):
    data = await state.get_data()
    mode = data.get("mode")
    name = data.get("name")
    url = data.get("url")
    user = data.get("username") or ""
    pwd = data.get("password") or ""
    token = data.get("token") or ""
    inbound = data.get("inbound_id", 1)
    extra_inbound_ids = data.get("extra_inbound_ids", "") or ""
    capacity = data.get("capacity", 1000)
    sni = data.get("sni") or ""
    verify_ssl = bool(data.get("verify_ssl", True))
    is_cf = bool(data.get("is_cf", False))
    price_per_gb = float(data.get("price_per_gb", 0) or 0)
    min_gb = int(data.get("min_gb", 1) or 1)
    if not token and not (user and pwd):
        await state.clear()
        await _advance(message, state,
                       "باید یا یوزرنیم/پسورد، یا توکن API داشته باشید. دوباره از «🖥 مدیریت پنل‌ها» تلاش کنید.")
        return
    client = XUIClient(url, user, pwd, sni, token, verify_ssl)
    err_msg = ""
    try:
        await client.list_inbounds()
        ok = True
    except Exception as e:
        ok = False
        err_msg = str(e)
    finally:
        await client.close()
    if mode == "edit":
        pid = data.get("panel_id")
        with get_session() as s:
            p = s.query(Panel).filter_by(id=pid).first()
            if not p:
                await state.clear()
                await _advance(message, state, "پنل یافت نشد.")
                return
            p.name, p.base_url = name, url
            p.username, p.password = user, pwd
            p.inbound_id, p.capacity = inbound, capacity
            p.extra_inbound_ids = extra_inbound_ids
            p.sni, p.token, p.is_active = sni, token, ok
            p.verify_ssl = verify_ssl
            p.is_cf = is_cf
            p.price_per_gb = price_per_gb
            p.min_gb = min_gb
        verb, log_kind, log_target = "ویرایش شد", "edit_panel", str(pid)
    else:
        with get_session() as s:
            s.add(Panel(name=name, base_url=url, username=user, password=pwd, token=token,
                        inbound_id=inbound, extra_inbound_ids=extra_inbound_ids,
                        capacity=capacity, sni=sni, is_active=ok,
                        verify_ssl=verify_ssl, is_cf=is_cf,
                        price_per_gb=price_per_gb, min_gb=min_gb))
        verb, log_kind, log_target = "افزوده شد", "add_panel", name
    if ok:
        await _advance(message, state, f"✅ پنل {verb} و اتصال موفق بود.")
    else:
        await _advance(message, state, f"⚠️ پنل {verb} اما اتصال ناموفق بود.\nخطا:\n{err_msg}", parse_mode=None)
    await state.clear()
    log_action(message.from_user.id, log_kind, log_target)


@router.callback_query(F.data == "panel:addstart")
@_manage_only
async def panel_add_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.wiz_panel)
    await state.update_data(mode="add")
    await _panel_ask_name(call.message, state, edit_msg=True)
    await call.answer()


@router.callback_query(F.data.startswith("editpanel:"))
@_manage_only
async def edit_panel_start(call: CallbackQuery, state: FSMContext):
    pid = int(call.data.split(":")[1])
    with get_session() as s:
        p = s.query(Panel).filter_by(id=pid).first()
        if not p:
            await call.answer("یافت نشد", show_alert=True)
            return
        cur = {"name": p.name, "base_url": p.base_url, "username": p.username,
               "password": p.password, "token": p.token, "inbound_id": p.inbound_id,
               "extra_inbound_ids": getattr(p, "extra_inbound_ids", "") or "",
               "capacity": p.capacity, "sni": p.sni,
               "verify_ssl": bool(getattr(p, "verify_ssl", False)),
               "is_cf": bool(getattr(p, "is_cf", False)),
               "price_per_gb": float(getattr(p, "price_per_gb", 0) or 0),
               "min_gb": int(getattr(p, "min_gb", 1) or 1)}
    await state.set_state(AdminStates.wiz_panel)
    await state.update_data(
        mode="edit", panel_id=pid, cur=cur,
        username=cur["username"] or "", password=cur["password"] or "",
        token=cur["token"] or "", inbound_id=cur["inbound_id"],
        extra_inbound_ids=cur["extra_inbound_ids"],
        capacity=cur["capacity"], sni=cur["sni"] or "",
        verify_ssl=cur["verify_ssl"], is_cf=cur["is_cf"],
        price_per_gb=cur.get("price_per_gb", 0),
        min_gb=cur.get("min_gb", 1))
    await _panel_ask_name(call.message, state, edit_msg=True)
    await call.answer()


@router.callback_query(F.data == "panel:wizcancel")
@_manage_only
async def panel_wiz_cancel(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.answer("لغو شد")
    await adm_panels(call, state)


@router.callback_query(F.data.in_({"panel:auth:userpass", "panel:auth:token", "panel:auth:keep"}),
                       AdminStates.wiz_panel)
@_manage_only
async def panel_auth_choice(call: CallbackQuery, state: FSMContext):
    choice = call.data.split(":")[2]
    await call.answer()
    if choice == "userpass":
        await state.update_data(auth_mode="userpass", token="")
        await _panel_ask_username(call, state)
    elif choice == "token":
        await state.update_data(auth_mode="token", username="", password="")
        await _panel_ask_token(call, state)
    else:  # keep — مقادیر فعلی همان‌طور که در state از قبل ست شده، دست‌نخورده می‌مانند
        await _panel_ask_inbound(call, state)


@router.callback_query(F.data.startswith("panel:ibtoggle:"), AdminStates.wiz_panel)
@_manage_only
async def panel_ib_toggle(call: CallbackQuery, state: FSMContext):
    ib_id = int(call.data.split(":")[2])
    data = await state.get_data()
    options = data.get("ib_options") or []
    selected = set(data.get("ib_selected") or [])
    if ib_id in selected:
        selected.discard(ib_id)
    else:
        selected.add(ib_id)
    await state.update_data(ib_selected=sorted(selected))
    await call.answer()
    try:
        await call.message.edit_reply_markup(
            reply_markup=_panel_inbound_select_kb(options, selected))
    except Exception:
        pass


@router.callback_query(F.data == "panel:ibselall", AdminStates.wiz_panel)
@_manage_only
async def panel_ib_select_all(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    options = data.get("ib_options") or []
    selected = {int(ib.get("id")) for ib in options}
    await state.update_data(ib_selected=sorted(selected))
    await call.answer("همه انتخاب شدند")
    try:
        await call.message.edit_reply_markup(
            reply_markup=_panel_inbound_select_kb(options, selected))
    except Exception:
        pass


@router.callback_query(F.data == "panel:ibselnone", AdminStates.wiz_panel)
@_manage_only
async def panel_ib_select_none(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    options = data.get("ib_options") or []
    await state.update_data(ib_selected=[])
    await call.answer("لغو شد")
    try:
        await call.message.edit_reply_markup(
            reply_markup=_panel_inbound_select_kb(options, set()))
    except Exception:
        pass


@router.callback_query(F.data == "panel:ibconfirm", AdminStates.wiz_panel)
@_manage_only
async def panel_ib_confirm(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    selected = sorted(set(data.get("ib_selected") or []))
    if not selected:
        await call.answer("حداقل یک inbound انتخاب کن", show_alert=True)
        return
    primary = selected[0]
    extras = [i for i in selected[1:]]
    await state.update_data(
        inbound_id=primary,
        extra_inbound_ids=",".join(str(i) for i in extras),
    )
    await call.answer()
    await _panel_ask_capacity(call, state)


@router.message(AdminStates.wiz_panel)
@_manage_only
async def panel_wiz_step(message: Message, state: FSMContext):
    if not _require_text(message):
        await _advance(message, state,
                       "⚠️ این مرحله ورودی متنی می‌خواهد؛ متن را بفرستید.",
                       reply_markup=_panel_wiz_cancel_kb())
        return
    data = await state.get_data()
    step = data.get("step")
    mode = data.get("mode")
    cur = data.get("cur", {})
    text = (message.text or "").strip()
    keep = mode == "edit" and text == "-"

    if step == "name":
        if keep:
            val = cur.get("name")
        elif not text:
            await _advance(message, state, "نام نمی‌تواند خالی باشد. دوباره بفرستید:", reply_markup=_panel_wiz_cancel_kb())
            return
        else:
            val = text
        await state.update_data(name=val)
        await _panel_ask_url(message, state)

    elif step == "url":
        if keep:
            val = cur.get("base_url")
        elif not text.startswith("http"):
            await _advance(message, state, "آدرس باید با http یا https شروع شود. دوباره بفرستید:", reply_markup=_panel_wiz_cancel_kb())
            return
        else:
            val = text
        await state.update_data(url=val)
        await _panel_ask_auth(message, state)

    elif step == "username":
        if keep:
            val = cur.get("username") or ""
        elif not text or text == "-":
            await _advance(message, state, "یوزرنیم نمی‌تواند خالی باشد. دوباره بفرستید:", reply_markup=_panel_wiz_cancel_kb())
            return
        else:
            val = text
        await state.update_data(username=val)
        await _panel_ask_password(message, state)

    elif step == "password":
        if keep:
            val = cur.get("password") or ""
        elif not text or text == "-":
            await _advance(message, state, "پسورد نمی‌تواند خالی باشد. دوباره بفرستید:", reply_markup=_panel_wiz_cancel_kb())
            return
        else:
            val = text
        await state.update_data(password=val)
        await _panel_ask_inbound(message, state)

    elif step == "token":
        if keep:
            val = cur.get("token") or ""
        elif not text or text == "-":
            await _advance(message, state, "توکن نمی‌تواند خالی باشد. دوباره بفرستید:", reply_markup=_panel_wiz_cancel_kb())
            return
        else:
            val = text
        await state.update_data(token=val)
        await _panel_ask_inbound(message, state)

    elif step == "inbound_manual":
        # حالت جایگزین (دستی) وقتی اتصال زنده به پنل برای گرفتن لیست inbound
        # ممکن نبود — ادمین خودش آیدی(های) inbound را با کاما جدا می‌فرستد.
        if keep:
            ids = [int(cur.get("inbound_id", 1))]
            for part in (cur.get("extra_inbound_ids") or "").split(","):
                part = part.strip()
                if part.isdigit():
                    ids.append(int(part))
        else:
            raw_parts = [p.strip() for p in text.split(",") if p.strip()]
            if not raw_parts or not all(p.isdigit() for p in raw_parts):
                await _advance(message, state,
                               "لطفاً آیدی(های) inbound را فقط با عدد و کاما بفرستید (مثلاً 1,3):",
                               reply_markup=_panel_wiz_cancel_kb())
                return
            ids = [int(p) for p in raw_parts]
        seen = []
        for i in ids:
            if i not in seen:
                seen.append(i)
        primary, extras = seen[0], seen[1:]
        await state.update_data(inbound_id=primary,
                                extra_inbound_ids=",".join(str(i) for i in extras))
        await _panel_ask_capacity(message, state)

    elif step == "capacity":
        if keep:
            val = cur.get("capacity", 1000)
        elif parse_int_in_range(text, min_value=1, max_value=1_000_000) is not None:
            val = int(text)
        else:
            await _advance(message, state, "لطفاً یک عدد صحیح مثبت (حداکثر ۱٬۰۰۰٬۰۰۰) بفرستید:", reply_markup=_panel_wiz_cancel_kb())
            return
        await state.update_data(capacity=val)
        await _panel_ask_sni(message, state)

    elif step == "sni":
        if keep:
            val = cur.get("sni") or ""
        elif text == "-":
            val = ""
        else:
            val = text
        await state.update_data(sni=val)
        await _panel_ask_verify_ssl(message, state)

    elif step == "verify_ssl":
        if text == "-":
            val = bool(cur.get("verify_ssl", True)) if mode == "edit" else True
        else:
            val = text.strip().lower() in ("بله", "اره", "آره", "yes", "y", "true", "1", "on")
        await state.update_data(verify_ssl=val)
        await _panel_ask_is_cf(message, state)

    elif step == "is_cf":
        if text == "-":
            val = bool(cur.get("is_cf", False)) if mode == "edit" else False
        else:
            val = text.strip().lower() in ("بله", "اره", "آره", "yes", "y", "true", "1", "on")
        await state.update_data(is_cf=val)
        await _panel_ask_price_per_gb(message, state)

    elif step == "price_per_gb":
        if keep:
            val = float(cur.get("price_per_gb", 0) or 0)
            if not is_finite_number(val) or val < 0:
                val = 0.0
        else:
            # قیمت منفی/NaN/inf یعنی فروش رایگان یا چاپ پول؛ رد می‌شود.
            val = parse_amount(text, min_value=0, max_value=MAX_PRICE_PER_GB)
            if val is None:
                await _advance(message, state, "لطفاً فقط عدد قیمت معتبر (تومان، صفر یا مثبت) را بفرستید:", reply_markup=_panel_wiz_cancel_kb())
                return
        await state.update_data(price_per_gb=val)
        await _panel_ask_min_gb(message, state)

    elif step == "min_gb":
        if keep:
            val = int(cur.get("min_gb", 1) or 1)
        elif parse_int_in_range(text, min_value=1, max_value=100_000) is not None:
            val = int(text)
        else:
            await _advance(message, state, "لطفاً یک عدد صحیح مثبت بفرستید (حداقل 1):", reply_markup=_panel_wiz_cancel_kb())
            return
        await state.update_data(min_gb=val)
        await _panel_finalize(message, state)


# ============ مدیریت پلن‌ها (ویزارد قدم‌به‌قدم) ============
def _plan_list_kb(info) -> InlineKeyboardMarkup:
    rows = [[ikb(f"✏️ ویرایش #{i}", style=PRIMARY, callback_data=f"editplan:{i}"),
             ikb(f"🗑 حذف #{i}", style=DANGER, callback_data=f"delplan:{i}")]
            for (i, *_rest) in info]
    rows.append([ikb("➕ افزودن پلن جدید", style=SUCCESS, callback_data="plnwiz:add")])
    rows.append([ikb("🔙 بازگشت", style=PRIMARY, callback_data="adm:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "adm:plans")
@_manage_only
async def adm_plans(call: CallbackQuery, state: FSMContext):
    await state.clear()
    with get_session() as s:
        info = [(p.id, p.title, p.category, p.price) for p in s.query(Plan).all()]
        plist = ", ".join(f"#{p.id}:{p.name}" for p in s.query(Panel).all())
    lst = "\n".join(f"#{i} {ti} | {cat} | {format_toman(pr)}ت"
                    for (i, ti, cat, pr) in info)
    await call.message.edit_text(
        "📦 پلن‌های فعلی:\n" + (lst or "—") + f"\n\nپنل‌های موجود: {plist or '—'}",
        reply_markup=_plan_list_kb(info))
    await call.answer()


def _plan_wiz_cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb("❌ انصراف", style=DANGER, callback_data="plnwiz:cancel")]])


async def _plan_show(src, state: FSMContext, text: str, **kwargs):
    """مرحله‌ی بعدیِ ویزارد پلن را نشان می‌دهد (همون الگوی _panel_show):
    از دکمه باشد ادیت درجا، از تایپ باشد پیام قبلی حذف و جدید ارسال می‌شود."""
    if isinstance(src, CallbackQuery):
        try:
            await src.message.edit_text(text, **kwargs)
            await state.update_data(ui_msg_id=src.message.message_id)
            return
        except Exception:
            await _advance(src.message, state, text, delete_user_msg=False, **kwargs)
    else:
        await _advance(src, state, text, **kwargs)


async def _plan_ask_title(target, state: FSMContext, edit_msg: bool = False):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    hint = f"\n\n(فعلی: {cur.get('title')})\nبرای بدون تغییر بفرست: -" if edit else ""
    await state.update_data(step="title")
    txt = "📦 عنوان پلن را بفرستید." + hint
    if edit_msg:
        try:
            await target.edit_text(txt, reply_markup=_plan_wiz_cancel_kb())
            await state.update_data(ui_msg_id=target.message_id)
        except Exception:
            await _advance(target, state, txt, delete_user_msg=False,
                           reply_markup=_plan_wiz_cancel_kb())
    else:
        await _advance(target, state, txt, delete_user_msg=False,
                       reply_markup=_plan_wiz_cancel_kb())


async def _plan_ask_category(message: Message, state: FSMContext):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    hint = (f"\n\n(فعلی: {cur.get('category')})\nبرای بدون تغییر بفرست: -" if edit
            else "\n(مثلاً: عمومی)")
    await state.update_data(step="category")
    await _plan_show(message, state, "🗂 دسته‌بندی پلن را بفرستید." + hint,
                     reply_markup=_plan_wiz_cancel_kb())


async def _plan_ask_type(message: Message, state: FSMContext):
    await state.update_data(step="type")
    rows = [
        [ikb("📦 حجمی (volume)", style=PRIMARY, callback_data="plantype:volume")],
        [ikb("⏳ زمانی (time)", style=PRIMARY, callback_data="plantype:time")],
        [ikb("♾ نامحدود (unlimited)", style=PRIMARY, callback_data="plantype:unlimited")],
        [ikb("❌ انصراف", style=DANGER, callback_data="plnwiz:cancel")],
    ]
    await _plan_show(message, state, "🏷 نوع پلن را انتخاب کنید:",
                     reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


async def _plan_ask_gb(src, state: FSMContext):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    hint = f" (فعلی: {cur.get('gb')})\nبرای بدون تغییر بفرست: -" if edit else ""
    await state.update_data(step="gb")
    txt = f"📶 حجم به گیگابایت را بفرستید{hint}.\n0 = بدون محدودیت حجم"
    await _plan_show(src, state, txt, reply_markup=_plan_wiz_cancel_kb())


async def _plan_ask_days(message: Message, state: FSMContext):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    hint = f" (فعلی: {cur.get('days')})\nبرای بدون تغییر بفرست: -" if edit else ""
    await state.update_data(step="days")
    await _plan_show(message, state, f"📅 مدت به روز را بفرستید{hint}.\n0 = بدون محدودیت زمانی",
                     reply_markup=_plan_wiz_cancel_kb())


async def _plan_ask_price(message: Message, state: FSMContext):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    hint = (f" (فعلی: {format_toman(cur.get('price', 0))} تومان)\nبرای بدون تغییر بفرست: -"
            if edit else "")
    await state.update_data(step="price")
    await _plan_show(message, state, f"💰 قیمت به تومان را بفرستید{hint}.",
                     reply_markup=_plan_wiz_cancel_kb())


async def _plan_ask_desc(message: Message, state: FSMContext):
    data = await state.get_data()
    cur = data.get("cur", {})
    edit = data.get("mode") == "edit"
    hint = (f" (فعلی: {cur.get('description') or '—'})" if edit else " (اختیاری)")
    await state.update_data(step="desc")
    await _plan_show(message, state, f"📝 توضیحات پلن را بفرستید{hint}.\nاگر لازم نداری/تغییری نیست بفرست: -",
                     reply_markup=_plan_wiz_cancel_kb())


def _plan_panels_kb(selected, panels) -> InlineKeyboardMarkup:
    selected = set(selected)
    rows = []
    for pid, name in panels:
        mark = "✅" if pid in selected else "⬜️"
        rows.append([ikb(f"{mark} {name}", style=PRIMARY, callback_data=f"planpanel:toggle:{pid}")])
    if not panels:
        rows.append([ikb("(هیچ پنلی ثبت نشده)", style=PRIMARY, callback_data="planpanel:none")])
    rows.append([ikb("✔️ تایید و ذخیره", style=SUCCESS, callback_data="planpanel:done")])
    rows.append([ikb("❌ انصراف", style=DANGER, callback_data="plnwiz:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _plan_ask_panels(message: Message, state: FSMContext):
    with get_session() as s:
        panels = [(p.id, p.name) for p in s.query(Panel).all()]
    data = await state.get_data()
    selected = data.get("selected_panels") or []
    await state.update_data(step="panels", panel_choices=panels, selected_panels=selected)
    await _plan_show(
        message, state,
        "🖥 پنل‌هایی که این پلن روی آن‌ها فعال باشد را انتخاب کنید (با لمس، تیک می‌خورد):",
        reply_markup=_plan_panels_kb(selected, panels))


async def _plan_finalize(message: Message, state: FSMContext):
    data = await state.get_data()
    mode = data.get("mode")
    title = data.get("title")
    category = data.get("category") or "عمومی"
    plan_type = data.get("plan_type") or "volume"
    gb = data.get("gb", 0)
    days = data.get("days", 0)
    price = data.get("price", 0)
    desc = data.get("description", "")
    selected = data.get("selected_panels") or []
    try:
        with get_session() as s:
            if mode == "edit":
                plan = s.query(Plan).filter_by(id=data.get("plan_id")).first()
                if not plan:
                    await state.clear()
                    await _advance(message, state, "پلن یافت نشد.")
                    return
            else:
                plan = Plan()
                s.add(plan)
            plan.title = title
            plan.category = category
            plan.plan_type = plan_type
            plan.gb = int(gb or 0)
            plan.days = int(days or 0)
            plan.price = float(price or 0)
            plan.description = desc
            s.flush()
            s.query(PlanPanel).filter_by(plan_id=plan.id).delete()
            for pid in selected:
                s.add(PlanPanel(plan_id=plan.id, panel_id=int(pid)))
        verb = "ویرایش شد" if mode == "edit" else "افزوده شد"
        await _advance(message, state, f"✅ پلن {verb}.")
        log_action(message.from_user.id, "edit_plan" if mode == "edit" else "add_plan", title)
    except Exception as e:
        await _advance(message, state, f"❌ خطا: {e}", parse_mode=None)
    await state.clear()


@router.callback_query(F.data == "plnwiz:add")
@_manage_only
async def plan_add_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.wiz_plan)
    await state.update_data(mode="add")
    await _plan_ask_title(call.message, state, edit_msg=True)
    await call.answer()


@router.callback_query(F.data.startswith("editplan:"))
@_manage_only
async def edit_plan_start(call: CallbackQuery, state: FSMContext):
    pid = int(call.data.split(":")[1])
    with get_session() as s:
        p = s.query(Plan).filter_by(id=pid).first()
        if not p:
            await call.answer("یافت نشد", show_alert=True)
            return
        cur = {"title": p.title, "category": p.category, "plan_type": p.plan_type,
               "gb": p.gb, "days": p.days, "price": p.price, "description": p.description}
        panel_ids = [pp.panel_id for pp in p.panels]
    await state.set_state(AdminStates.wiz_plan)
    await state.update_data(
        mode="edit", plan_id=pid, cur=cur, selected_panels=panel_ids,
        category=cur["category"], plan_type=cur["plan_type"],
        gb=cur["gb"], days=cur["days"], price=cur["price"],
        description=cur["description"] or "")
    await _plan_ask_title(call.message, state, edit_msg=True)
    await call.answer()


@router.callback_query(F.data == "plnwiz:cancel")
@_manage_only
async def plan_wiz_cancel(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.answer("لغو شد")
    await adm_plans(call, state)


@router.callback_query(F.data.startswith("plantype:"), AdminStates.wiz_plan)
@_manage_only
async def plan_type_choice(call: CallbackQuery, state: FSMContext):
    plan_type = call.data.split(":")[1]
    await state.update_data(plan_type=plan_type)
    await call.answer()
    await _plan_ask_gb(call, state)


@router.message(AdminStates.wiz_plan)
@_manage_only
async def plan_wiz_step(message: Message, state: FSMContext):
    if not _require_text(message):
        await _advance(message, state,
                       "⚠️ این مرحله ورودی متنی می‌خواهد؛ متن را بفرستید.",
                       reply_markup=_plan_wiz_cancel_kb())
        return
    data = await state.get_data()
    step = data.get("step")
    mode = data.get("mode")
    cur = data.get("cur", {})
    text = (message.text or "").strip()
    keep = mode == "edit" and text == "-"

    if step == "title":
        if keep:
            val = cur.get("title")
        elif not text or len(text) > 128:
            await _advance(message, state, "عنوان نمی‌تواند خالی یا بلندتر از ۱۲۸ کاراکتر باشد. دوباره بفرستید:", reply_markup=_plan_wiz_cancel_kb())
            return
        else:
            val = text
        await state.update_data(title=val)
        await _plan_ask_category(message, state)

    elif step == "category":
        if keep:
            val = cur.get("category")
        elif len(text) > 64:
            await _advance(message, state, "نام دسته‌بندی حداکثر ۶۴ کاراکتر است. دوباره بفرستید:", reply_markup=_plan_wiz_cancel_kb())
            return
        else:
            val = text
        await state.update_data(category=val)
        await _plan_ask_type(message, state)

    elif step == "gb":
        if keep:
            val = cur.get("gb", 0)
        elif parse_int_in_range(text, min_value=0, max_value=100_000) is not None:
            val = int(text)
        else:
            await _advance(message, state, "لطفاً یک عدد معتبر بفرستید (0 = نامحدود):", reply_markup=_plan_wiz_cancel_kb())
            return
        await state.update_data(gb=val)
        await _plan_ask_days(message, state)

    elif step == "days":
        if keep:
            val = cur.get("days", 0)
        elif parse_int_in_range(text, min_value=0, max_value=3650) is not None:
            val = int(text)
        else:
            await _advance(message, state, "لطفاً یک عدد معتبر بفرستید (0 = نامحدود، حداکثر ۳۶۵۰):", reply_markup=_plan_wiz_cancel_kb())
            return
        await state.update_data(days=val)
        await _plan_ask_price(message, state)

    elif step == "price":
        if keep:
            val = cur.get("price", 0)
            if not is_finite_number(val) or float(val) < 0:
                await _advance(message, state, "قیمت فعلی نامعتبر است؛ قیمت معتبر (صفر یا مثبت) بفرستید:", reply_markup=_plan_wiz_cancel_kb())
                return
        else:
            # قیمت منفی/NaN/inf یعنی کسر منفی = چاپ پول؛ رد می‌شود.
            val = parse_amount(text, min_value=0, max_value=MAX_PLAN_PRICE)
            if val is None:
                await _advance(message, state, "لطفاً فقط عدد قیمت معتبر (تومان، صفر یا مثبت) را بفرستید:", reply_markup=_plan_wiz_cancel_kb())
                return
        await state.update_data(price=val)
        await _plan_ask_desc(message, state)

    elif step == "desc":
        if keep:
            val = cur.get("description") or ""
        elif text == "-":
            val = ""
        else:
            val = text
        await state.update_data(description=val)
        await _plan_ask_panels(message, state)


@router.callback_query(F.data.startswith("planpanel:toggle:"), AdminStates.wiz_plan)
@_manage_only
async def plan_panel_toggle(call: CallbackQuery, state: FSMContext):
    pid = int(call.data.split(":")[2])
    data = await state.get_data()
    selected = set(data.get("selected_panels") or [])
    panels = data.get("panel_choices") or []
    if pid in selected:
        selected.discard(pid)
    else:
        selected.add(pid)
    await state.update_data(selected_panels=list(selected))
    await call.message.edit_reply_markup(reply_markup=_plan_panels_kb(selected, panels))
    await call.answer()


@router.callback_query(F.data == "planpanel:none", AdminStates.wiz_plan)
@_manage_only
async def plan_panel_none(call: CallbackQuery):
    await call.answer("ابتدا از «🖥 مدیریت پنل‌ها» یک پنل اضافه کنید.", show_alert=True)


@router.callback_query(F.data == "planpanel:done", AdminStates.wiz_plan)
@_manage_only
async def plan_panel_done(call: CallbackQuery, state: FSMContext):
    await call.answer()
    await _plan_finalize(call.message, state)


# ============ ویرایش متن‌های ربات ============
@router.message(Command("settext"))
@_manage_only
async def set_bot_text(message: Message):
    """/settext <کلید> <fa|en> <متن جدید> — بازنویسی هر متن ربات از روی پنل مدیریت.
    مثال: /settext start fa 👋 سلام {name} عزیز! ...
    برای دیدن لیست کلیدها به فایل‌های app/locales/fa.json و en.json نگاه کنید."""
    parts = (message.text or "").split(maxsplit=3)
    if len(parts) < 4 or parts[2] not in ("fa", "en"):
        await message.answer(
            "فرمت: /settext «کلید» «fa یا en» «متن»\n"
            "مثال: /settext support_prompt fa پیام خود را بنویسید:")
        return
    key, lang, value = parts[1], parts[2], parts[3]
    with get_session() as s:
        row = s.query(BotText).filter_by(key=key, lang=lang).first()
        if row:
            row.value = value
        else:
            s.add(BotText(key=key, lang=lang, value=value))
    await message.answer(f"✅ متن «{key}» ({lang}) به‌روزرسانی شد.")
    log_action(message.from_user.id, "set_text", f"{key}:{lang}")


# ============ ویرایش متن‌های ربات از داخل پنل مدیریت (بدون نیاز به دستور) ============
TEXTS_PAGE_SIZE = 8


def _texts_page_kb(page: int) -> InlineKeyboardMarkup:
    keys = list_keys()
    start = page * TEXTS_PAGE_SIZE
    chunk = keys[start:start + TEXTS_PAGE_SIZE]
    rows = [[ikb(f"📝 {key_label(k)}", style=PRIMARY, callback_data=f"edittext:{k}:{page}")]
            for k in chunk]
    nav = []
    if page > 0:
        nav.append(ikb("◀️ قبلی", style=PRIMARY, callback_data=f"adm:texts:{page - 1}"))
    if start + TEXTS_PAGE_SIZE < len(keys):
        nav.append(ikb("بعدی ▶️", style=PRIMARY, callback_data=f"adm:texts:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([ikb("🔙 بازگشت به پنل مدیریت", style=PRIMARY, callback_data="adm:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "adm:texts")
@router.callback_query(F.data.startswith("adm:texts:"))
@_manage_only
async def adm_texts(call: CallbackQuery, state: FSMContext):
    await state.clear()
    page = 0
    if call.data.count(":") >= 2:
        try:
            page = int(call.data.split(":")[2])
        except ValueError:
            page = 0
    keys = list_keys()
    total_pages = max(1, -(-len(keys) // TEXTS_PAGE_SIZE))  # سقف تقسیم
    await call.message.edit_text(
        f"📝 ویرایش متن‌های ربات (صفحه {page + 1} از {total_pages})\n\n"
        "روی یک کلید بزنید تا متن فارسی/انگلیسی فعلی‌اش را ببینید و در صورت "
        "نیاز عوض کنید — مثلاً اگر فکر می‌کنید متنی جالب نیست.",
        reply_markup=_texts_page_kb(page))
    await call.answer()


@router.callback_query(F.data.startswith("edittext:"))
@_manage_only
async def edittext_show(call: CallbackQuery, state: FSMContext):
    _, key, page = call.data.split(":")
    fa_val, en_val = t(key, "fa"), t(key, "en")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("🇮🇷 ویرایش فارسی", style=PRIMARY, callback_data=f"edittextlang:{key}:fa:{page}")],
        [ikb("🇬🇧 ویرایش انگلیسی", style=PRIMARY, callback_data=f"edittextlang:{key}:en:{page}")],
        [ikb("🔙 بازگشت به لیست", style=PRIMARY, callback_data=f"adm:texts:{page}")],
    ])
    await call.message.edit_text(
        f"📝 {key_label(key)}\n(شناسه: {key})\n\n"
        f"🇮🇷 فارسی فعلی:\n{fa_val}\n\n"
        f"🇬🇧 English (current):\n{en_val}",
        parse_mode=None, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("edittextlang:"))
@_manage_only
async def edittextlang_start(call: CallbackQuery, state: FSMContext):
    _, key, lang, page = call.data.split(":")
    cur = t(key, lang)
    await state.set_state(AdminStates.edit_text)
    await state.update_data(text_key=key, text_lang=lang, text_page=page,
                            ui_msg_id=call.message.message_id)
    label = "فارسی" if lang == "fa" else "English"
    await call.message.edit_text(
        f"✏️ ویرایش «{key_label(key)}» ({label})\n\n"
        f"متن فعلی:\n{cur}\n\n"
        "متن جدید را بفرستید.\n"
        "• اگر متن شامل {متغیر}هایی مثل {name} یا {price} است، همان‌ها را دقیقاً "
        "همین‌طور (با همان نام) در متن جدید هم نگه دارید.\n"
        "• برای بازگشت به مقدار پیش‌فرض، فقط بنویسید: -",
        parse_mode=None,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            ikb("❌ انصراف", style=DANGER, callback_data=f"adm:texts:{page}")]]))
    await call.answer()


@router.message(AdminStates.edit_text)
@_manage_only
async def edittext_do(message: Message, state: FSMContext):
    data = await state.get_data()
    key, lang, page = data.get("text_key"), data.get("text_lang"), data.get("text_page", "0")
    if not _require_text(message):
        await _advance(message, state,
                       "⚠️ متن جدید را متنی بفرستید (یا - برای برگشت به پیش‌فرض).")
        return
    new_text = message.text or ""
    with get_session() as s:
        row = s.query(BotText).filter_by(key=key, lang=lang).first()
        if new_text.strip() == "-":
            if row:
                s.delete(row)
            await _advance(message, state, f"✅ متن «{key_label(key)}» ({lang}) به پیش‌فرض برگشت.",
                           reply_markup=_texts_page_kb(int(page or 0)))
            await state.clear()
            log_action(message.from_user.id, "reset_text", f"{key}:{lang}")
            return
        if row:
            row.value = new_text
        else:
            s.add(BotText(key=key, lang=lang, value=new_text))
    await _advance(message, state, f"✅ متن «{key_label(key)}» ({lang}) به‌روزرسانی شد.",
                   reply_markup=_texts_page_kb(int(page or 0)))
    await state.clear()
    log_action(message.from_user.id, "set_text", f"{key}:{lang}")


@router.callback_query(F.data == "adm:back")
@_admin_only
async def adm_back(call: CallbackQuery, state: FSMContext):
    await state.clear()
    role = repo.admin_role_for(call.from_user.id)
    await call.message.edit_text(t("admin_panel", "fa"), reply_markup=admin_menu_kb("fa", role=role))
    await call.answer()


# ============ کد تخفیف — منوی اصلی ============
def _discounts_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb("➕ افزودن کد جدید", style=SUCCESS, callback_data="adm:disc_add")],
        [ikb("📋 لیست کدها", style=PRIMARY, callback_data="adm:disc_list")],
        [ikb("🔙 بازگشت", style=PRIMARY, callback_data="adm:back")],
    ])


@router.callback_query(F.data == "adm:discounts")
@_manage_only
async def adm_discounts(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await call.message.edit_text("🎟 مدیریت کدهای تخفیف",
                                 reply_markup=_discounts_menu_kb())
    await call.answer()


# ============ کد تخفیف — افزودن ============
@router.callback_query(F.data == "adm:disc_add")
@_manage_only
async def adm_disc_add(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.wiz_discount)
    await state.update_data(step="code", ui_msg_id=call.message.message_id)
    await call.message.edit_text(
        "🎟 کد تخفیف را بفرستید (مثلاً OFF20):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [ikb("❌ انصراف", style=DANGER, callback_data="adm:discounts")]]))
    await call.answer()


@router.message(AdminStates.wiz_discount)
@_manage_only
async def discount_wiz_step(message: Message, state: FSMContext):
    data = await state.get_data()
    step = data.get("step")
    text = (message.text or "").strip()
    cancel_kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("❌ انصراف", style=DANGER, callback_data="adm:discounts")]])

    if step == "code":
        if not text or len(text) > 64 or not re.fullmatch(r"[A-Za-z0-9_-]+", text):
            await _advance(message, state,
                           "کد باید ۱ تا ۶۴ کاراکتر و فقط شامل حروف/عدد/خط تیره/زیرخط باشد. دوباره بفرستید:",
                           reply_markup=cancel_kb)
            return
        await state.update_data(code=text, step="percent")
        await _advance(message, state, "📉 درصد تخفیف را بفرستید (مثلاً 20):",
                       reply_markup=cancel_kb)

    elif step == "percent":
        if parse_int_in_range(text, min_value=1, max_value=100) is None:
            await _advance(message, state, "درصد تخفیف باید عددی بین ۱ تا ۱۰۰ باشد:",
                           reply_markup=cancel_kb)
            return
        await state.update_data(percent=int(text), step="maxuses")
        await _advance(message, state, "🔢 حداکثر تعداد استفاده را بفرستید (0 = نامحدود):",
                       reply_markup=cancel_kb)

    elif step == "maxuses":
        if parse_int_in_range(text, min_value=0, max_value=1_000_000) is None:
            await _advance(message, state, "لطفاً عدد معتبر بفرستید (0 = نامحدود):",
                           reply_markup=cancel_kb)
            return
        code = data.get("code")
        percent = data.get("percent")
        await _advance(message, state, f"✅ کد تخفیف {code} ساخته شد.",
                       reply_markup=_discounts_menu_kb())
        await state.clear()
        with get_session() as s:
            s.add(DiscountCode(code=code, percent=percent, max_uses=int(text)))
        log_action(message.from_user.id, "add_discount", code)


# ============ کد تخفیف — لیست و مدیریت ============
@router.callback_query(F.data == "adm:disc_list")
@_manage_only
async def adm_disc_list(call: CallbackQuery):
    with get_session() as s:
        codes = s.query(DiscountCode).order_by(DiscountCode.id.desc()).limit(20).all()
        rows = []
        for c in codes:
            used_count = c.used_count if hasattr(c, "used_count") else (c.used or 0)
            max_u = c.max_uses if c.max_uses else "∞"
            status_icon = "✅" if getattr(c, "is_active", True) else "🔴"
            label = (f"{status_icon} {c.code} | {c.percent}٪ | "
                     f"استفاده: {used_count}/{max_u}")
            rows.append([
                ikb(label, style=PRIMARY, callback_data=f"adm:disc_info:{c.id}"),
            ])
        s.expunge_all()
    if not rows:
        rows = [[ikb("هنوز کدی نیست", style=PRIMARY, callback_data="adm:disc_list")]]
    rows.append([ikb("🔙 بازگشت", style=PRIMARY, callback_data="adm:discounts")])
    await call.message.edit_text("📋 کدهای تخفیف (آخرین ۲۰ کد):",
                                 reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("adm:disc_info:"))
@_manage_only
async def adm_disc_info(call: CallbackQuery):
    disc_id = int(call.data.split(":")[-1])
    with get_session() as s:
        c = s.query(DiscountCode).filter_by(id=disc_id).first()
        if not c:
            await call.answer("یافت نشد", show_alert=True)
            return
        used_count = c.used_count if hasattr(c, "used_count") else (c.used or 0)
        max_u = c.max_uses if c.max_uses else "∞"
        is_active = getattr(c, "is_active", True)
        code_str = c.code
        percent = c.percent
    toggle_label = "🔴 غیرفعال کردن" if is_active else "✅ فعال کردن"
    toggle_style = DANGER if is_active else SUCCESS
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb(f"📊 استفاده: {used_count} از {max_u}", style=PRIMARY,
             callback_data=f"adm:disc_info:{disc_id}")],
        [ikb(toggle_label, style=toggle_style,
             callback_data=f"adm:disc_toggle:{disc_id}")],
        [ikb("🗑 حذف", style=DANGER, callback_data=f"adm:disc_del:{disc_id}")],
        [ikb("🔙 لیست", style=PRIMARY, callback_data="adm:disc_list")],
    ])
    text = (f"🎟 کد: <code>{code_str}</code>\n"
            f"📉 تخفیف: {percent}٪\n"
            f"🔢 استفاده: {used_count} از {max_u}\n"
            f"وضعیت: {'✅ فعال' if is_active else '🔴 غیرفعال'}")
    await call.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    await call.answer()


@router.callback_query(F.data.startswith("adm:disc_toggle:"))
@_manage_only
async def adm_disc_toggle(call: CallbackQuery):
    disc_id = int(call.data.split(":")[-1])
    with get_session() as s:
        c = s.query(DiscountCode).filter_by(id=disc_id).first()
        if not c:
            await call.answer("یافت نشد", show_alert=True)
            return
        if hasattr(c, "is_active"):
            c.is_active = not c.is_active
            new_state = c.is_active
        else:
            new_state = True
    log_action(call.from_user.id, "disc_toggle", str(disc_id))
    await call.answer(f"{'✅ فعال' if new_state else '🔴 غیرفعال'} شد", show_alert=True)
    # بازنمایی اطلاعات کد
    await adm_disc_info(call)


@router.callback_query(F.data.startswith("adm:disc_del:"))
@_manage_only
async def adm_disc_del_ask(call: CallbackQuery):
    disc_id = int(call.data.split(":")[-1])
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        ikb("🗑 بله، حذف کن", style=DANGER, callback_data=f"adm:disc_delok:{disc_id}"),
        ikb("❌ انصراف", style=PRIMARY, callback_data=f"adm:disc_info:{disc_id}"),
    ]])
    await call.message.answer("این کد تخفیف حذف شود؟", reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:disc_delok:"))
@_manage_only
async def adm_disc_del(call: CallbackQuery):
    disc_id = int(call.data.split(":")[-1])
    with get_session() as s:
        c = s.query(DiscountCode).filter_by(id=disc_id).first()
        if not c:
            await call.answer("یافت نشد", show_alert=True)
            return
        code_str = c.code
        s.delete(c)
    log_action(call.from_user.id, "disc_del", code_str)
    await call.answer(f"🗑 کد {code_str} حذف شد", show_alert=True)
    await adm_disc_list(call)


# ============ فیش‌های در انتظار ============
@router.callback_query(F.data == "adm:receipts")
@_manage_only
async def adm_receipts(call: CallbackQuery, state: FSMContext):
    await state.clear()
    with get_session() as s:
        pend = s.query(Transaction).filter_by(status="pending").all()
        lines = []
        for tx in pend:
            u = s.query(User).filter_by(id=tx.user_id).first()
            lines.append(f"#{tx.id} | {u.tg_id} | {format_toman(tx.amount)}ت | {tx.kind}")
    await call.message.edit_text(
        "💳 فیش‌های در انتظار:\n" + ("\n".join(lines) or "موردی نیست") +
        "\n\nتایید/رد از پیام‌های اعلان فیش انجام می‌شود.",
        reply_markup=admin_menu_kb("fa"))


# ============ بکاپ ============
@router.callback_query(F.data == "adm:backup")
@_manage_only
async def adm_backup(call: CallbackQuery):
    from app.scheduler import do_backup
    await call.answer("در حال تهیه بکاپ...")
    await do_backup(call.bot, call.from_user.id)


# ============ بک‌آپ‌های شخصیِ ساب ============
def _subbk_list_kb() -> InlineKeyboardMarkup:
    with get_session() as s:
        backups = s.query(SubBackup).order_by(SubBackup.id).all()
        rows = []
        for b in backups:
            kind = "🔗 لینک" if b.source_type == "url" else "📋 متن خام"
            label = f"#{b.id} — {b.name or '(بدون‌نام)'} ({kind})"
            rows.append([
                ikb(label, callback_data=f"subbk:view:{b.id}"),
                ikb("🗑 حذف", style=DANGER, callback_data=f"subbk:del:{b.id}"),
            ])
    rows.append([
        ikb("➕ افزودن (لینک ساب زنده)", style=SUCCESS, callback_data="subbk:addurl"),
        ikb("➕ افزودن (متن خام کانفیگ)", style=SUCCESS, callback_data="subbk:addraw"),
    ])
    rows.append([ikb("🔙 بازگشت", style=PRIMARY, callback_data="adm:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data == "adm:subbackups")
@_manage_only
async def adm_subbackups(call: CallbackQuery):
    with get_session() as s:
        n = s.query(SubBackup).count()
    txt = (
        "🎒 <b>بک‌آپ‌های شخصیِ ساب</b>\n\n"
        "هر بک‌آپ یا یک لینک ساب زنده است یا یک تکه متن خام کانفیگ که خودت "
        "پیست می‌کنی. بعد از ساختن، از داخل «جزئیات سرویس» هر مشتری می‌تونی "
        "مشخص کنی کدوم بک‌آپ‌ها برای همون مشتریِ خاص هم اضافه بشن.\n\n"
        f"تعداد فعلی: {n}"
    )
    await call.message.edit_text(txt, parse_mode="HTML", reply_markup=_subbk_list_kb())
    await call.answer()


@router.callback_query(F.data.startswith("subbk:view:"))
@_manage_only
async def subbk_view(call: CallbackQuery):
    bid = int(call.data.split(":")[2])
    with get_session() as s:
        b = s.query(SubBackup).filter_by(id=bid).first()
        if not b:
            await call.answer("پیدا نشد", show_alert=True)
            return
        if b.source_type == "url":
            detail = f"🔗 لینک: <code>{esc(b.source_url)}</code>"
        else:
            n_lines = len([ln for ln in (b.raw_configs or "").splitlines() if ln.strip()])
            detail = f"📋 متن خام — تقریباً {n_lines} خط کانفیگ ذخیره‌شده"
    txt = (
        f"🎒 <b>بک‌آپ #{b.id}</b>\n"
        f"📛 نام: {esc(b.name or '(بدون‌نام)')}\n"
        f"{detail}\n"
        f"وضعیت: {'فعال ✅' if b.is_active else 'غیرفعال 🔴'}"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("🗑 حذف این بک‌آپ", style=DANGER, callback_data=f"subbk:del:{bid}")],
        [ikb("🔙 بازگشت به لیست", style=PRIMARY, callback_data="adm:subbackups")],
    ])
    await call.message.edit_text(txt, parse_mode="HTML", reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("subbk:del:"))
@_manage_only
async def subbk_delete_ask(call: CallbackQuery):
    bid = int(call.data.split(":")[2])
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        ikb("🗑 بله، حذف کن", style=DANGER, callback_data=f"subbk:delok:{bid}"),
        ikb("❌ انصراف", style=PRIMARY, callback_data="adm:subbackups"),
    ]])
    await call.message.answer(f"بک‌آپ ساب #{bid} حذف شود؟", reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("subbk:delok:"))
@_manage_only
async def subbk_delete(call: CallbackQuery):
    bid = int(call.data.split(":")[2])
    with get_session() as s:
        b = s.query(SubBackup).filter_by(id=bid).first()
        if b:
            s.delete(b)
    await call.answer("حذف شد ✅")
    await adm_subbackups(call)


@router.callback_query(F.data == "subbk:addurl")
@_manage_only
async def subbk_add_url_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.backup_add_url)
    await call.message.edit_text(
        "➕ افزودن بک‌آپ (لینک ساب زنده)\n\n"
        "به این شکل بفرست: «نام دلخواه | لینک ساب»\n"
        "مثال:\nبک‌آپ آلمان ۱ | https://example.com/sub/abc123\n\n"
        "اگر نام نمی‌خوای، فقط خودِ لینک رو بفرست (اسم پیش‌فرض «بک‌آپ #id» می‌شه).",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            ikb("❌ انصراف", style=DANGER, callback_data="adm:subbackups")]]))
    await call.answer()


@router.message(AdminStates.backup_add_url)
@_manage_only
async def subbk_add_url_finish(message: Message, state: FSMContext):
    text = (message.text or "").strip()
    if not text:
        await message.answer("متن خالی بود، دوباره بفرست.")
        return
    if "|" in text:
        name, url = text.split("|", 1)
        name, url = name.strip(), url.strip()
    else:
        name, url = "", text
    if not url or not (url.startswith("http://") or url.startswith("https://")):
        await message.answer("لینک معتبر نیست — باید با http:// یا https:// شروع بشه. دوباره بفرست:")
        return
    with get_session() as s:
        b = SubBackup(name=name, source_type="url", source_url=url, is_active=True)
        s.add(b)
        s.flush()
        bid = b.id
    await state.clear()
    await message.answer(f"✅ بک‌آپ #{bid} ({esc(name) or 'بدون‌نام'}) ساخته شد.",
                         reply_markup=_subbk_list_kb(), parse_mode="HTML")


@router.callback_query(F.data == "subbk:addraw")
@_manage_only
async def subbk_add_raw_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.backup_add_raw_name)
    await call.message.edit_text(
        "➕ افزودن بک‌آپ (متن خام کانفیگ)\n\n"
        "اول یه اسم دلخواه براش بفرست (مثلاً «بک‌آپ هلند ۲»). اگه اسم نمی‌خوای بفرست: -",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            ikb("❌ انصراف", style=DANGER, callback_data="adm:subbackups")]]))
    await call.answer()


@router.message(AdminStates.backup_add_raw_name)
@_manage_only
async def subbk_add_raw_name(message: Message, state: FSMContext):
    text = (message.text or "").strip()
    name = "" if text == "-" else text
    await state.update_data(name=name)
    await state.set_state(AdminStates.backup_add_raw)
    await message.answer(
        "حالا کانفیگ‌ها رو پیست کن (هر کانفیگ توی یه خط جدا — vless://... یا vmess://... و غیره؛ "
        "یا حتی یه بلاک base64 مثل خروجی یه ساب دیگه).",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            ikb("❌ انصراف", style=DANGER, callback_data="adm:subbackups")]]))


@router.message(AdminStates.backup_add_raw)
@_manage_only
async def subbk_add_raw_finish(message: Message, state: FSMContext):
    from app.services.sub_backup import parse_config_lines
    raw_text = message.text or ""
    parsed = parse_config_lines(raw_text)
    if not parsed:
        await message.answer("هیچ کانفیگ معتبری توی این متن پیدا نشد (باید با vless://‏ یا مشابه شروع بشه). دوباره بفرست:")
        return
    data = await state.get_data()
    name = data.get("name", "")
    with get_session() as s:
        b = SubBackup(name=name, source_type="raw", raw_configs=raw_text, is_active=True)
        s.add(b)
        s.flush()
        bid = b.id
    await state.clear()
    await message.answer(
        f"✅ بک‌آپ #{bid} ({esc(name) or 'بدون‌نام'}) با {len(parsed)} کانفیگ ساخته شد.",
        reply_markup=_subbk_list_kb(), parse_mode="HTML")


def _svcbk_kb(sid: int, selected: set) -> InlineKeyboardMarkup:
    with get_session() as s:
        backups = s.query(SubBackup).filter_by(is_active=True).order_by(SubBackup.id).all()
        rows = []
        for b in backups:
            mark = "✅" if b.id in selected else "⬜️"
            rows.append([ikb(f"{mark} #{b.id} — {b.name or '(بدون‌نام)'}",
                             callback_data=f"svcbk:toggle:{sid}:{b.id}")])
    if not rows:
        rows.append([ikb("(هنوز بک‌آپی نساختی — از «🎒 بک‌آپ‌های ساب» در منوی ادمین بساز)",
                         callback_data="noop")])
    rows.append([ikb("🔙 بازگشت به جزئیات سرویس", style=PRIMARY, callback_data=f"admsvc:{sid}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.startswith("asvcbk:"))
@_manage_only
async def adm_service_backups(call: CallbackQuery):
    sid = int(call.data.split(":")[1])
    with get_session() as s:
        svc = s.query(Service).filter_by(id=sid).first()
        if not svc:
            await call.answer("سرویس یافت نشد", show_alert=True)
            return
        selected = set(svc.active_backup_ids)
    await call.message.edit_text(
        f"🎒 بک‌آپ‌های سرویس #{sid}\nهرکدام رو لمس کن تا برای همین مشتری فعال/غیرفعال بشه:",
        reply_markup=_svcbk_kb(sid, selected))
    await call.answer()


@router.callback_query(F.data.startswith("svcbk:toggle:"))
@_manage_only
async def adm_service_backup_toggle(call: CallbackQuery):
    _, _, sid_s, bid_s = call.data.split(":")
    sid, bid = int(sid_s), int(bid_s)
    with get_session() as s:
        svc = s.query(Service).filter_by(id=sid).first()
        if not svc:
            await call.answer("سرویس یافت نشد", show_alert=True)
            return
        ids = svc.active_backup_ids
        if bid in ids:
            ids.remove(bid)
        else:
            ids.append(bid)
        svc.backup_ids = ",".join(str(i) for i in ids)
        selected = set(ids)
    await call.answer()
    try:
        await call.message.edit_reply_markup(reply_markup=_svcbk_kb(sid, selected))
    except Exception:
        pass


# ============ تشخیص inbound_id صحیح ============
@router.message(Command("inbounds"))
@_manage_only
async def list_panel_inbounds(message: Message):
    """/inbounds <panel_id> — نمایش ID واقعی اینباندهای پنل برای رفع خطای addClient"""
    parts = (message.text or "").split()
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("فرمت: /inbounds «آیدی پنل»\nبرای دیدن آیدی پنل‌ها از «🖥 مدیریت پنل‌ها» استفاده کنید.")
        return
    with get_session() as s:
        panel = s.query(Panel).filter_by(id=int(parts[1])).first()
    if not panel:
        await message.answer("پنلی با این آیدی پیدا نشد.")
        return
    client = XUIClient(panel.base_url, panel.username or "", panel.password or "",
                        panel.sni or "", getattr(panel, "token", "") or "",
                        bool(getattr(panel, "verify_ssl", False)))
    try:
        inbounds = await client.list_inbounds()
    except Exception as e:
        await message.answer(f"❌ خطا در دریافت لیست اینباندها:\n{e}", parse_mode=None)
        return
    finally:
        await client.close()
    if not inbounds:
        await message.answer("⚠️ این پنل هیچ اینباندی ندارد — باید حداقل یک اینباند در 3x-ui بسازید.")
        return
    active_ids = set(panel.active_inbound_ids)
    lines = [f"📋 اینباندهای پنل «{panel.name}» (قابل‌فروش فعلی: {sorted(active_ids)}):\n"]
    for ib in inbounds:
        mark = " ✅ (قابل‌فروش)" if int(ib.get("id")) in active_ids else ""
        lines.append(
            f"• ID={ib.get('id')} | {ib.get('remark','-')} | "
            f"{ib.get('protocol')} | پورت {ib.get('port')} | "
            f"{'فعال' if ib.get('enable') else 'غیرفعال'}{mark}"
        )
    lines.append("\nبرای تغییر اینباندهای قابل‌فروش این پنل:\n"
                 "/setinbounds " + str(panel.id) + " «آیدی‌ها با کاما»")
    await message.answer("\n".join(lines))


@router.message(Command("setinbound"))
@_manage_only
async def set_panel_inbound(message: Message):
    """/setinbound <panel_id> <inbound_id> — اصلاح سریع inbound_id یک پنل"""
    parts = (message.text or "").split()
    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
        await message.answer("فرمت: /setinbound «آیدی پنل» «آیدی اینباند»")
        return
    with get_session() as s:
        panel = s.query(Panel).filter_by(id=int(parts[1])).first()
        if not panel:
            await message.answer("پنلی با این آیدی پیدا نشد.")
            return
        panel.inbound_id = int(parts[2])
    await message.answer(f"✅ inbound_id پنل #{parts[1]} روی {parts[2]} تنظیم شد.")
    log_action(message.from_user.id, "set_panel_inbound", f"{parts[1]}->{parts[2]}")


@router.message(Command("setinbounds"))
@_manage_only
async def set_panel_inbounds(message: Message):
    """/setinbounds <panel_id> <id1,id2,...> — تنظیم سریع چند inbound قابل‌فروش
    روی یک پنل بدون رفتن داخل ویزارد کامل ویرایش پنل (مثلاً وقتی یک inbound از
    کشور/نود دیگری هم به همین پنل اضافه شده و می‌خواهی هر دو قابل‌فروش باشند)."""
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) != 3 or not parts[1].isdigit():
        await message.answer(
            "فرمت: /setinbounds «آیدی پنل» «آیدی‌های اینباند با کاما»\n"
            "مثال: /setinbounds 2 1,3\n"
            "(اولین عدد به‌عنوان inbound اصلی ثبت می‌شود، بقیه به‌عنوان اینباندهای اضافه.)")
        return
    raw_ids = [p.strip() for p in parts[2].split(",") if p.strip()]
    if not raw_ids or not all(p.isdigit() for p in raw_ids):
        await message.answer("آیدی‌های inbound باید فقط عدد و جدا با کاما باشند (مثلاً 1,3).")
        return
    ids = []
    for p in raw_ids:
        v = int(p)
        if v not in ids:
            ids.append(v)
    primary, extras = ids[0], ids[1:]
    with get_session() as s:
        panel = s.query(Panel).filter_by(id=int(parts[1])).first()
        if not panel:
            await message.answer("پنلی با این آیدی پیدا نشد.")
            return
        panel.inbound_id = primary
        panel.extra_inbound_ids = ",".join(str(i) for i in extras)
    shown = ", ".join(str(i) for i in ids)
    await message.answer(f"✅ inbound های قابل‌فروش پنل #{parts[1]} روی [{shown}] تنظیم شد.")
    log_action(message.from_user.id, "set_panel_inbounds", f"{parts[1]}->{shown}")


# ============ تنظیم نرخ ارز ============
@router.message(Command("setrate"))
@_manage_only
async def set_rate(message: Message):
    """/setrate usd_toman 70000  یا  /setrate star_usd 0.015"""
    parts = (message.text or "").split()
    if len(parts) != 3:
        await message.answer("فرمت: /setrate usd_toman 70000\nیا: /setrate star_usd 0.015")
        return
    ok, result = validate_rate_setting(parts[1], parts[2])
    if not ok:
        await message.answer(f"❌ {result}")
        return
    set_setting(parts[1], result)
    log_action(message.from_user.id, "set_rate", f"{parts[1]}={result}")
    await message.answer(f"✅ نرخ {parts[1]} روی {result} تنظیم شد.")


# ============ پاسخ به تیکت ============
@router.message(Command("reply"))
@_admin_only
async def reply_ticket(message: Message):
    """/reply <ticket_id> <متن> — پاسخ به تیکت (لینک به تیکت + وضعیت «پاسخ‌داده‌شده»)."""
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 3 or not parts[1].isdigit():
        await message.answer("فرمت: /reply «شماره تیکت» «متن»\n"
                             "شماره تیکت را از «🎫 تیکت‌ها» یا پیام اعلان تیکت بردارید.")
        return
    tid, text = int(parts[1]), parts[2]
    await _send_ticket_reply(message, tid, text)


async def _send_ticket_reply(message: Message, tid: int, text: str) -> None:
    """ثبت پاسخ ادمین روی تیکت، تغییر وضعیت به answered و ارسال به کاربر."""
    with get_session() as s:
        ticket = s.query(Ticket).filter_by(id=tid).first()
        if not ticket:
            await message.answer("تیکتی با این شماره یافت نشد.")
            return
        u = s.query(User).filter_by(id=ticket.user_id).first()
        if not u:
            await message.answer("کاربر این تیکت یافت نشد.")
            return
        target_tg = u.tg_id
        s.add(TicketMessage(ticket_id=tid, sender="admin", text=text))
        ticket.status = "answered"
    try:
        await message.bot.send_message(
            target_tg, f"📩 پاسخ پشتیبانی (تیکت #{tid}):\n\n{text}")
        await message.answer(f"✅ پاسخ تیکت #{tid} ارسال و وضعیت آن «پاسخ‌داده‌شده» شد.")
        log_action(message.from_user.id, "ticket_reply", str(tid))
    except Exception as e:
        await message.answer(f"❌ خطا در ارسال به کاربر: {e}", parse_mode=None)


# ============ حذف پنل و پلن ============
@router.callback_query(F.data.startswith("delpanel:"))
@_manage_only
async def del_panel_confirm(call: CallbackQuery, state: FSMContext):
    pid = int(call.data.split(":")[1])
    with get_session() as s:
        p = s.query(Panel).filter_by(id=pid).first()
        name = p.name if p else str(pid)
        svc_count = s.query(Service).filter_by(panel_id=pid).count()
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        ikb("✅ بله، حذف کن", style=SUCCESS, callback_data=f"delpanelyes:{pid}"),
        ikb("❌ انصراف", style=DANGER, callback_data="adm:panels"),
    ]])
    await call.message.edit_text(
        f"⚠️ حذف پنل «{name}» (#{pid})؟\n"
        f"سرویس‌های ثبت‌شده روی این پنل: {svc_count}\n"
        "(سرویس‌های قبلی پاک نمی‌شوند، فقط دیگر کانفیگ جدیدی روی این پنل ساخته نمی‌شود.)",
        reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("delpanelyes:"))
@_manage_only
async def del_panel_do(call: CallbackQuery, state: FSMContext):
    pid = int(call.data.split(":")[1])
    try:
        with get_session() as s:
            s.query(PlanPanel).filter_by(panel_id=pid).delete()
            p = s.query(Panel).filter_by(id=pid).first()
            if p:
                s.delete(p)
        log_action(call.from_user.id, "del_panel", str(pid))
        await call.answer("✅ پنل حذف شد")
    except Exception as e:
        await call.answer("خطا در حذف", show_alert=True)
        await call.message.answer(f"❌ خطا در حذف پنل: {e}", parse_mode=None)
        return
    await adm_panels(call, state)


@router.callback_query(F.data.startswith("delplan:"))
@_manage_only
async def del_plan_confirm(call: CallbackQuery, state: FSMContext):
    pid = int(call.data.split(":")[1])
    with get_session() as s:
        p = s.query(Plan).filter_by(id=pid).first()
        title = p.title if p else str(pid)
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        ikb("✅ بله، حذف کن", style=SUCCESS, callback_data=f"delplanyes:{pid}"),
        ikb("❌ انصراف", style=DANGER, callback_data="adm:plans"),
    ]])
    await call.message.edit_text(
        f"⚠️ حذف پلن «{title}» (#{pid})؟\n"
        "(فقط از فروشگاه حذف می‌شود؛ سرویس‌های فروخته‌شده باقی می‌مانند.)",
        reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("delplanyes:"))
@_manage_only
async def del_plan_do(call: CallbackQuery, state: FSMContext):
    pid = int(call.data.split(":")[1])
    try:
        with get_session() as s:
            s.query(PlanPanel).filter_by(plan_id=pid).delete()
            p = s.query(Plan).filter_by(id=pid).first()
            if p:
                s.delete(p)
        log_action(call.from_user.id, "del_plan", str(pid))
        await call.answer("✅ پلن حذف شد")
    except Exception as e:
        await call.answer("خطا در حذف", show_alert=True)
        await call.message.answer(f"❌ خطا در حذف پلن: {e}", parse_mode=None)
        return
    await adm_plans(call, state)


# ============ صف تیکت‌ها ============
@router.callback_query(F.data == "adm:tickets")
@_admin_only
async def adm_tickets(call: CallbackQuery, state: FSMContext):
    await state.clear()
    with get_session() as s:
        tickets = (s.query(Ticket)
                   .filter(Ticket.status.in_(["open", "answered"]))
                   .order_by(Ticket.status.asc(), Ticket.id.desc()).limit(30).all())
        rows = []
        for tk in tickets:
            u = s.query(User).filter_by(id=tk.user_id).first()
            uname = (u.username if u else "") or (str(u.tg_id) if u else "?")
            mark = "🟢" if tk.status == "open" else "🟡"
            rows.append((tk.id, f"{mark} #{tk.id} | @{uname} | {tk.subject[:25]}"))
    if not rows:
        await call.message.edit_text("📭 هیچ تیکت بازی وجود ندارد.", reply_markup=admin_menu_kb("fa"))
        await call.answer()
        return
    kb_rows = [[ikb(label, style=PRIMARY, callback_data=f"tkt:{tid}")]
               for (tid, label) in rows]
    kb_rows.append([ikb("🔙 بازگشت", style=PRIMARY, callback_data="adm:back")])
    await call.message.edit_text(
        "🎫 تیکت‌های باز (🟢) و پاسخ‌داده‌شده (🟡):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows))
    await call.answer()


@router.callback_query(F.data.startswith("tkt:"))
@_admin_only
async def adm_ticket_view(call: CallbackQuery):
    tid = int(call.data.split(":")[1])
    with get_session() as s:
        tk = s.query(Ticket).filter_by(id=tid).first()
        if not tk:
            await call.answer("یافت نشد", show_alert=True)
            return
        u = s.query(User).filter_by(id=tk.user_id).first()
        msgs = (s.query(TicketMessage).filter_by(ticket_id=tid)
                .order_by(TicketMessage.id.asc()).all())
        header = (f"🎫 تیکت #{tid} | وضعیت: {tk.status}\n"
                  f"👤 {esc(u.full_name) if u else '—'} (@{esc(u.username) if u else '—'} / "
                  f"{u.tg_id if u else '—'})\n" + "─" * 20)
        lines = [header]
        for m in msgs:
            who = "👤 کاربر" if m.sender == "user" else "🛠 ادمین"
            # متن کاربر escape می‌شود؛ متن ادمین (پاسخ تیکت) دست‌نخورده می‌ماند
            body = esc(m.text) if m.sender == "user" else (m.text or "")
            lines.append(f"{who} ({m.created_at:%m-%d %H:%M}):\n{body}")
    text = "\n\n".join(lines)
    if len(text) > 3800:
        text = text[-3800:]
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("✍️ پاسخ", style=PRIMARY, callback_data=f"tktreply:{tid}"),
         ikb("✅ بستن تیکت", style=SUCCESS, callback_data=f"tktclose:{tid}")],
        [ikb("🔙 صف تیکت‌ها", style=PRIMARY, callback_data="adm:tickets")],
    ])
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("tktreply:"))
@_admin_only
async def adm_ticket_reply_start(call: CallbackQuery, state: FSMContext):
    tid = int(call.data.split(":")[1])
    await state.set_state(AdminStates.ticket_reply)
    await state.update_data(reply_tid=tid, ui_msg_id=call.message.message_id)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("❌ انصراف", style=DANGER, callback_data="state:cancel")]])
    try:
        await call.message.edit_text(f"✍️ پاسخ خود به تیکت #{tid} را بنویسید:", reply_markup=kb)
    except Exception:
        await call.message.answer(f"✍️ پاسخ خود به تیکت #{tid} را بنویسید:", reply_markup=kb)
    await call.answer()


@router.message(AdminStates.ticket_reply)
@_admin_only
async def adm_ticket_reply_do(message: Message, state: FSMContext):
    if not _require_text(message):
        await message.answer("⚠️ پاسخ تیکت را متنی بفرستید یا لغو کنید.",
                             reply_markup=admin_cancel_nav_kb())
        return
    data = await state.get_data()
    tid = data.get("reply_tid")
    old_id = data.get("ui_msg_id")
    if old_id:
        try:
            await message.bot.delete_message(message.chat.id, old_id)
        except Exception:
            pass
    await state.clear()
    if not tid:
        await message.answer("منقضی شد، دوباره تلاش کنید.")
        return
    await _send_ticket_reply(message, tid, message.text or "")


@router.callback_query(F.data.startswith("tktclose:"))
@_admin_only
async def adm_ticket_close(call: CallbackQuery):
    tid = int(call.data.split(":")[1])
    notify_tg = None
    with get_session() as s:
        tk = s.query(Ticket).filter_by(id=tid).first()
        if tk:
            tk.status = "closed"
            u = s.query(User).filter_by(id=tk.user_id).first()
            notify_tg = u.tg_id if u else None
    await call.answer("تیکت بسته شد ✅", show_alert=True)
    log_action(call.from_user.id, "ticket_close", str(tid))
    if notify_tg:
        try:
            await call.bot.send_message(notify_tg, f"✅ تیکت پشتیبانی #{tid} شما بسته شد.")
        except Exception:
            pass
    # بازگشت به صف تیکت‌ها با نمایش دکمه
    await call.message.edit_text(
        f"✅ تیکت #{tid} با موفقیت بسته شد.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [ikb("📋 بازگشت به صف تیکت‌ها", style=PRIMARY, callback_data="adm:tickets")],
            [ikb("🔙 منوی مدیریت", style=PRIMARY, callback_data="adm:back")],
        ])
    )


# ============ تنظیمات کسب‌وکار (قابل ویرایش از پنل) ============

async def _render_settings(call: CallbackQuery) -> None:
    """صفحه‌ی اصلی تنظیمات: وضعیت کلی + گروه‌ها (نه دیوار بلند دکمه‌ها)."""
    bot_active = get_bot_active()
    premium_on = is_premium_active()
    lines = [
        "⚙️ <b>تنظیمات NightNote</b>\n",
        f"🤖 ربات: {'✅ روشن' if bot_active else '🔴 خاموش (تعمیر)'}",
        f"💎 ایموجی پریمیوم: {'✅ روشن' if premium_on else '❌ خاموش'}",
        "\nبخش موردنظرت رو انتخاب کن 👇",
    ]
    rows = [
        [ikb("🔴 خاموش کردن ربات" if bot_active else "✅ روشن کردن ربات",
             style=DANGER if bot_active else SUCCESS,
             callback_data="adm:toggle_bot")],
    ]
    group_rows = []
    for gid, (title, _keys) in SETTINGS_GROUPS.items():
        group_rows.append(ikb(title, style=PRIMARY,
                              callback_data=f"adm:settings:{gid}"))
    for i in range(0, len(group_rows), 2):
        rows.append(group_rows[i:i + 2])
    rows.append([ikb("⚡️ حالت فروش", style=PRIMARY, callback_data="adm:salemode")])
    rows.append([
        ikb("❌ خاموش کردن ایموجی پریمیوم" if premium_on else "✅ روشن کردن ایموجی پریمیوم",
             style=DANGER if premium_on else SUCCESS,
             callback_data="adm:toggle_premium_emoji"),
        ikb("🎨 ایموجی‌های پریمیوم", style=PRIMARY,
            callback_data="adm:premium_emoji_menu"),
    ])
    rows.append([ikb("🔙 بازگشت", style=PRIMARY, callback_data="adm:back")])
    await call.message.edit_text("\n".join(lines), parse_mode="HTML",
                                 reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


def _settings_group_content(gid: str, notice: str = ""):
    """متن + کیبورد یک گروه تنظیمات؛ notice پیام تأیید ویرایش است که بالای
    همان صفحه می‌نشیند تا ادمین بعد از ذخیره، مقدار جدید را ببیند و بدون
    /start به ویرایش بعدی ادامه دهد."""
    title, keys = SETTINGS_GROUPS[gid]
    lines = ([notice, ""] if notice else []) + [f"{title}\n"]
    rows = []
    for key in keys:
        lines.append(f"{LABELS[key]}:\n  {display_value(key)}")
        rows.append([ikb(f"✏️ {LABELS[key]}", style=PRIMARY,
                         callback_data=f"setbiz:{key}")])
    rows.append([ikb("🔙 بازگشت به تنظیمات", style=PRIMARY,
                     callback_data="adm:settings"),
                 ikb("🏠 منوی اصلی", style=PRIMARY, callback_data="menu:home")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


def _group_of_key(key: str) -> str:
    for gid, (_title, keys) in SETTINGS_GROUPS.items():
        if key in keys:
            return gid
    return "payment"


async def _render_settings_group(call: CallbackQuery, gid: str) -> None:
    """یک گروه از تنظیمات: مقدار فعلی هر مورد + دکمه‌ی ویرایش همان مورد."""
    text, kb = _settings_group_content(gid)
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:settings:"))
@_manage_only
async def adm_settings_group(call: CallbackQuery, state: FSMContext):
    await state.clear()
    gid = call.data.split(":", 2)[2]
    if gid not in SETTINGS_GROUPS:
        await call.answer("نامعتبر", show_alert=True)
        return
    await _render_settings_group(call, gid)


@router.callback_query(F.data == "adm:settings")
@_manage_only
async def adm_settings(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await _render_settings(call)


@router.callback_query(F.data == "adm:toggle_bot")
@_manage_only
async def toggle_bot(call: CallbackQuery):
    """روشن/خاموش کردن ربات برای کاربران عادی."""
    current = get_bot_active()
    new_val = not current
    set_bot_active(new_val)
    log_action(call.from_user.id, "toggle_bot", "on" if new_val else "off")

    if new_val:
        # ربات روشن شد — اطلاع‌رسانی همگانی در پس‌زمینه
        asyncio.create_task(_broadcast_bot_online(call.bot))
        await call.answer("✅ ربات روشن شد! اطلاع‌رسانی همگانی در حال ارسال...", show_alert=True)
    else:
        await call.answer("🔴 ربات برای کاربران خاموش شد.", show_alert=True)

    await _render_settings(call)


@router.callback_query(F.data == "adm:toggle_premium_emoji")
@_manage_only
async def toggle_premium_emoji(call: CallbackQuery):
    """روشن/خاموش کردن سراسری ایموجی پریمیوم (دکمه‌ها + متن پیام‌ها) — بدون ریستارت.

    وقتی روشنه: فقط آیکن پریمیوم (بدون ایموجی یونیکد همراهش) نشان داده می‌شود.
    وقتی خاموشه: فقط همان ایموجی یونیکدِ fallback در متن/دکمه می‌ماند.
    این دو هرگز با هم نمایش داده نمی‌شوند.
    """
    current = is_premium_active()
    new_val = not current
    set_premium_active(new_val)
    log_action(call.from_user.id, "toggle_premium_emoji", "on" if new_val else "off")
    await call.answer(
        "💎 ایموجی پریمیوم روشن شد (فقط آیکن نشان داده می‌شود)." if new_val
        else "ایموجی پریمیوم خاموش شد (فقط ایموجی یونیکد نشان داده می‌شود).",
        show_alert=True,
    )
    await _render_settings(call)


_EMOJI_PAGE_SIZE = 5
_EMOJI_USAGE_SHOWN = 3


def _premium_emoji_export_payload() -> bytes:
    """لیست کامل نگاشت‌ها + محل استفاده هر ایموجی، به‌صورت فایل JSON."""
    items = get_registered_emojis()
    usage_index = build_usage_index(items.keys())
    data = {
        char: {
            "id": emoji_id,
            "usages": [{"section": u.section, "sample": u.sample}
                       for u in usage_index.get(char, [])],
        }
        for char, emoji_id in items.items()
    }
    return json.dumps(data, ensure_ascii=False, indent=2).encode()


def _premium_emoji_menu_content(page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
    """منوی خلاصه ایموجی پریمیوم: با صدها نگاشت هم متن زیر سقف ۴۰۹۶
    تلگرام می‌ماند و دکمه‌ها صفحه‌بندی می‌شوند (قبلاً MESSAGE_TOO_LONG).
    زیر هر ایموجی محل‌های استفاده‌اش در متن‌ها/دکمه‌های ربات نوشته می‌شود."""
    items = list(get_registered_emojis().items())
    active = is_premium_active()
    lines = ["🎨 مدیریت ایموجی‌های پریمیوم\n",
             f"وضعیت: {'✅ روشن' if active else '⏸ خاموش'}",
             f"تعداد نگاشت ثبت‌شده: {len(items)}",
             "هر ایموجی ثبت‌شده همه‌جای ربات (متن‌ها + دکمه‌ها) خودکار "
             "پریمیوم می‌شود. زیر هر ایموجی نوشته شده کجای ربات به کار رفته.\n"]
    rows = []
    if items:
        sample = " ".join(char for char, _ in items[:30])
        lines.append(f"نمونه: {sample}" + (" …" if len(items) > 30 else ""))
        pages = (len(items) + _EMOJI_PAGE_SIZE - 1) // _EMOJI_PAGE_SIZE
        page = max(0, min(page, pages - 1))
        start = page * _EMOJI_PAGE_SIZE
        page_items = items[start:start + _EMOJI_PAGE_SIZE]
        usage_index = build_usage_index(char for char, _ in page_items)
        lines.append(f"\nنگاشت‌ها و محل استفاده — صفحه {page + 1} از {pages}:")
        for idx, (char, emoji_id) in enumerate(page_items, start=start):
            lines.append(f"\n{char}  →  ثبت‌شده (…{emoji_id[-6:]})")
            usages = usage_index.get(char, [])
            if not usages:
                lines.append("   بدون استفاده در متن‌های فعلی")
            for usage in usages[:_EMOJI_USAGE_SHOWN]:
                lines.append(f"   📍 {esc(usage.section)}: «{esc(usage.sample)}»")
            extra = len(usages) - _EMOJI_USAGE_SHOWN
            if extra > 0:
                lines.append(f"   و {extra} جای دیگر")
            rows.append([ikb(f"🗑 حذف {char}", style=DANGER,
                             callback_data=f"delemojiN:{idx}:{page}")])
        nav = []
        if page > 0:
            nav.append(ikb("⬅️ قبلی", style=PRIMARY,
                           callback_data=f"adm:emoji_page:{page - 1}"))
        if page < pages - 1:
            nav.append(ikb("بعدی ➡️", style=PRIMARY,
                           callback_data=f"adm:emoji_page:{page + 1}"))
        if nav:
            rows.append(nav)
        rows.append([ikb("📄 دریافت لیست کامل (فایل)", style=PRIMARY,
                         callback_data="adm:emoji_export")])
    else:
        lines.append("هنوز هیچ ایموجی‌ای ثبت نشده.")
    rows.append([ikb("➕ افزودن ایموجی جدید", style=SUCCESS, callback_data="addemoji")])
    rows.append([ikb("🔙 بازگشت به تنظیمات", style=PRIMARY, callback_data="adm:settings")])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


async def _render_premium_emoji_menu(call: CallbackQuery, page: int = 0) -> None:
    text, markup = _premium_emoji_menu_content(page)
    await call.message.edit_text(text, reply_markup=markup)
    await call.answer()


@router.callback_query(F.data == "adm:premium_emoji_menu")
@_manage_only
async def premium_emoji_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await _render_premium_emoji_menu(call)


@router.callback_query(F.data.startswith("adm:emoji_page:"))
@_manage_only
async def premium_emoji_page(call: CallbackQuery):
    try:
        page = int(call.data.rsplit(":", 1)[1])
    except ValueError:
        page = 0
    await _render_premium_emoji_menu(call, page)


@router.callback_query(F.data == "adm:emoji_export")
@_manage_only
async def premium_emoji_export(call: CallbackQuery):
    items = get_registered_emojis()
    payload = _premium_emoji_export_payload()
    await call.message.answer_document(
        BufferedInputFile(payload, filename="premium-emojis.json"),
        caption=f"لیست کامل {len(items)} نگاشت ایموجی پریمیوم + محل استفاده هرکدام")
    await call.answer()


@router.callback_query(F.data == "addemoji")
@_manage_only
async def addemoji_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.set_premium_emoji)
    await state.update_data(ui_msg_id=call.message.message_id)
    try:
        await call.message.edit_text(
            "همون ایموجی پریمیوم موردنظرت رو مستقیم همین‌جا بفرست "
            "(باید خودِ ایموجی پریمیوم باشه، نه یه ایموجی معمولی؛ می‌تونی چند تا رو "
            "پشت‌سرهم هم بفرستی، هرکدوم رو جدا ثبت می‌کنم).",
            reply_markup=admin_cancel_nav_kb())
    except Exception:
        await call.message.answer(
            "همون ایموجی پریمیوم موردنظرت رو مستقیم همین‌جا بفرست "
            "(باید خودِ ایموجی پریمیوم باشه، نه یه ایموجی معمولی؛ می‌تونی چند تا رو "
            "پشت‌سرهم هم بفرستی، هرکدوم رو جدا ثبت می‌کنم).",
            reply_markup=admin_cancel_nav_kb())
    await call.answer()


@router.message(AdminStates.set_premium_emoji)
@_manage_only
async def setemoji_do(message: Message, state: FSMContext):
    entities = message.entities or []
    custom_ones = [e for e in entities if e.type == "custom_emoji"]
    if not custom_ones or not message.text:
        await _advance(
            message, state,
            "❌ این یک ایموجی پریمیوم نبود (یا اکانت فرستنده Premium نداره). "
            "دوباره همون ایموجی پریمیوم رو بفرست، یا /cancel برای انصراف.")
        return
    saved = []
    # offsetهای entity تلگرام بر حسب واحد UTF-16 هستند، نه ایندکس پایتون.
    utf16 = message.text.encode("utf-16-le")
    for ent in custom_ones:
        raw = utf16[ent.offset * 2:(ent.offset + ent.length) * 2]
        char = raw.decode("utf-16-le", errors="ignore")
        try:
            register_emoji(char, ent.custom_emoji_id)
        except ValueError:
            continue
        saved.append(char)
        log_action(message.from_user.id, "set_premium_emoji", f"{char}={ent.custom_emoji_id}")
    if not saved:
        await _advance(message, state,
                       "❌ ایموجی معتبری ثبت نشد. دوباره همان ایموجی پریمیوم را بفرستید، یا /cancel.")
        return
    await _advance(message, state,
                   f"✅ ثبت شد: {' '.join(saved)}\nمی‌تونی ایموجی بعدی رو هم بفرستی، یا /cancel برای پایان.")


@router.callback_query(F.data.startswith("delemojiN:"))
@_manage_only
async def delemoji(call: CallbackQuery):
    try:
        parts = call.data.split(":")
        idx = int(parts[1])
        page = int(parts[2]) if len(parts) > 2 else 0
    except (ValueError, IndexError):
        await call.answer("نامعتبر", show_alert=True)
        return
    items = list(get_registered_emojis().items())
    if not (0 <= idx < len(items)):
        await call.answer("قبلاً حذف شده.", show_alert=True)
        await _render_premium_emoji_menu(call)
        return
    char = items[idx][0]
    unregister_emoji(char)
    log_action(call.from_user.id, "del_premium_emoji", char)
    await call.answer(f"{char} پاک شد.", show_alert=True)
    await _render_premium_emoji_menu(call, page)


async def _broadcast_bot_online(bot: Bot) -> None:
    """ارسال پیام همگانی «ربات روشن شد» به تمام کاربران غیربن‌شده."""
    with get_session() as s:
        ids = [u.tg_id for u in s.query(User).filter_by(is_banned=False).all()]
    msg = (
        "✅ ربات دوباره فعال شد!\n"
        "هم‌اکنون آماده‌ی ارائه‌ی خدمات هستیم. 🙏"
    )
    for uid in ids:
        try:
            await bot.send_message(uid, msg)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            try:
                await bot.send_message(uid, msg)
            except Exception:
                pass
        except Exception:
            pass
        await asyncio.sleep(0.05)


@router.callback_query(F.data.startswith("setbiz:"))
@_manage_only
async def setbiz_start(call: CallbackQuery, state: FSMContext):
    key = call.data.split(":", 1)[1]
    if key not in EDITABLE_KEYS:
        await call.answer("نامعتبر", show_alert=True)
        return
    await state.set_state(AdminStates.set_biz)
    await state.update_data(biz_key=key, ui_msg_id=call.message.message_id)
    extra = ""
    if key == "sub_announce":
        extra = ("\n(متنی که بالای لیست کانفیگ‌ها داخل اپ کاربر دیده می‌شود. "
                 "اگر {name} بنویسید نام اشتراک همان‌جا می‌نشیند، وگرنه در "
                 "انتها اضافه می‌شود. خالی‌کردن با - متن پیش‌فرض را برمی‌گرداند.)")
    elif key == "force_channels":
        extra = "\n(چند کانال را با کاما جدا کنید، بدون @ — مثال: ch1,ch2)"
    elif key == "receipt_channel_id":
        extra = ("\n(آیدی عددی کانال یا گروه — برای کانال/سوپرگروه حتماً باید با "
                  "-100 شروع شود، مثلاً: -1001234567890. ربات باید عضو و ادمین "
                  "همان کانال/گروه باشد. بعد از ثبت، خودم یک پیام تست می‌فرستم.)")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("❌ انصراف", style=DANGER, callback_data="state:cancel")]])
    txt = (f"مقدار جدید برای «{LABELS[key]}» را بفرستید{extra}.\n"
           "برای خالی‌کردن، یک خط تیره بفرستید: -")
    try:
        await call.message.edit_text(txt, reply_markup=kb)
    except Exception:
        await call.message.answer(txt, reply_markup=kb)
    await call.answer()


@router.message(AdminStates.set_biz)
@_manage_only
async def setbiz_do(message: Message, state: FSMContext):
    data = await state.get_data()
    key = data.get("biz_key")
    if not key or key not in EDITABLE_KEYS:
        await state.clear()
        await _advance(message, state, "منقضی شد، دوباره تلاش کنید.",
                       reply_markup=admin_nav_kb("adm:settings",
                                                "🔙 تنظیمات"))
        return
    if not _require_text(message):
        await _advance(message, state,
                       "⚠️ مقدار جدید را متنی بفرستید (برای خالی‌کردن: -).",
                       reply_markup=admin_cancel_nav_kb())
        return
    val = (message.text or "").strip()
    if val == "-":
        val = ""
    # برای یوزرنیم‌ها @ ابتدایی را حذف کن
    if key in ("support_username",):
        val = val.lstrip("@")

    if key == "receipt_channel_id" and val:
        try:
            channel_id = int(val)
        except ValueError:
            await _advance(
                message, state,
                "❌ این یک آیدی عددی معتبر نیست. باید فقط عدد باشد "
                "(برای کانال/سوپرگروه با -100 شروع می‌شود، مثلاً -1001234567890).",
                reply_markup=admin_cancel_nav_kb())
            return
        set_biz(key, val)
        log_action(message.from_user.id, "set_biz", f"{key}={val[:40]}")
        try:
            await message.bot.send_message(
                channel_id, "✅ این پیام تست است — این کانال/گروه برای دریافت "
                "فیش‌های پرداخت تنظیم شد.")
            text, kb = _settings_group_content(
                _group_of_key(key),
                f"✅ «{LABELS[key]}» ثبت شد و پیام تست با موفقیت به آن ارسال شد.")
            await _advance(message, state, text, reply_markup=kb)
        except Exception as e:
            text, kb = _settings_group_content(
                _group_of_key(key),
                f"⚠️ «{LABELS[key]}» ذخیره شد، اما پیام تست نرسید:\n<code>{esc(str(e))}</code>\n"
                "یعنی فیش‌ها هم به همین دلیل نمی‌رسند. مطمئن شو ربات توی همین "
                "کانال/گروه عضو و ادمین است.")
            await _advance(message, state, text, reply_markup=kb,
                           parse_mode="HTML")
        await state.clear()
        return

    set_biz(key, val)
    log_action(message.from_user.id, "set_biz", f"{key}={val[:40]}")
    # مستقیم برگرد به صفحه‌ی همان گروه با مقدار جدید — بدون /start.
    text, kb = _settings_group_content(
        _group_of_key(key), f"✅ «{LABELS[key]}» به‌روزرسانی شد.")
    await _advance(message, state, text, reply_markup=kb)
    await state.clear()


# ============ بازیابی از بکاپ ============
@router.callback_query(F.data == "adm:restore")
@_owner_only
async def adm_restore(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.restore_wait)
    await call.message.answer(
        "♻️ بازیابی از بکاپ\n\n"
        "فایل بکاپ را همین‌جا به‌صورت «سند/Document» ارسال کنید:\n"
        "• برای دیتابیس SQLite: فایل `.db` (همان فایلی که ربات به‌عنوان بکاپ می‌فرستد)\n"
        "• برای MySQL: فایل دامپ `.sql`\n\n"
        "⚠️ توجه: بازیابی، داده‌های فعلی (کیف‌پول، پلن‌ها، پنل‌ها، سرویس‌ها و...) را با "
        "داده‌های داخل بکاپ جایگزین می‌کند. ابتدا یک بکاپ از وضعیت فعلی برای شما ارسال می‌شود.",
        parse_mode=None, reply_markup=admin_cancel_nav_kb())
    await call.answer()


@router.message(AdminStates.restore_wait, F.document)
@_owner_only
async def adm_restore_receive(message: Message, state: FSMContext):
    import tempfile

    doc = message.document
    fname = (doc.file_name or "backup").lower()
    suffix = ".sql" if fname.endswith(".sql") else ".db"
    tmp_path = tempfile.mktemp(prefix="restore_", suffix=suffix)
    try:
        await message.bot.download(doc, destination=tmp_path)
    except Exception as e:
        await state.clear()
        await message.answer(f"❌ دریافت فایل ناموفق بود: {e}", parse_mode=None)
        return

    # تشخیص نوع فایل و خلاصه
    from app.services import backup_restore as br
    if br.is_sqlite_file(tmp_path):
        kind = "sqlite"
        try:
            counts = br.inspect_sqlite(tmp_path)
        except Exception as e:
            await state.clear()
            await message.answer(f"❌ فایل بکاپ SQLite خوانده نشد: {e}", parse_mode=None)
            return
        labels = {"users": "👥 کاربران", "panels": "🖥 پنل‌ها", "plans": "📦 پلن‌ها",
                  "services": "🧩 سرویس‌ها", "transactions": "💳 تراکنش‌ها",
                  "discount_codes": "🎟 کدهای تخفیف", "tickets": "🎫 تیکت‌ها",
                  "settings": "⚙️ تنظیمات"}
        lines = ["🔎 محتوای بکاپ:"]
        for k, lab in labels.items():
            if k in counts:
                lines.append(f"{lab}: {counts[k]}")
        summary = "\n".join(lines)
    elif fname.endswith(".sql"):
        kind = "sql"
        summary = "🔎 فایل دامپ MySQL (.sql) دریافت شد."
    else:
        await state.clear()
        await message.answer("❌ فایل معتبر نیست. باید فایل بکاپ SQLite (.db) یا دامپ MySQL (.sql) باشد.")
        return

    await state.update_data(restore_path=tmp_path, restore_kind=kind)
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        ikb("✅ تأیید و بازیابی", style=SUCCESS, callback_data="restore:yes"),
        ikb("❌ انصراف", style=DANGER, callback_data="restore:no"),
    ]])
    await message.answer(
        summary + "\n\n⚠️ با تأیید، داده‌های فعلی با این بکاپ جایگزین می‌شوند. ادامه می‌دهید؟",
        reply_markup=kb)


@router.message(AdminStates.restore_wait)
@_owner_only
async def adm_restore_need_file(message: Message):
    await message.answer("لطفاً فایل بکاپ را به‌صورت «سند/Document» ارسال کنید "
                         "(.db برای SQLite یا .sql برای MySQL).")


@router.callback_query(F.data == "restore:no")
@_owner_only
async def adm_restore_cancel(call: CallbackQuery, state: FSMContext):
    import os
    data = await state.get_data()
    path = data.get("restore_path")
    await state.clear()
    if path:
        try:
            os.remove(path)
        except OSError:
            pass
    await call.message.edit_text("بازیابی لغو شد.")
    await call.answer()


@router.callback_query(F.data == "restore:yes")
@_owner_only
async def adm_restore_apply(call: CallbackQuery, state: FSMContext):
    import os
    data = await state.get_data()
    path = data.get("restore_path")
    kind = data.get("restore_kind")
    if not path or not os.path.exists(path):
        await state.clear()
        await call.answer("فایل منقضی شد، دوباره تلاش کنید", show_alert=True)
        return
    await call.answer("در حال بازیابی…")

    # بکاپ ایمنی از وضعیت فعلی اجباری است: اگر ساخته/ارسال نشود، بازیابی
    # متوقف می‌شود (قبلاً خطا بلعیده می‌شد و داده‌ی فعلی بدون راه برگشت
    # جایگزین می‌شد). do_backup در موفقیت last_backup_at را به‌روز می‌کند؛
    # تغییر نکردنش یعنی بکاپ انجام نشده است.
    from app.scheduler import do_backup
    backup_before = get_setting("last_backup_at", "")
    try:
        await call.message.answer("💾 ابتدا بکاپ ایمنی از وضعیت فعلی ارسال می‌شود…")
        await do_backup(call.bot, call.from_user.id)
    except Exception as e:
        await call.message.answer(
            f"❌ بکاپ ایمنی ناموفق بود و بازیابی متوقف شد:\n{e}\n"
            "مشکل بکاپ را حل کنید و دوباره «تأیید و بازیابی» را بزنید.",
            parse_mode=None)
        return
    if get_setting("last_backup_at", "") == backup_before:
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            ikb("✅ تلاش دوباره برای بازیابی", style=SUCCESS, callback_data="restore:yes"),
            ikb("❌ انصراف", style=DANGER, callback_data="restore:no"),
        ]])
        await call.message.answer(
            "❌ بکاپ ایمنی ساخته/ارسال نشد و بازیابی متوقف شد تا داده‌ی "
            "فعلی بدون راه برگشت از بین نرود. مشکل بکاپ را حل کنید و "
            "دوباره تلاش کنید.", reply_markup=kb)
        return
    await state.clear()

    from app.services import backup_restore as br
    try:
        if kind == "sqlite":
            restored = br.restore_from_sqlite_file(path)
            lines = ["✅ بازیابی با موفقیت انجام شد.\n\nردیف‌های بازیابی‌شده:"]
            nice = {"users": "👥 کاربران", "panels": "🖥 پنل‌ها", "plans": "📦 پلن‌ها",
                    "services": "🧩 سرویس‌ها", "transactions": "💳 تراکنش‌ها",
                    "discount_codes": "🎟 تخفیف‌ها", "tickets": "🎫 تیکت‌ها",
                    "settings": "⚙️ تنظیمات"}
            for k, lab in nice.items():
                if k in restored:
                    lines.append(f"{lab}: {restored[k]}")
            await call.message.answer("\n".join(lines))
        else:
            br.restore_from_sql_dump(path)
            await call.message.answer("✅ بازیابی دامپ MySQL با موفقیت انجام شد.")
        log_action(call.from_user.id, "restore", kind)
    except Exception as e:
        await call.message.answer(f"❌ خطا در بازیابی:\n{e}", parse_mode=None)
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


# ============ حالت فروش (sale mode) — بخش C ============

@router.callback_query(F.data == "adm:salemode")
@_manage_only
async def adm_salemode_show(call: CallbackQuery):
    from app.services.settings_store import sale_mode
    cur = sale_mode()
    _modes = {
        "plan":   "📦 پلن ثابت",
        "volume": "⚖️ گیگ آزاد",
        "both":   "🔀 هر دو (کاربر انتخاب می‌کند)",
    }
    rows = []
    for key, label in _modes.items():
        tick = " ✅" if cur == key else ""
        rows.append([ikb(label + tick, style=SUCCESS if cur == key else PRIMARY,
                         callback_data=f"adm:salemode:{key}")])
    rows.append([ikb("🔙 بازگشت", style=PRIMARY, callback_data="adm:settings")])
    mode_label = _modes.get(cur, cur)
    await call.message.edit_text(
        f"⚙️ حالت فروش فعلی: <b>{esc(mode_label)}</b>\n\n"
        "یکی از حالت‌ها را انتخاب کنید:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        parse_mode="HTML")
    await call.answer()


@router.callback_query(F.data.startswith("adm:salemode:"))
@_manage_only
async def adm_salemode_set(call: CallbackQuery):
    from app.database.db import set_setting as _db_set
    mode = call.data.split(":")[2]
    if mode not in ("plan", "volume", "both"):
        await call.answer("نامعتبر", show_alert=True)
        return
    _db_set("sale_mode", mode)
    log_action(call.from_user.id, "set_sale_mode", mode)
    labels = {"plan": "پلن ثابت", "volume": "گیگ آزاد", "both": "هر دو"}
    await call.answer(f"✅ حالت فروش: «{labels[mode]}» تنظیم شد.", show_alert=True)
    await adm_salemode_show(call)


# ============ مدیریت ادمین‌ها (بخش F) ============

def _admins_menu_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb("➕ افزودن ادمین", style=SUCCESS, callback_data="adm:admins:add")],
        [ikb("🗑 حذف ادمین", style=DANGER, callback_data="adm:admins:remove")],
        [ikb("🔄 تغییر نقش", style=PRIMARY, callback_data="adm:admins:changerole")],
        [ikb("🔙 بازگشت", style=PRIMARY, callback_data="adm:back")],
    ])


@router.callback_query(F.data == "adm:admins")
@_owner_only
async def adm_admins(call: CallbackQuery):
    admins = repo.list_admins()
    if admins:
        lines = [f"• {tg_id} — {role}" for tg_id, role in admins]
        lst = "\n".join(lines)
    else:
        lst = "—"
    await call.message.edit_text(
        t("adm_admins_title", "fa", list=lst),
        reply_markup=_admins_menu_kb())
    await call.answer()


@router.callback_query(F.data == "adm:admins:add")
@_owner_only
async def adm_admins_add_start(call: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.manage_admin_id)
    await state.update_data(admin_action="add")
    roles_kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("🔑 ادمین کامل (full)", style=PRIMARY, callback_data="adm:newrole:full")],
        [ikb("🎧 پشتیبانی (support)", style=PRIMARY, callback_data="adm:newrole:support")],
        [ikb("❌ انصراف", style=DANGER, callback_data="adm:admins")],
    ])
    await call.message.edit_text(
        "نقش ادمین جدید را انتخاب کنید:", reply_markup=roles_kb)
    await call.answer()


@router.callback_query(F.data.startswith("adm:newrole:"), AdminStates.manage_admin_id)
@_owner_only
async def adm_admins_role_chosen(call: CallbackQuery, state: FSMContext):
    role = call.data.split(":")[2]
    await state.update_data(new_role=role, ui_msg_id=call.message.message_id)
    await call.message.edit_text(
        f"آیدی عددی تلگرام کاربر جدید را ارسال کنید (نقش: {role}):",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [ikb("❌ انصراف", style=DANGER, callback_data="adm:admins")]
        ]))
    await call.answer()


@router.message(AdminStates.manage_admin_id)
@_owner_only
async def adm_admins_id_received(message: Message, state: FSMContext):
    data = await state.get_data()
    action = data.get("admin_action")
    text = (message.text or "").strip()

    if not text.lstrip("-").isdigit():
        await _advance(message, state, "لطفاً یک آیدی عددی معتبر وارد کنید:")
        return

    tg_id = int(text)

    if action == "add":
        role = data.get("new_role", "support")
        repo.set_admin_role(tg_id, role)
        log_action(message.from_user.id, "add_admin", f"{tg_id}:{role}")
        await _advance(message, state, t("adm_admin_added", "fa", tg_id=tg_id, role=role))

    elif action == "remove":
        repo.set_admin_role(tg_id, None)
        log_action(message.from_user.id, "remove_admin", str(tg_id))
        await _advance(message, state, t("adm_admin_removed", "fa", tg_id=tg_id))

    elif action == "changerole":
        new_role = data.get("new_role", "support")
        repo.set_admin_role(tg_id, new_role)
        log_action(message.from_user.id, "change_admin_role", f"{tg_id}:{new_role}")
        await _advance(message, state, t("adm_role_changed", "fa", tg_id=tg_id, role=new_role))

    await state.clear()


@router.callback_query(F.data == "adm:admins:remove")
@_owner_only
async def adm_admins_remove_start(call: CallbackQuery, state: FSMContext):
    admins = repo.list_admins()
    if not admins:
        await call.answer("ادمینی برای حذف وجود ندارد.", show_alert=True)
        return
    rows = [
        [ikb(f"🗑 {tg_id} ({role})", style=PRIMARY, callback_data=f"adm:admins:doremove:{tg_id}")]
        for tg_id, role in admins
    ]
    rows.append([ikb("❌ انصراف", style=DANGER, callback_data="adm:admins")])
    await call.message.edit_text("کدام ادمین را حذف کنیم؟",
                                 reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("adm:admins:doremove:"))
@_owner_only
async def adm_admins_do_remove(call: CallbackQuery):
    tg_id = int(call.data.split(":")[3])
    repo.set_admin_role(tg_id, None)
    log_action(call.from_user.id, "remove_admin", str(tg_id))
    await call.answer(t("adm_admin_removed", "fa", tg_id=tg_id), show_alert=True)
    await adm_admins(call)


@router.callback_query(F.data == "adm:admins:changerole")
@_owner_only
async def adm_admins_changerole_start(call: CallbackQuery, state: FSMContext):
    admins = repo.list_admins()
    if not admins:
        await call.answer("ادمینی موجود نیست.", show_alert=True)
        return
    rows = [
        [ikb(f"✏️ {tg_id} ({role})", style=PRIMARY, callback_data=f"adm:admins:picktarget:{tg_id}")]
        for tg_id, role in admins
    ]
    rows.append([ikb("❌ انصراف", style=DANGER, callback_data="adm:admins")])
    await call.message.edit_text("نقش کدام ادمین را تغییر دهیم؟",
                                 reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("adm:admins:picktarget:"))
@_owner_only
async def adm_admins_picktarget(call: CallbackQuery, state: FSMContext):
    tg_id = int(call.data.split(":")[3])
    rows = [
        [ikb("🔑 ادمین کامل", style=PRIMARY, callback_data=f"adm:admins:setrole:{tg_id}:full")],
        [ikb("🎧 پشتیبانی", style=PRIMARY, callback_data=f"adm:admins:setrole:{tg_id}:support")],
        [ikb("❌ انصراف", style=DANGER, callback_data="adm:admins")],
    ]
    await call.message.edit_text(f"نقش جدید برای {tg_id} را انتخاب کنید:",
                                 reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


@router.callback_query(F.data.startswith("adm:admins:setrole:"))
@_owner_only
async def adm_admins_setrole(call: CallbackQuery):
    parts = call.data.split(":")
    tg_id = int(parts[3])
    role = parts[4]
    repo.set_admin_role(tg_id, role)
    log_action(call.from_user.id, "change_admin_role", f"{tg_id}:{role}")
    await call.answer(t("adm_role_changed", "fa", tg_id=tg_id, role=role), show_alert=True)
    await adm_admins(call)
