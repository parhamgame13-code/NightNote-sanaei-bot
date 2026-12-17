# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""سرویس‌های من: نمایش، دریافت کانفیگ، تمدید، ارتقاء"""
from __future__ import annotations

import math

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from app.database.db import get_session
from app.database.models import Panel, Plan, Service, User
from app.handlers.states import ServiceStates
from app.keyboards.menus import (
    back_to_menu_kb,
    cancel_home_kb,
    config_picker_kb,
    delivery_kb,
    service_actions_kb,
    services_list_kb,
)
from app.keyboards.styled import DANGER, PRIMARY, SUCCESS, ikb
from app.services import discount, provisioning, repo, wallet
from app.utils.helpers import (
    code_html,
    config_delivery_text,
    esc,
    format_toman,
    human_bytes,
    jalali_or_iso,
    progress_bar,
)
from app.utils.i18n import t
from app.utils.premium_emoji import pemoji

router = Router()


def _finite_nonnegative(value) -> bool:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(value) and value >= 0


def validate_upgrade(*, cur_price, new_exists: bool, new_is_active,
                     new_price, panel_is_active, mode: str):
    """اعتبارسنجی خالص ارتقا؛ خروجی (diff, error). فقط یکی از دو مقدار پر است.

    پلن مقصد باید وجود داشته باشد، فعال باشد، پنل سرویس فعال باشد، حالت
    فروش پلن ثابت مجاز باشد و قیمت مقصد strictly بیشتر از قیمت فعلی باشد؛
    ارتقا به پلن هم‌قیمت/ارزان‌تر/غیرفعال (که قبلاً با callback دستکاری‌شده
    ۰ تومان هزینه داشت و انقضا را ریست می‌کرد — پلن نامحدود = رایگان ابدی)
    رد می‌شود.
    """
    if mode not in ("plan", "both"):
        return None, "ارتقاء پلن در حال حاضر فعال نیست."
    if not new_exists:
        return None, "پلن مقصد یافت نشد."
    if not new_is_active:
        return None, "پلن مقصد دیگر فعال نیست."
    if not panel_is_active:
        return None, "سرور این سرویس در حال حاضر فعال نیست."
    if not _finite_nonnegative(cur_price) or not _finite_nonnegative(new_price):
        return None, "قیمت پلن نامعتبر است؛ با پشتیبانی تماس بگیرید."
    diff = float(new_price) - float(cur_price)
    if diff <= 0:
        return None, "پلن مقصد باید گران‌تر از پلن فعلی باشد."
    return diff, None


def validate_renew(*, plan_exists: bool, plan_is_active, price,
                   panel_is_active, mode: str):
    """اعتبارسنجی خالص تمدید؛ خروجی (price, error). فقط یکی از دو مقدار پر است."""
    if mode not in ("plan", "both"):
        return None, "تمدید پلن در حال حاضر فعال نیست."
    if not plan_exists:
        return None, "این سرویس پلن ندارد یا پلن آن حذف شده و قابل تمدید نیست."
    if not plan_is_active:
        return None, "پلن این سرویس دیگر فعال نیست و قابل تمدید نیست."
    if not panel_is_active:
        return None, "سرور این سرویس در حال حاضر فعال نیست."
    if not _finite_nonnegative(price):
        return None, "قیمت پلن نامعتبر است؛ با پشتیبانی تماس بگیرید."
    return float(price), None


def _fresh_discount(discount_info: dict | None) -> dict | None:
    """درصد تخفیف را در لحظه‌ی نهایی‌سازی از دیتابیس بازخوانی می‌کند (نه اسنپ‌شات FSM)."""
    if not discount_info:
        return None
    return discount.get_valid_by_id(discount_info.get("id"))


def _status_icon(svc) -> str:
    """آیکن مناسب برای کارت سرویس (متن HTML) بر اساس وضعیت واقعی آن؛ در صورت
    تنظیم بودن custom_emoji_id، ایموجی پریمیوم نمایش داده می‌شود.
    فقط سرویس‌های تست رایگان واقعی 🎁 می‌گیرند (نه هر سرویس بدون پلن)،
    و وضعیت expired/disabled همیشه اولویت دارد."""
    status = getattr(svc, "status", "active")
    if status == "expired":
        return pemoji("expiring") + " "
    if status == "disabled":
        return pemoji("disabled") + " "
    return (pemoji("trial") if bool(getattr(svc, "is_trial", False)) else pemoji("package")) + " "


def _owns_service(tg_id: int, sid: int) -> bool:
    """بررسی مالکیت سرویس: آیا سرویس sid متعلق به کاربر tg_id است؟ (جلوگیری از IDOR)."""
    with get_session() as s:
        svc = s.query(Service).filter_by(id=sid).first()
        if not svc:
            return False
        user = s.query(User).filter_by(tg_id=tg_id).first()
        return bool(user and svc.user_id == user.id)


