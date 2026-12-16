# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""زمان‌بند: قطع/حذف منقضی‌ها، اعلان‌ها، بکاپ خودکار، پیام زمان‌بندی‌شده"""
from __future__ import annotations

import datetime as dt
import os
import sqlite3

from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter
from aiogram.types import FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup
from app.keyboards.styled import DANGER, PRIMARY, SUCCESS, ikb
from apscheduler.schedulers.asyncio import AsyncIOScheduler

import asyncio

from app.config import settings
from app.database.db import get_session, get_setting, set_setting
from app.database.models import Panel, Plan, Service, User
from app.services import pricing, provisioning, ton, wallet
from app.utils.helpers import days_until, human_bytes, format_toman, progress_bar
from app.utils.premium_emoji import pemoji

scheduler = AsyncIOScheduler(timezone="UTC")
_bot: Bot | None = None


def _quick_renew_kb(sid: int, lang: str, label_fa: str, label_en: str) -> InlineKeyboardMarkup:
    """کیبورد یک‌دکمه‌ای «تمدید سریع» با متن دلخواه؛ برای اعلان‌های انقضا/اتمام حجم
    (این کیبورد در چند نقطه‌ی مختلف تکرار می‌شد، حالا یک‌جا ساخته می‌شود)."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        ikb(label_fa if lang == "fa" else label_en, style=SUCCESS,
            callback_data=f"svc_quick_renew:{sid}"),
    ]])


def setup_scheduler(bot: Bot) -> None:
    global _bot
    _bot = bot

    # ⚠️ نکته‌ی مهم برای هر جاب جدیدی که بعداً اضافه می‌کنید: تابع async را
    # مستقیماً (بدون lambda) به add_job بدهید و آرگومان‌ها را با args=/kwargs=
    # جدا پاس بدهید. اگر به‌جایش از `lambda: some_async_func(x)` استفاده کنید،
    # AsyncIOScheduler چون خودِ lambda را sync تشخیص می‌دهد، آن را صدا می‌زند
    # ولی هرگز await نمی‌کند — یعنی بدنه‌ی تابع async اصلاً اجرا نمی‌شود (فقط
    # یک coroutine بلااستفاده ساخته و دور انداخته می‌شود؛ در لاگ هم با هشدار
    # "coroutine ... was never awaited" مشخص می‌شود). این باگ قبلاً هفت جاب
    # زیر را بی‌اثر کرده بود؛ همگی به الگوی صحیح (تابع مستقیم + args/kwargs)
    # اصلاح شدند.

    # هر چند دقیقه (پیش‌فرض ۵): قطع سرویس‌های منقضی + یک اجرای فوری هنگام بالا آمدن ربات
    scheduler.add_job(_expire_check,
                      "interval", minutes=max(1, settings.EXPIRE_CHECK_MINUTES),
                      id="expire_disable", args=[bot],
                      next_run_time=dt.datetime.now(dt.timezone.utc))
    # هر روز ۳ بامداد: حذف کامل سرویس‌هایی که مهلت ۷روزه‌ی بعد از انقضا را
    # رد کرده‌اند. جاب حذف هیچ‌وقت بلافاصله هنگام بالا آمدن ربات اجرا
    # نمی‌شود (اولین اجرا با تأخیر) تا ری‌استارت/دیپلوی باعث حذف ناگهانی نشود.
    scheduler.add_job(provisioning.disable_or_delete_expired,
                      "cron", hour=3, id="expire_delete",
                      kwargs={"delete": True},
                      next_run_time=dt.datetime.now(dt.timezone.utc)
                      + dt.timedelta(minutes=30))
    # تست‌های رایگان هم همان مهلت را دارند؛ جابشان هر ۳۰ دقیقه است ولی
    # اولین اجرایش بعد از بالا آمدن ربات با تأخیر است.
    scheduler.add_job(provisioning.disable_or_delete_expired,
                      "interval", minutes=30, id="expire_delete_trials",
                      kwargs={"delete": True, "trial_only": True},
                      next_run_time=dt.datetime.now(dt.timezone.utc)
                      + dt.timedelta(minutes=15))
    # هر ۶ ساعت: بررسی اعلان حجم و انقضا
    scheduler.add_job(check_notifications, "interval", hours=6, id="notify", args=[bot])
    # بکاپ خودکار
    scheduler.add_job(do_backup, "interval",
                      hours=settings.BACKUP_INTERVAL_HOURS, id="backup", args=[bot])
    # به‌روزرسانی دوره‌ای نرخ‌های ارز از CoinGecko (TON) و بیت‌پین (دلار/تومان)
    scheduler.add_job(pricing.refresh_rates, "interval",
                      minutes=max(1, settings.PRICE_REFRESH_MINUTES), id="price_refresh")
    # تأیید خودکار پرداخت‌های TON در انتظار (بررسی روی بلاکچین)
    scheduler.add_job(ton.poll_pending, "interval",
                      minutes=max(1, settings.TON_CHECK_MINUTES), id="ton_poll", args=[bot])
    # گزارش هفتگی مصرف — هر دوشنبه ساعت ۹ صبح UTC
    scheduler.add_job(weekly_traffic_report,
                      "cron", day_of_week="mon", hour=9, id="weekly_report", args=[bot])
    # هشدار پر شدن ظرفیت پنل‌ها — هر ۳۰ دقیقه
    scheduler.add_job(check_panel_capacity, "interval",
                      minutes=30, id="panel_capacity", args=[bot])
    # عکس‌لحظه‌ی مصرف هر سرویس فعال — برای نمودار روند روزانه‌ی صفحه‌ی وب ساب
    # هوشمند (هر ۶ ساعت کافیست؛ چگالی بیشتر فایده‌ی چندانی برای نمودار روزانه
    # ندارد و فقط فشار بی‌مورد روی پنل‌ها می‌زند)
    scheduler.add_job(provisioning.snapshot_traffic_all, "interval",
                      hours=6, id="traffic_snapshot",
                      next_run_time=dt.datetime.now(dt.timezone.utc))

    scheduler.start()

    # یک‌بار همان ابتدای کار نرخ‌ها را بگیر تا کش پر شود
    try:
        asyncio.get_event_loop().create_task(pricing.refresh_rates())
    except Exception:
        pass


# ───────────────────── بررسی انقضا با تمدید خودکار ─────────────────────

async def _expire_check(bot: Bot) -> None:
    """قطع سرویس‌های منقضی — ابتدا تمدید خودکار برای واجدین شرط، سپس قطع بقیه."""
    now = dt.datetime.now(dt.timezone.utc)
    with get_session() as s:
        services = s.query(Service).filter(Service.status == "active").all()
        # فقط سرویس‌هایی که auto_renew دارند و plan_id دارند
        candidates = []
        for svc in services:
            exp = svc.expire_at
            if exp and exp.tzinfo is None:
                exp = exp.replace(tzinfo=dt.timezone.utc)
            if exp and exp < now and bool(getattr(svc, "auto_renew", False)) and svc.plan_id:
                candidates.append((svc.id, svc.user_id))
        user_map = {u.id: (u.tg_id, u.lang or "fa") for u in s.query(User).all()}

    # ابتدا: تمدید خودکار — اگر موفق شد، سرویس دوباره "active" می‌شود
    for sid, uid in candidates:
        tg_lang = user_map.get(uid)
        if not tg_lang:
            continue
        tg_id, lang = tg_lang
        await _try_auto_renew(bot, sid, tg_id, lang)

    # سپس: قطع تمام سرویس‌هایی که هنوز منقضی هستند (auto_renew نداشتند یا ناموفق بود)
    await provisioning.disable_or_delete_expired(delete=False)


async def _try_auto_renew(bot: Bot, sid: int, tg_id: int, lang: str) -> bool:
    """تلاش برای تمدید خودکار سرویس از کیف‌پول. خروجی: آیا موفق شد؟
    کل مسیر (چک تکراری + کسر + تمدید) زیر قفل per-service است تا تمدید
    خودکار همزمان دو بار کسر/تمدید نکند."""
    async with provisioning.service_lock(sid):
        return await _try_auto_renew_locked(bot, sid, tg_id, lang)


async def _try_auto_renew_locked(bot: Bot, sid: int, tg_id: int, lang: str) -> bool:
    if provisioning.recently_auto_renewed(sid):
        return True  # همین چرخه قبلاً تمدید شده؛ دوباره کسر نکن
    with get_session() as s:
        svc = s.query(Service).filter_by(id=sid).first()
        plan = s.query(Plan).filter_by(id=svc.plan_id).first() if svc and svc.plan_id else None
        if not svc or not plan:
            return False
        price = plan.price
        title = plan.title
        remark = svc.remark

    if not wallet.deduct(tg_id, price, description=f"تمدید خودکار {title}"):
        # موجودی کافی نیست — اطلاع بده و برگرد
        if bot:
            try:
                bal = wallet.get_balance(tg_id)
                needed = max(0, price - bal)
                charge_kb = InlineKeyboardMarkup(inline_keyboard=[[
                    ikb("💳 شارژ کیف‌پول" if lang == "fa" else "💳 Top Up Wallet",
                        style=SUCCESS, callback_data="wallet:charge"),
                    ikb("🔄 تمدید دستی" if lang == "fa" else "🔄 Manual Renew",
                        style=PRIMARY, callback_data=f"svc_renew:{sid}"),
                ]])
                msg = (
                    f"{pemoji('warning')} تمدید خودکار سرویس «{remark}» ناموفق بود.\n\n"
                    f"💰 موجودی: {format_toman(bal)} | کمبود: {format_toman(needed)}\n\n"
                    f"لطفاً کیف‌پول را شارژ کنید تا سرویس منقضی نشود."
                    if lang == "fa" else
                    f"{pemoji('warning')} Auto-renew failed for «{remark}».\n\n"
                    f"💰 Balance: {format_toman(bal)} | Needed: {format_toman(needed)}\n\n"
                    f"Please top up your wallet to prevent expiry."
                )
                await bot.send_message(tg_id, msg, reply_markup=charge_kb)
            except Exception:
                pass
        return False

    try:
        await provisioning.renew_service(sid, source="auto", _already_locked=True)
        if bot:
            try:
                await bot.send_message(
                    tg_id,
                    f"{pemoji('success')} سرویس «{remark}» به‌صورت خودکار تمدید شد.\n"
                    f"💳 {format_toman(price)} از کیف‌پول کسر شد."
                    if lang == "fa" else
                    f"{pemoji('success')} Service «{remark}» was auto-renewed.\n"
                    f"💳 {format_toman(price)} deducted from your wallet."
                )
            except Exception:
                pass
        return True
    except Exception as e:
        # پنل خطا داد — وجه را برگردان
        wallet.add_balance(tg_id, price, kind="refund",
                           description=f"بازگشت وجه تمدید خودکار ناموفق: {e}")
        if bot:
            try:
                await bot.send_message(
                    tg_id,
                    f"{pemoji('error')} تمدید خودکار «{remark}» به خطا خورد (وجه بازگشت داده شد)."
                    if lang == "fa" else
                    f"{pemoji('error')} Auto-renew of «{remark}» failed (amount refunded)."
                )
            except Exception:
                pass
        return False


# ───────────────────── اعلان انقضا و حجم ─────────────────────

async def check_notifications(bot: Bot | None = None) -> None:
    """اعلان نزدیک شدن به انقضا (با دکمه‌ی مستقیم تمدید) و اتمام حجم"""
    _b = bot or _bot
    if not _b:
        return
    with get_session() as s:
        services = s.query(Service).filter_by(status="active").all()
        rows = []
        for svc in services:
            plan_price = 0.0
            if svc.plan_id:
                plan = s.query(Plan).filter_by(id=svc.plan_id).first()
                plan_price = float(plan.price) if plan else 0.0
            rows.append((
                svc.id, svc.user_id, svc.remark, svc.expire_at,
                svc.notified_traffic, svc.notified_expiry,
                bool(getattr(svc, "auto_renew", False)),
                svc.plan_id, plan_price,
            ))
        user_map = {u.id: (u.tg_id, u.lang or "fa") for u in s.query(User).all()}

    renewed_sids: set[int] = set()
    # اعلان انقضا (۳ روز مانده)
    for sid, uid, remark, expire_at, n_traffic, n_expiry, auto_renew, plan_id, plan_price in rows:
        tg_id_lang = user_map.get(uid)
        if not tg_id_lang:
            continue
        tg_id, lang = tg_id_lang

        if expire_at and not n_expiry:
            d = days_until(expire_at)
            from app.services.settings_store import notify_days_before
            if d <= notify_days_before():
                # اگر تمدید خودکار فعال است و موجودی کافی دارد، همین الان تمدید کن
                if auto_renew and plan_id and plan_price > 0:
                    bal = wallet.get_balance(tg_id)
                    if bal >= plan_price:
                        renewed = await _try_auto_renew(_b, sid, tg_id, lang)
                        if renewed:
                            # renew_service پرچم‌ها را ریست کرده؛ notified را
                            # True نکن وگرنه اعلان چرخه‌ی بعد هیچ‌وقت نمی‌رود.
                            renewed_sids.add(sid)
                            continue

                # ارسال اعلان با دکمه‌ی مستقیم تمدید؛ پرچم فقط بعد از ارسال موفق
                sent = False
                try:
                    if plan_id:
                        # سرویس دارای پلن: دکمه‌ی تمدید مستقیم
                        renew_kb = _quick_renew_kb(sid, lang, "🔄 تمدید کن", "🔄 Renew Now")
                        msg = (
                            f"{pemoji('expiring')} سرویس «{remark}» تا {d} روز دیگر منقضی می‌شود.\n"
                            f"برای تمدید روی دکمه‌ی زیر بزنید."
                            if lang == "fa" else
                            f"{pemoji('expiring')} Service «{remark}» expires in {d} day(s).\n"
                            f"Tap below to renew."
                        )
                        await _b.send_message(tg_id, msg, reply_markup=renew_kb)
                    else:
                        # سرویس بدون پلن (trial/پاداش): فقط اطلاع
                        await _b.send_message(
                            tg_id,
                            f"{pemoji('expiring')} سرویس «{remark}» تا {d} روز دیگر منقضی می‌شود."
                            if lang == "fa" else
                            f"{pemoji('expiring')} Service «{remark}» expires in {d} day(s)."
                        )
                    sent = True
                except Exception:
                    pass
                if sent:
                    with get_session() as s:
                        svc = s.query(Service).filter_by(id=sid).first()
                        if svc:
                            svc.notified_expiry = True

    # اعلان حجم (کمتر از ۱۰٪) — رفرش ترافیک همه‌ی سرویس‌ها به‌صورت موازی
    pending = [
        (sid, uid, remark, plan_id)
        for sid, uid, remark, expire_at, n_traffic, n_expiry, ar, plan_id, plan_price in rows
        if not n_traffic and sid not in renewed_sids and user_map.get(uid)
    ]
    if pending:
        results = await asyncio.gather(
            *[provisioning.refresh_traffic(sid) for sid, _, _, _ in pending],
            return_exceptions=True,
        )
        for (sid, uid, remark, plan_id), traffic in zip(pending, results):
            if isinstance(traffic, Exception) or not traffic or not traffic["total"]:
                continue
            tg_id_lang = user_map.get(uid)
            if not tg_id_lang:
                continue
            tg_id, lang = tg_id_lang
            remain_pct = (traffic["remain"] or 0) / traffic["total"] * 100
            if remain_pct <= 10:
                sent = False
                try:
                    bar = progress_bar(1 - (traffic["remain"] or 0) / traffic["total"])
                    msg = (
                        f"{pemoji('warning')} حجم سرویس «{remark}» رو به اتمام است\n"
                        f"{bar}\n"
                        f"باقی‌مانده: {human_bytes(traffic['remain'])}"
                        if lang == "fa" else
                        f"{pemoji('warning')} Service «{remark}» is almost out of data\n"
                        f"{bar}\n"
                        f"Remaining: {human_bytes(traffic['remain'])}"
                    )
                    if plan_id:
                        renew_kb = _quick_renew_kb(sid, lang, "🔄 تمدید سریع", "🔄 Quick Renew")
                        await _b.send_message(tg_id, msg, reply_markup=renew_kb)
                    else:
                        await _b.send_message(tg_id, msg)
                    sent = True
                except Exception:
                    pass
                if sent:
                    with get_session() as s:
                        svc = s.query(Service).filter_by(id=sid).first()
                        if svc:
                            svc.notified_traffic = True


# ───────────────────── گزارش هفتگی مصرف ─────────────────────

async def weekly_traffic_report(bot: Bot | None = None) -> None:
    """هر دوشنبه صبح: ارسال خلاصه‌ی مصرف هفته به تمام کاربران با سرویس فعال."""
    _b = bot or _bot
    if not _b:
        return
    with get_session() as s:
        services = s.query(Service).filter_by(status="active").all()
        rows = [(svc.id, svc.user_id, svc.remark, svc.plan_id) for svc in services]
        user_map = {u.id: (u.tg_id, u.lang or "fa") for u in s.query(User).all()}

    # گروه‌بندی بر اساس کاربر
    user_svcs: dict[int, list[tuple]] = {}
    for sid, uid, remark, plan_id in rows:
        user_svcs.setdefault(uid, []).append((sid, remark))

    for uid, svc_list in user_svcs.items():
        tg_id_lang = user_map.get(uid)
        if not tg_id_lang:
            continue
        tg_id, lang = tg_id_lang

        # رفرش ترافیک همه‌ی سرویس‌های این کاربر
        traffics = await asyncio.gather(
            *[provisioning.refresh_traffic(sid) for sid, _ in svc_list],
            return_exceptions=True,
        )

        lines = []
        for (sid, remark), traffic in zip(svc_list, traffics):
            if isinstance(traffic, Exception) or not traffic:
                continue
            used = human_bytes(traffic["used"])
            remain = human_bytes(traffic["remain"]) if traffic["remain"] is not None else "نامحدود"
            total = human_bytes(traffic["total"]) if traffic["total"] else "نامحدود"
            pct = int((traffic["remain"] or 0) / traffic["total"] * 100) if traffic["total"] else 100
            lines.append(f"• {remark}: {used} مصرف | باقی: {remain} از {total} ({pct}% مانده)")

        if not lines:
            continue
        try:
            header = (
                "📊 گزارش هفتگی مصرف سرویس‌های شما:\n\n"
                if lang == "fa" else
                "📊 Your weekly usage report:\n\n"
            )
            await _b.send_message(tg_id, header + "\n".join(lines))
            await asyncio.sleep(0.05)
        except Exception:
            pass


# ───────────────────── هشدار ظرفیت پنل ─────────────────────

CAPACITY_WARN_PCT = 90   # از این درصد به بالا هشدار می‌دهد
CAPACITY_CLEAR_PCT = 80  # زیر این درصد برگردد، هشدار قبلی ریست می‌شود (جلوگیری از نوسان)


async def check_panel_capacity(bot: Bot | None = None) -> None:
    """اگر ظرفیت یک پنل به آستانه‌ی هشدار برسد، یک‌بار به ادمین‌ها اطلاع می‌دهد
    (تا برسد به CAPACITY_CLEAR_PCT، دوباره اسپم نمی‌کند)."""
    _b = bot or _bot
    if not _b or not settings.ADMIN_IDS:
        return
    provisioning.recount_all_panels()
    with get_session() as s:
        panels = s.query(Panel).filter_by(is_active=True).all()
        rows = [(p.id, p.name, p.active_clients or 0, p.capacity or 0) for p in panels]

    for pid, name, active, capacity in rows:
        if capacity <= 0:
            continue
        pct = round(active / capacity * 100)
        key = f"panel_capacity_warned_{pid}"
        warned = get_setting(key, "0") == "1"

        if pct >= CAPACITY_WARN_PCT and not warned:
            text = (
                f"🟠 <b>هشدار ظرفیت پنل</b>\n"
                f"پنل «{name}» به <b>{pct}%</b> ظرفیت رسیده ({active}/{capacity}).\n"
                f"لطفاً ظرفیت را افزایش دهید یا پنل جدید اضافه کنید."
            )
            for admin_id in settings.ADMIN_IDS:
                try:
                    await _b.send_message(admin_id, text)
                except Exception:
                    pass
            set_setting(key, "1")
        elif pct < CAPACITY_CLEAR_PCT and warned:
            set_setting(key, "0")


# ───────────────────── بکاپ ─────────────────────

async def do_backup(bot: Bot, chat_id: int | None = None) -> None:
    """تهیه بکاپ از دیتابیس و ارسال به ادمین/محل تعیین‌شده"""
    target = chat_id
    if not target:
        if settings.BACKUP_CHAT_ID and settings.BACKUP_CHAT_ID.lstrip("-").isdigit():
            target = int(settings.BACKUP_CHAT_ID)
        elif settings.ADMIN_IDS:
            target = settings.ADMIN_IDS[0]
    if not target:
        return

    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    try:
        if settings.DATABASE_URL.startswith("sqlite"):
            src = settings.DATABASE_URL.replace("sqlite:///", "")
            if not os.path.exists(src):
                return
            dst = f"/tmp/backup_{ts}.db"
            # API رسمی بکاپ SQLite (نه کپی خام فایل): یک اسنپ‌شات کامل و سازگار
            # می‌سازد حتی اگر همان لحظه یک تراکنش دیگر در حال نوشتن باشد — و
            # چون کل فایل دیتابیس (شامل جدول settings با تمام کلیدها، از جمله
            # تنظیمات ایموجی پریمیوم) یک‌جا بکاپ می‌شود، چیزی جا نمی‌ماند.
            src_conn = sqlite3.connect(src)
            try:
                dst_conn = sqlite3.connect(dst)
                try:
                    src_conn.backup(dst_conn)
                finally:
                    dst_conn.close()
            finally:
                src_conn.close()
            await bot.send_document(target, FSInputFile(dst),
                                    caption=f"💾 بکاپ دیتابیس {ts}")
            os.remove(dst)
            set_setting("last_backup_at", dt.datetime.now(dt.timezone.utc).isoformat())
        else:
            # MySQL: ساخت فایل اعتبارنامه‌ی موقت از روی DATABASE_URL و پاس‌دادن صحیح به mysqldump.
            from urllib.parse import unquote, urlparse
            import tempfile

            u = urlparse(settings.DATABASE_URL)
            host = u.hostname or "localhost"
            port = u.port or 3306
            user = unquote(u.username or "")
            pwd = unquote(u.password or "")
            db_name = (u.path or "").lstrip("/")
            if not db_name:
                await bot.send_message(target, "❌ بکاپ MySQL: نام دیتابیس در DATABASE_URL یافت نشد.")
                return

            cnf_fd, cnf_path = tempfile.mkstemp(prefix="mysqlcnf_", suffix=".cnf")
            try:
                with os.fdopen(cnf_fd, "w") as f:
                    f.write("[client]\n")
                    f.write(f"host={host}\n")
                    f.write(f"port={port}\n")
                    f.write(f"user={user}\n")
                    f.write(f'password="{pwd}"\n')
                os.chmod(cnf_path, 0o600)
                dst = f"/tmp/backup_{ts}.sql"
                rc = os.system(
                    f"mysqldump --defaults-extra-file={cnf_path} "
                    f"--single-transaction --quick {db_name} > {dst} 2>/tmp/mysqldump_{ts}.err"
                )
                if rc == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0:
                    await bot.send_document(target, FSInputFile(dst),
                                            caption=f"💾 بکاپ دیتابیس {ts}")
                    os.remove(dst)
                    set_setting("last_backup_at", dt.datetime.now(dt.timezone.utc).isoformat())
                else:
                    err = ""
                    try:
                        with open(f"/tmp/mysqldump_{ts}.err") as ef:
                            err = ef.read()[:500]
                    except Exception:
                        pass
                    await bot.send_message(
                        target,
                        f"❌ بکاپ MySQL ناموفق بود (کد {rc}).\n{err or 'mysqldump روی سرور نصب است؟'}")
            finally:
                for p in (cnf_path, f"/tmp/mysqldump_{ts}.err"):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
    except Exception as e:
        try:
            await bot.send_message(target, f"❌ خطا در بکاپ: {e}")
        except Exception:
            pass


# ───────────────────── پیام همگانی زمان‌بندی‌شده ─────────────────────

def schedule_broadcast(bot: Bot, text: str, when: dt.datetime) -> None:
    """زمان‌بندی پیام همگانی"""
    async def _job():
        with get_session() as s:
            ids = [u.tg_id for u in s.query(User).filter_by(is_banned=False).all()]
        sent, failed = 0, 0
        for uid in ids:
            try:
                await bot.send_message(uid, text)
                sent += 1
            except TelegramRetryAfter as e:
                await asyncio.sleep(e.retry_after)
                try:
                    await bot.send_message(uid, text)
                    sent += 1
                except Exception:
                    failed += 1
            except Exception:
                failed += 1
            await asyncio.sleep(0.05)
    scheduler.add_job(_job, "date", run_date=when)