async def _require_ownership(call: CallbackQuery, sid: int) -> bool:
    """اگر مالک سرویس نباشد، هشدار می‌دهد و False برمی‌گرداند؛ در غیر این صورت True.
    این تابع جایگزین بلوک تکراری چک مالکیت در تمام هندلرهای این فایل شده است."""
    if _owns_service(call.from_user.id, sid):
        return True
    await call.answer("دسترسی غیرمجاز", show_alert=True)
    return False


def _format_traffic(traffic: dict | None, lang: str) -> tuple[str, str, str, str]:
    """(used, total, remain, bar) آماده برای نمایش در کارت سرویس؛ در صورت نبود
    داده‌ی ترافیک، مقادیر خط‌تیره برمی‌گرداند."""
    if not traffic:
        return "—", "—", "—", ""
    used = human_bytes(traffic["used"])
    total = human_bytes(traffic["total"]) if traffic["total"] else t("unlimited", lang)
    remain = human_bytes(traffic["remain"]) if traffic["remain"] is not None else t("unlimited", lang)
    bar = progress_bar(traffic["used"] / traffic["total"]) if traffic["total"] else ""
    return used, total, remain, bar


async def _build_service_card(sid: int, lang: str) -> tuple[str, InlineKeyboardMarkup] | None:
    """متن + کیبورد کارت سرویس را می‌سازد (برای نمایش اولیه و رفرش هر دو استفاده
    می‌شود تا رفتار و escape کردن HTML همیشه یکسان بماند)."""
    live_status = await provisioning.sync_service_status(sid)
    traffic = await provisioning.refresh_traffic(sid)
    used, total, remain, bar = _format_traffic(traffic, lang)
    with get_session() as s:
        svc = s.query(Service).filter_by(id=sid).first()
        if not svc:
            return None
        remark = svc.remark
        expire_at = svc.expire_at
        ar = bool(getattr(svc, "auto_renew", False))
        limited = bool(getattr(svc, "is_trial", False)) or svc.plan_id is None
        icon = _status_icon(svc)
    text = icon + t("service_card", lang, remark=esc(remark), used=used,
                    total=total, remain=remain, bar=bar,
                    expire=jalali_or_iso(expire_at), status=live_status)
    kb = service_actions_kb(sid, lang, is_trial=limited, auto_renew=ar)
    return text, kb


def _disc_kb(lang: str, skip_cb: str) -> InlineKeyboardMarkup:
    skip = "رد کردن (بدون کد)" if lang == "fa" else "Skip (no code)"
    cancel = "❌ لغو" if lang == "fa" else "❌ Cancel"
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb(skip, style=PRIMARY, callback_data=skip_cb)],
        [ikb(cancel, style=DANGER, callback_data="state:cancel")],
    ])


async def _advance(message: Message, state: FSMContext, text: str,
                    *, delete_user_msg: bool = True, **kwargs) -> Message:
    """مرحله‌ی بعدیِ یک فلوی متنی را نشان می‌دهد: پیامِ مرحله‌ی قبلی و پیامِ
    تایپ‌شده‌ی کاربر حذف می‌شوند تا همیشه فقط یک پیام «زنده» در چت بماند."""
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
        # هیچ مرحله‌ای بن‌بست نیست: وسط فلو لغو+منو، پیام پایانی فقط منو.
        lang = repo.get_lang(message.from_user.id)
        kwargs["reply_markup"] = cancel_home_kb(lang) \
            if await state.get_state() else back_to_menu_kb(lang)
    sent = await message.answer(text, **kwargs)
    await state.update_data(ui_msg_id=sent.message_id)
    return sent


# ============ تست رایگان ============
@router.callback_query(F.data == "menu:trial")
async def free_trial(update):
    from app.services.settings_store import free_trial_enabled, free_trial_hours, free_trial_max, free_trial_mb
    is_cb = isinstance(update, CallbackQuery)
    tg_id = update.from_user.id
    lang = repo.get_lang(tg_id)

    if not free_trial_enabled():
        msg = t("trial_disabled", lang)
        if is_cb:
            await update.answer(msg, show_alert=True)
        else:
            await update.answer(msg)
        return

    ft_max = free_trial_max()
    with get_session() as s:
        user = s.query(User).filter_by(tg_id=tg_id).first()
        used = (user.free_trials_used or 0) if user else 0
    if used >= ft_max:
        msg = t("trial_limit", lang, max=ft_max)
        if is_cb:
            await update.answer(msg, show_alert=True)
        else:
            await update.answer(msg)
        return

    loading = "⏳ در حال ساخت تست رایگان..." if lang == "fa" else "⏳ Creating free trial..."
    if is_cb:
        sent = await update.message.answer(loading)
        await update.answer()
    else:
        sent = await update.answer(loading)
    try:
        res = await provisioning.create_free_trial(tg_id)
    except PermissionError:
        await sent.edit_text(t("trial_limit", lang, max=ft_max))
        return
    except Exception as e:
        await sent.edit_text(
            (f"❌ خطا در ساخت تست رایگان:\n{e}" if lang == "fa"
             else f"❌ Error creating free trial:\n{e}"),
            parse_mode=None,
        )
        return

    ft_mb = free_trial_mb()
    ft_hours = free_trial_hours()
    config_block = config_delivery_text(res["config"], res.get("pretty_sub_link", ""), lang)
    await sent.edit_text(
        t("trial_success", lang, mb=ft_mb,
          hours=int(ft_hours),
          config=config_block, remaining=res["remaining"]),
        parse_mode="HTML",
        reply_markup=delivery_kb(res["service_id"], lang),
    )


@router.callback_query(F.data == "menu:services")
async def my_services(update):
    is_cb = isinstance(update, CallbackQuery)
    tg_id = update.from_user.id
    lang = repo.get_lang(tg_id)
    if is_cb:
        await update.answer()
    message = update.message if is_cb else update
    with get_session() as s:
        user = s.query(User).filter_by(tg_id=tg_id).first()
        services = s.query(Service).filter(
            Service.user_id == user.id,
            Service.status.in_(["active", "expired", "disabled"]),
        ).all()
        s.expunge_all()

    async def _reply(text, **kwargs):
        if is_cb:
            try:
                await message.edit_text(text, **kwargs)
                return
            except Exception:
                pass
        await message.answer(text, **kwargs)

    if not services:
        await _reply(t("no_services", lang))
        return

    n = len(services)
    header = (
        f"📦 <b>سرویس‌های شما ({n})</b>\n<blockquote>برای دیدن جزئیات هرکدام، رویش بزن 👇</blockquote>"
        if lang == "fa" else
        f"📦 <b>Your services ({n})</b>\n<blockquote>Tap any of them to see its details 👇</blockquote>"
    )
    await _reply(header, parse_mode="HTML", reply_markup=services_list_kb(services, lang))


async def _send_service_card(message, sid: int, lang: str) -> None:
    card = await _build_service_card(sid, lang)
    if not card:
        return
    text, kb = card
    try:
        await message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    except Exception:
        await message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("svc_detail:"))
async def service_detail(call: CallbackQuery):
    lang = repo.get_lang(call.from_user.id)
    sid = int(call.data.split(":")[1])
    if not await _require_ownership(call, sid):
        return
    await call.answer()
    await _send_service_card(call.message, sid, lang)


@router.callback_query(F.data.startswith("svc_refresh:"))
async def refresh_status(call: CallbackQuery):
    lang = repo.get_lang(call.from_user.id)
    sid = int(call.data.split(":")[1])
    if not await _require_ownership(call, sid):
        return
    await call.answer("⏳ در حال بروزرسانی...")
    card = await _build_service_card(sid, lang)
    if not card:
        return
    text, kb = card
    try:
        await call.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    except Exception:
        await call.message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("svc_autorenew:"))
async def toggle_auto_renew(call: CallbackQuery):
    lang = repo.get_lang(call.from_user.id)
    sid = int(call.data.split(":")[1])
    if not await _require_ownership(call, sid):
        return
    with get_session() as s:
        svc = s.query(Service).filter_by(id=sid).first()
        if not svc:
            await call.answer("سرویس یافت نشد", show_alert=True)
            return
        if svc.plan_id is None or bool(getattr(svc, "is_trial", False)):
            await call.answer(
                "این سرویس پلن ندارد و قابل تمدید خودکار نیست" if lang == "fa"
                else "This service cannot be auto-renewed",
                show_alert=True)
            return
        cur = bool(getattr(svc, "auto_renew", False))
        svc.auto_renew = not cur
        new_val = svc.auto_renew
        limited = False
    status_txt = ("✅ فعال" if new_val else "❌ غیرفعال") if lang == "fa" else ("✅ ON" if new_val else "❌ OFF")
    await call.answer(
        f"♻️ تمدید خودکار: {status_txt}" if lang == "fa" else f"♻️ Auto-Renew: {status_txt}",
        show_alert=True)
    try:
        await call.message.edit_reply_markup(
            reply_markup=service_actions_kb(sid, lang, is_trial=limited, auto_renew=new_val))
    except Exception:
        pass


@router.callback_query(F.data.startswith("svc_quick_renew:"))
async def quick_renew_from_notify(call: CallbackQuery):
    """تمدید سریع مستقیم از اعلان انقضا — بدون کد تخفیف، از موجودی کیف‌پول."""
    lang = repo.get_lang(call.from_user.id)
    sid = int(call.data.split(":")[1])
    if not await _require_ownership(call, sid):
        return
    with get_session() as s:
        svc = s.query(Service).filter_by(id=sid).first()
        if not svc:
            await call.answer("سرویس یافت نشد", show_alert=True)
            return
        plan = s.query(Plan).filter_by(id=svc.plan_id).first() if svc.plan_id else None
        if not plan:
            await call.answer(
                "این سرویس پلن ندارد و قابل تمدید نیست" if lang == "fa"
                else "No plan — cannot renew", show_alert=True)
            return
        price = plan.price
        title = plan.title
    balance = wallet.get_balance(call.from_user.id)
    if balance < price:
        needed = max(0, price - balance)
        msg = (
            f"{pemoji('money')} موجودی کافی نیست\n\n"
            f"قیمت تمدید «{title}»: {format_toman(price)}\n"
            f"موجودی شما: {format_toman(balance)}\n"
            f"کمبود: {format_toman(needed)}\n\n"
            f"ابتدا کیف‌پول را شارژ کنید، سپس از بخش «📦 سرویس‌های من» تمدید کنید."
            if lang == "fa" else
            f"{pemoji('money')} Insufficient balance\n\n"
            f"Renewal price «{title}»: {format_toman(price)}\n"
            f"Your balance: {format_toman(balance)}\n"
            f"Needed: {format_toman(needed)}\n\n"
            f"Please top up your wallet first, then renew from «📦 My Services»."
        )
        charge_kb = InlineKeyboardMarkup(inline_keyboard=[[
            ikb("💳 شارژ کیف‌پول" if lang == "fa" else "💳 Top Up Wallet",
                style=SUCCESS, callback_data="wallet:charge"),
        ]])
        await call.message.answer(msg, reply_markup=charge_kb)
        await call.answer()
        return
    await call.answer("⏳ در حال تمدید..." if lang == "fa" else "⏳ Renewing...")
    await _do_renew(call.bot, call.from_user.id, sid, lang, None, call.message.answer)


async def _rebuild_service_configs(sid: int):
    """لینک تازه + لیست کامل کانفیگ‌ها (اصلی‌ها + نسخه‌های کلین‌آی‌پی + هر
    بک‌آپ شخصیِ فعال‌شده روی این سرویس) را می‌سازد. خروجی: (remark, fresh_link,
    web_link, configs, n_originals, n_panel_configs) یا None. n_panel_configs
    یعنی چند تا از ابتدای configs مال خودِ پنل هستند (قبل از اضافه‌شدن
    کانفیگ‌های بک‌آپ در انتها) — برای این‌که پیکر کانفیگ گیج نشود."""
    with get_session() as s:
        svc = s.query(Service).filter_by(id=sid).first()
        if not svc:
            return None
        remark = svc.remark
        uuid = getattr(svc, "client_uuid", None) or ""
        email = getattr(svc, "client_email", None) or ""
        panel_id = svc.panel_id
        old_link = svc.sub_link or ""
        sub_token = getattr(svc, "sub_token", None) or ""
        backup_ids_csv = getattr(svc, "backup_ids", None) or ""

    fresh_link = old_link
    configs: list = []
    n_originals = 0
    try:
        from app.database.models import Panel
        from app.panel.xui import build_client_configs, fetch_sub_raw_configs, make_client_from_panel
        with get_session() as s:
            panel = s.query(Panel).filter_by(id=panel_id, is_active=True).first()
            if panel and uuid and email:
                client = make_client_from_panel(panel)
                built = await client.build_sub_link(panel.inbound_id, uuid, email)
                await client.close()
                if built:
                    fresh_link = built
                    with get_session() as s2:
                        svc_row = s2.query(Service).filter_by(id=sid).first()
                        if svc_row:
                            svc_row.sub_link = fresh_link
                # اگر این کلاینت هم‌زمان روی چند inbound باشد (مثلاً یکی از
                # طریق بات ساخته شده و بعداً دستی از پنل به inbound دیگری هم
                # اضافه/ویرایش شده)، هر بار «دریافت کانفیگ» را می‌زند subId
                # همه‌ی نمونه‌ها را با email هماهنگ می‌کنیم — نه فقط وقتی که
                # هیچ کانفیگی برنگردد. اینطوری اگر مثلاً inbound دوم دستی
                # ویرایش/اضافه شده باشد و subId آن با email یکی نباشد، همان
                # inbound هم به‌جای گم‌شدن، وارد ساب می‌شود.
                try:
                    fix_client = make_client_from_panel(panel)
                    try:
                        await fix_client.fix_client_sub_id(panel.inbound_id, email)
                    finally:
                        await fix_client.close()
                except Exception:
                    pass
                try:
                    from app.services.provisioning import display_name_for
                    originals = await fetch_sub_raw_configs(
                        fresh_link, verify_ssl=bool(getattr(panel, "verify_ssl", False)))
                    n_originals = len(originals)
                    configs = await build_client_configs(
                        panel, fresh_link, display_name=display_name_for(remark, panel.name))
                except Exception:
                    configs = []
                    n_originals = 0
    except Exception:
        pass

    n_panel_configs = len(configs)
    if backup_ids_csv:
        try:
            from app.services.sub_backup import get_backup_configs_for_ids, parse_ids_csv
            backup_configs = await get_backup_configs_for_ids(parse_ids_csv(backup_ids_csv))
            configs = configs + backup_configs
        except Exception:
            pass

    from app.services.provisioning import pretty_sub_link
    web_link = pretty_sub_link(sub_token) if sub_token else ""
    return remark, fresh_link, web_link, configs, n_originals, n_panel_configs


def _config_picker_items(n_originals: int, total: int, n_panel_configs: int = None) -> list:
    """برچسب‌ها را می‌سازد: اصلی(ها) اول، سپس clean1، clean2، ... بر اساس ترتیب
    تولیدشده در build_client_configs (اصلی‌ها، سپس هر آی‌پی روی همه‌ی اصلی‌ها).
    اگر n_panel_configs داده شود، یعنی از آن ایندکس به بعد کانفیگ‌های بک‌آپ
    شخصی هستند (نه اصلی/کلین‌آی‌پی) — این‌ها را با اسم واقعیِ خودشان (که از
    قبل روی remark ست شده) جداگانه لیبل می‌کنیم تا با محاسبه‌ی نسبت
    اصلی/کلین قاطی نشوند."""
    panel_total = total if n_panel_configs is None else min(n_panel_configs, total)
    items = []
    if n_originals <= 0:
        items = [(f"#{i+1}", i) for i in range(panel_total)]
    else:
        for i in range(n_originals):
            label = "🌐 اصلی" if n_originals == 1 else f"🌐 اصلی-{i+1}"
            items.append((label, i))
        rest = panel_total - n_originals
        if rest > 0:
            n_ips = rest // n_originals if n_originals else rest
            for ip_idx in range(n_ips):
                for orig_idx in range(n_originals):
                    idx = n_originals + ip_idx * n_originals + orig_idx
                    label = f"🌐{ip_idx+1}" if n_originals == 1 else f"🌐{ip_idx+1}-{orig_idx+1}"
                    items.append((label, idx))
    # کانفیگ‌های بک‌آپ (اگر باشند) — بعد از پایان کانفیگ‌های پنل
    for i in range(panel_total, total):
        items.append((f"🎒 بک‌آپ-{i - panel_total + 1}", i))
    return items


@router.callback_query(F.data.startswith("svc_cfg:"))
async def get_config(call: CallbackQuery):
    """لینک ساب + لینک هوشمند را می‌فرستد و برای کانفیگ خام، به‌جای دامپ همه با
    هم، دکمه‌ی انتخاب (اصلی/clean1/...) نشان می‌دهد."""
    lang = repo.get_lang(call.from_user.id)
    sid = int(call.data.split(":")[1])
    if not await _require_ownership(call, sid):
        return

    live_status = await provisioning.sync_service_status(sid)
    if live_status == "expired":
        await call.answer(
            "این سرویس منقضی شده است." if lang == "fa" else "This service has expired.",
            show_alert=True)
        return

    await call.answer("⏳ در حال دریافت لینک..." if lang == "fa" else "⏳ Fetching link...")

    result = await _rebuild_service_configs(sid)
    if not result:
        return
    remark, fresh_link, web_link, configs, n_originals, n_panel_configs = result

    if not fresh_link:
        await call.message.answer(
            "❌ لینک سرویس در دسترس نیست. با پشتیبانی تماس بگیرید."
            if lang == "fa" else "❌ No link available. Contact support.")
        return

    title = (f"📲 <b>کانفیگ سرویس «{esc(remark)}»</b>" if lang == "fa"
              else f"📲 <b>Config for «{esc(remark)}»</b>")
    await call.message.answer(title, parse_mode="HTML")

    # فقط یک لینک: ساب هوشمند اگر باشد، وگرنه لینک مستقیم پنل
    if lang == "fa":
        body = f"🔗 <b>لینک اشتراک</b>\n{code_html(web_link or fresh_link)}"
        if web_link:
            body += "\n<blockquote>💡 خودش آپدیت می‌مونه؛ هم تو اپ هم تو مرورگر کار می‌کنه</blockquote>"
    else:
        body = f"🔗 <b>Subscription link</b>\n{code_html(web_link or fresh_link)}"
        if web_link:
            body += "\n<blockquote>💡 Self-updating; works in your VPN app and browser</blockquote>"
    await call.message.answer(body, parse_mode="HTML")

    if configs:
        items = _config_picker_items(n_originals, len(configs), n_panel_configs)
        caption = ("🧩 <b>کدوم کانفیگ رو می‌خوای؟</b>\nبرای یه کپی تمیز، یکی رو از پایین انتخاب کن 👇"
                   if lang == "fa" else
                   "🧩 <b>Which config do you want?</b>\nPick one below for a clean copy 👇")
        await call.message.answer(caption, parse_mode="HTML",
                                  reply_markup=config_picker_kb(sid, lang, items))


@router.callback_query(F.data.startswith("svc_cfgpick:"))
async def get_config_pick(call: CallbackQuery):
    """فقط همون یک کانفیگ انتخاب‌شده را در یک پیام تک و تمیز (کد تپ-برای-کپی) می‌فرستد."""
    lang = repo.get_lang(call.from_user.id)
    _, sid_s, idx_s = call.data.split(":")
    sid, idx = int(sid_s), int(idx_s)
    if not await _require_ownership(call, sid):
        return
    await call.answer("⏳..." if lang == "fa" else "⏳...")

    result = await _rebuild_service_configs(sid)
    if not result:
        return
    _, _, _, configs, _, _ = result
    if idx < 0 or idx >= len(configs):
        await call.message.answer(
            "❌ این کانفیگ دیگر در دسترس نیست، دوباره «دریافت کانفیگ» را بزنید."
            if lang == "fa" else
            "❌ This config is no longer available, tap “Get config” again.")
        return
    await call.message.answer(f"✅ {code_html(configs[idx])}", parse_mode="HTML")


@router.callback_query(F.data.startswith("svc_renew:"))
async def renew(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    sid = int(call.data.split(":")[1])
    if not await _require_ownership(call, sid):
        return
    # ابتدا کد تخفیف (قابل رد کردن)، سپس تمدید
    await state.update_data(renew_sid=sid, discount=None, ui_msg_id=call.message.message_id)
    await state.set_state(ServiceStates.renew_discount)
    try:
        await call.message.edit_text(t("discount_prompt", lang),
                                     reply_markup=_disc_kb(lang, "rdisc:skip"))
    except Exception:
        await call.message.answer(t("discount_prompt", lang),
                                  reply_markup=_disc_kb(lang, "rdisc:skip"))
    await call.answer()


async def _do_renew(bot, tg_id: int, sid: int, lang: str, discount_info: dict | None,
                    notify) -> None:
    # دفاع در عمق: بررسی مالکیت سرویس
    if not _owns_service(tg_id, sid):
        await notify("دسترسی غیرمجاز")
        return
    # اعتبارسنجی نهایی تمدید: پلن/پنل فعال، حالت فروش مجاز، قیمت سالم
    from app.services.settings_store import sale_mode
    with get_session() as s:
        svc = s.query(Service).filter_by(id=sid).first()
        if not svc:
            await notify("سرویس یافت نشد.")
            return
        plan = s.query(Plan).filter_by(id=svc.plan_id).first() if svc.plan_id else None
        panel = s.query(Panel).filter_by(id=svc.panel_id).first() if svc.panel_id else None
        price, error = validate_renew(
            plan_exists=plan is not None,
            plan_is_active=bool(plan and plan.is_active),
            price=plan.price if plan else None,
            panel_is_active=bool(panel and panel.is_active),
            mode=sale_mode(),
        )
        if error:
            await notify(error if lang == "fa" else
                         "This service cannot be renewed right now.")
            return
        title = plan.title

    # درصد تخفیف از دیتابیس بازخوانی می‌شود، نه اسنپ‌شات FSM
    fresh = _fresh_discount(discount_info)
    if discount_info and not fresh:
        await notify("⚠️ کد تخفیف دیگر قابل استفاده نیست؛ تمدید با قیمت کامل ادامه می‌یابد.")
    discount_info = fresh

    # رزرو اتمیک کد تخفیف *قبل از* کسر کیف‌پول (جلوگیری از ریس‌کاندیشن مصرف بیش از سقف)
    consumed_code_id = None
    if discount_info:
        if discount.try_consume(discount_info["id"]):
            consumed_code_id = discount_info["id"]
        else:
            await notify("⚠️ کد تخفیف دیگر قابل استفاده نیست؛ تمدید با قیمت کامل ادامه می‌یابد.")
            discount_info = None

    percent = discount.clamp_percent(discount_info["percent"]) if discount_info else 0
    final_price = float(discount.apply_price(price, percent)) if percent else price
    desc = f"تمدید {title}" + (f" (تخفیف {percent}%)" if percent else "")

    # تمدید رایگان فقط با کد ۱۰۰٪ یا پلن فعالِ رایگان ممکن است؛ deduct(0) صدا زده نمی‌شود
    if final_price > 0 and not wallet.deduct(tg_id, final_price, description=desc):
        if consumed_code_id:
            discount.release(consumed_code_id)
        await notify("موجودی کافی نیست.")
        return
    try:
        await provisioning.renew_service(sid)
        await notify(f"{pemoji('success')} سرویس با موفقیت تمدید شد." if lang == "fa"
                     else f"{pemoji('success')} Service renewed.")
        # پاداش پلکانی ۶۰گیگ: تمدید هم یک خرید محسوب می‌شود
        from app.handlers.buy import _grant_milestone_rewards
        await _grant_milestone_rewards(bot, tg_id, final_price)
    except Exception as e:
        if final_price > 0:
            wallet.add_balance(tg_id, final_price, kind="refund", description="بازگشت وجه تمدید ناموفق")
        if consumed_code_id:
            discount.release(consumed_code_id)
        await notify(f"❌ خطا در تمدید (وجه بازگشت داده شد): {e}")


@router.callback_query(F.data == "rdisc:skip", ServiceStates.renew_discount)
async def renew_disc_skip(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    data = await state.get_data()
    sid = data.get("renew_sid")
    await state.clear()
    if not sid:
        await call.answer("منقضی شده", show_alert=True)
        return
    await call.answer("در حال تمدید...")
    await _do_renew(call.bot, call.from_user.id, sid, lang, None, call.message.edit_text)


@router.message(ServiceStates.renew_discount)
async def renew_disc_msg(message: Message, state: FSMContext):
    lang = repo.get_lang(message.from_user.id)
    data = await state.get_data()
    sid = data.get("renew_sid")
    code = (message.text or "").strip()
    if code not in ("/skip", "-"):
        d = discount.validate(code)
        if not d:
            await _advance(message, state, t("discount_invalid", lang),
                           reply_markup=_disc_kb(lang, "rdisc:skip"))
            return
        applied = t("discount_applied", lang, percent=d["percent"])
    else:
        d = None
        applied = None
    if not sid:
        await state.clear()
        await _advance(message, state, "منقضی شده، دوباره تلاش کنید.")
        return
    notice = f"{applied}\n\n⏳ در حال تمدید..." if applied else "⏳ در حال تمدید..."
    sent = await _advance(message, state, notice)
    await state.clear()
    await _do_renew(message.bot, message.from_user.id, sid, lang, d, sent.edit_text)


@router.callback_query(F.data.startswith("svc_upgrade:"))
async def upgrade_menu(call: CallbackQuery):
    from app.services.settings_store import sale_mode
    lang = repo.get_lang(call.from_user.id)
    if sale_mode() not in ("plan", "both"):
        await call.answer("ارتقاء پلن در حال حاضر فعال نیست.", show_alert=True)
        return
    sid = int(call.data.split(":")[1])
    if not await _require_ownership(call, sid):
        return
    from aiogram.types import InlineKeyboardMarkup
    with get_session() as s:
        svc = s.query(Service).filter_by(id=sid).first()
        if not svc:
            await call.answer("سرویس یافت نشد" if lang == "fa"
                              else "Service not found", show_alert=True)
            return
        if not svc.plan_id:
            await call.answer("این سرویس قابل ارتقاء نیست (سرویس آزمایشی)" if lang == "fa"
                              else "Trial services cannot be upgraded", show_alert=True)
            return
        cur = s.query(Plan).filter_by(id=svc.plan_id).first()
        if not cur:
            await call.answer("پلن فعلی یافت نشد" if lang == "fa"
                              else "Current plan not found", show_alert=True)
            return
        plans = s.query(Plan).filter(
            Plan.is_active.is_(True), Plan.price > cur.price
        ).all()
        s.expunge_all()
    if not plans:
        await call.answer("پلن بالاتری برای ارتقاء موجود نیست" if lang == "fa"
                          else "No higher plan", show_alert=True)
        return
    rows = [[ikb(f"{p.title} — {format_toman(p.price)}", style=PRIMARY,
        callback_data=f"do_upgrade:{sid}:{p.id}")] for p in plans]
    rows.append([ikb(t("cancel", lang), style=DANGER, callback_data="state:cancel")])
    try:
        await call.message.edit_text(t("btn_upgrade", lang),
                                     reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    except Exception:
        await call.message.answer(t("btn_upgrade", lang),
                                  reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await call.answer()


def _upgrade_check(sid: int, pid: int):
    """بررسی ارتقا با داده‌ی تازه‌ی دیتابیس؛ خروجی (diff, error)."""
    from app.services.settings_store import sale_mode
    with get_session() as s:
        svc = s.query(Service).filter_by(id=sid).first()
        if not svc or not svc.plan_id:
            return None, "این سرویس قابل ارتقاء نیست."
        cur = s.query(Plan).filter_by(id=svc.plan_id).first()
        if not cur:
            return None, "پلن فعلی یافت نشد."
        new = s.query(Plan).filter_by(id=pid).first()
        panel = s.query(Panel).filter_by(id=svc.panel_id).first() if svc.panel_id else None
        return validate_upgrade(
            cur_price=cur.price,
            new_exists=new is not None,
            new_is_active=bool(new and new.is_active),
            new_price=new.price if new else None,
            panel_is_active=bool(panel and panel.is_active),
            mode=sale_mode(),
        )


@router.callback_query(F.data.startswith("do_upgrade:"))
async def do_upgrade(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    parts = call.data.split(":")
    if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
        await call.answer("اطلاعات نامعتبر.", show_alert=True)
        return
    sid, pid = int(parts[1]), int(parts[2])
    if not await _require_ownership(call, sid):
        return
    # callback دستکاری‌شده همین‌جا رد می‌شود (پلن هم‌قیمت/ارزان‌تر/غیرفعال)
    _diff, error = _upgrade_check(sid, pid)
    if error:
        await call.answer(error, show_alert=True)
        return
    # ابتدا کد تخفیف (قابل رد کردن)، سپس ارتقا
    await state.update_data(up_sid=sid, up_pid=pid, discount=None, ui_msg_id=call.message.message_id)
    await state.set_state(ServiceStates.upgrade_discount)
    try:
        await call.message.edit_text(t("discount_prompt", lang),
                                     reply_markup=_disc_kb(lang, "udisc:skip"))
    except Exception:
        await call.message.answer(t("discount_prompt", lang),
                                  reply_markup=_disc_kb(lang, "udisc:skip"))
    await call.answer()


async def _do_upgrade(bot, tg_id: int, sid: int, pid: int, lang: str,
                      discount_info: dict | None, notify) -> None:
    # دفاع در عمق: بررسی مالکیت سرویس
    if not _owns_service(tg_id, sid):
        await notify("دسترسی غیرمجاز")
        return
    # اعتبارسنجی نهایی ارتقا: diff حتماً مثبت است (ارتقای ۰ تومانی ممکن نیست)
    diff, error = _upgrade_check(sid, pid)
    if error:
        await notify(error)
        return

    # درصد تخفیف از دیتابیس بازخوانی می‌شود، نه اسنپ‌شات FSM
    fresh = _fresh_discount(discount_info)
    if discount_info and not fresh:
        await notify("⚠️ کد تخفیف دیگر قابل استفاده نیست؛ ارتقاء با قیمت کامل ادامه می‌یابد.")
    discount_info = fresh

    # رزرو اتمیک کد تخفیف *قبل از* کسر کیف‌پول
    consumed_code_id = None
    if discount_info:
        if discount.try_consume(discount_info["id"]):
            consumed_code_id = discount_info["id"]
        else:
            await notify("⚠️ کد تخفیف دیگر قابل استفاده نیست؛ ارتقاء با قیمت کامل ادامه می‌یابد.")
            discount_info = None

    percent = discount.clamp_percent(discount_info["percent"]) if discount_info else 0
    final_diff = float(discount.apply_price(diff, percent)) if percent else diff
    desc = "ارتقاء سرویس" + (f" (تخفیف {percent}%)" if percent else "")

    # فقط کد تخفیف ۱۰۰٪ می‌تواند مبلغ پرداختی را صفر کند؛ deduct(0) صدا زده نمی‌شود
    if final_diff > 0 and not wallet.deduct(tg_id, final_diff, description=desc):
        if consumed_code_id:
            discount.release(consumed_code_id)
        await notify("موجودی کافی نیست.")
        return
    try:
        await provisioning.upgrade_service(sid, pid)
        await notify("✅ سرویس ارتقاء یافت." if lang == "fa" else "✅ Upgraded.")
    except Exception as e:
        if final_diff > 0:
            wallet.add_balance(tg_id, final_diff, kind="refund", description="بازگشت وجه ارتقاء ناموفق")
        if consumed_code_id:
            discount.release(consumed_code_id)
        await notify(f"❌ خطا در ارتقاء (وجه بازگشت): {e}")


@router.callback_query(F.data == "udisc:skip", ServiceStates.upgrade_discount)
async def upgrade_disc_skip(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    data = await state.get_data()
    sid, pid = data.get("up_sid"), data.get("up_pid")
    await state.clear()
    if not sid or not pid:
        await call.answer("منقضی شده", show_alert=True)
        return
    await call.answer("در حال ارتقاء...")
    await _do_upgrade(call.bot, call.from_user.id, sid, pid, lang, None, call.message.edit_text)


@router.message(ServiceStates.upgrade_discount)
async def upgrade_disc_msg(message: Message, state: FSMContext):
    lang = repo.get_lang(message.from_user.id)
    data = await state.get_data()
    sid, pid = data.get("up_sid"), data.get("up_pid")
    code = (message.text or "").strip()
    if code not in ("/skip", "-"):
        d = discount.validate(code)
        if not d:
            await _advance(message, state, t("discount_invalid", lang),
                           reply_markup=_disc_kb(lang, "udisc:skip"))
            return
        applied = t("discount_applied", lang, percent=d["percent"])
    else:
        d = None
        applied = None
    if not sid or not pid:
        await state.clear()
        await _advance(message, state, "منقضی شده، دوباره تلاش کنید.")
        return
    notice = f"{applied}\n\n⏳ در حال ارتقاء..." if applied else "⏳ در حال ارتقاء..."
    sent = await _advance(message, state, notice)
    await state.clear()
    await _do_upgrade(message.bot, message.from_user.id, sid, pid, lang, d, sent.edit_text)
