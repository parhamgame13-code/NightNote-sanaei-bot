# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""خرید سرویس: دو حالت — پلن ثابت یا حجمی آزاد"""
from __future__ import annotations

import math

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from app.database.db import get_session
from app.database.models import Panel, Plan, PlanPanel
from app.handlers.states import BuyStates
from app.keyboards.menus import (
    back_to_menu_kb,
    cancel_home_kb,
    categories_kb,
    confirm_buy_kb,
    custom_name_kb,
    delivery_kb,
    plans_kb,
    resolve_category_callback,
    vol_confirm_kb,
    vol_locations_kb,
)
from app.keyboards.styled import DANGER, PRIMARY, SUCCESS, ikb
from app.services import discount, provisioning, referral, repo, wallet
from app.utils.helpers import config_delivery_text, format_toman, log_action
from app.utils.i18n import t

router = Router()

# سقف منطقی خرید حجمی در یک سفارش (جلوگیری از عددهای نجومی/سرویس بی‌نهایت ارزان)
MAX_VOLUME_GB = 10000


def _finite_nonnegative(value) -> bool:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return False
    return math.isfinite(value) and value >= 0


def plan_sale_error(*, exists: bool, is_active, price, mode: str,
                    has_active_panel: bool) -> str | None:
    """اعتبارسنجی خالص فروش پلن ثابت؛ پیام خطای فارسی یا None اگر مجاز است.

    در لحظه‌ی نهایی‌سازی دوباره صدا زده می‌شود تا callback دستکاری‌شده
    (پلن غیرفعال، حالت فروش نامرتبط، قیمت منفی/خراب، بدون پنل فعال)
    نتواند خرید را دور بزند.
    """
    if not exists:
        return "یافت نشد"
    if mode not in ("plan", "both"):
        return "خرید پلن ثابت در حال حاضر فعال نیست."
    if not is_active:
        return "این پلن دیگر فعال نیست."
    if not _finite_nonnegative(price):
        return "قیمت این پلن نامعتبر است؛ با پشتیبانی تماس بگیرید."
    if not has_active_panel:
        return "فعلاً سرور فعالی برای این پلن موجود نیست."
    return None


def volume_sale_error(*, exists: bool, is_active, price_per_gb, mode: str,
                      total_gb=None, min_gb: int = 1) -> str | None:
    """اعتبارسنجی خالص فروش حجمی؛ قیمت هر گیگ صفر/منفی/خراب = فروش رایگان، رد می‌شود."""
    if not exists:
        return "این سرور دیگر موجود نیست"
    if mode not in ("volume", "both"):
        return "خرید حجمی در حال حاضر فعال نیست."
    if not is_active:
        return "این سرور دیگر موجود نیست"
    if not _finite_nonnegative(price_per_gb) or float(price_per_gb) <= 0:
        return "قیمت هر گیگ این سرور تنظیم نشده است؛ با پشتیبانی تماس بگیرید."
    if total_gb is not None:
        if not isinstance(total_gb, int) or isinstance(total_gb, bool):
            return "حجم نامعتبر است."
        if total_gb < max(1, int(min_gb or 1)):
            return "حجم انتخابی کمتر از حداقل مجاز است."
        if total_gb > MAX_VOLUME_GB:
            return f"حداکثر حجم هر سفارش {MAX_VOLUME_GB} گیگ است."
    return None


def free_gb_plan_discount(final_price: float, plan_gb, avail_free: float):
    """محاسبه‌ی خالص تخفیف گیگ رایگان روی پلن ثابت.

    خروجی: (usable_gb, discount_amount, payable). usable کسری هم می‌تواند
    باشد (مثلاً ۰٫۹) و باید دقیقاً همان مقدار از موجودی کسر شود؛ قبلاً
    int() می‌شد و ۰٫۹ گیگ هرگز مصرف نمی‌شد ولی هر بار تخفیف می‌داد.
    """
    if not _finite_nonnegative(final_price) or not plan_gb or float(plan_gb) <= 0:
        return 0.0, 0.0, float(final_price or 0)
    if not _finite_nonnegative(avail_free) or float(avail_free) <= 0 or final_price <= 0:
        return 0.0, 0.0, float(final_price)
    usable = round(min(float(avail_free), float(plan_gb)), 3)
    discount_amount = min(usable * (float(final_price) / float(plan_gb)),
                          float(final_price))
    payable = max(0.0, float(final_price) - discount_amount)
    return usable, discount_amount, payable


def _plan_has_active_panel(s, plan_id: int) -> bool:
    """آیا برای این پلن پنل فعالی هست؟ (همان منطق select_best_panel در provisioning:
    اگر پلن به پنل خاصی وصل نیست، هر پنل فعال قابل استفاده است.)"""
    links = s.query(PlanPanel).filter_by(plan_id=plan_id).all()
    panel_ids = [link.panel_id for link in links]
    q = s.query(Panel).filter(Panel.is_active.is_(True))
    if panel_ids:
        q = q.filter(Panel.id.in_(panel_ids))
    return q.first() is not None


def _fresh_discount(discount_info: dict | None) -> dict | None:
    """درصد تخفیف را در لحظه‌ی نهایی‌سازی از دیتابیس بازخوانی می‌کند (نه اسنپ‌شات FSM)."""
    if not discount_info:
        return None
    return discount.get_valid_by_id(discount_info.get("id"))


def _discount_kb(lang: str) -> InlineKeyboardMarkup:
    skip = "رد کردن (بدون کد)" if lang == "fa" else "Skip (no code)"
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb(skip, style=PRIMARY, callback_data="disc:skip")],
        [ikb(t("cancel", lang), style=DANGER, callback_data="state:cancel")],
    ])


async def _advance(message: Message, state: FSMContext, text: str,
                    *, delete_user_msg: bool = True, **kwargs) -> Message:
    """مرحله‌ی بعدیِ یک فلوی متنی را نشان می‌دهد: پیامِ مرحله‌ی قبلیِ ربات (اگر آی‌دی‌اش
    قبلاً ذخیره شده) و پیامِ تایپ‌شده‌ی کاربر حذف می‌شوند، سپس پیام تازه فرستاده و آی‌دی‌اش
    برای مرحله‌ی بعد ذخیره می‌شود — تا همیشه فقط یک پیام «زنده» با دکمه شیشه‌ای در چت بماند
    و پیام‌های قبلی روی هم انباشته نشوند."""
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


async def _ask_custom_name(target, state: FSMContext, tg_id: int, edit: bool = False):
    lang = repo.get_lang(tg_id)
    await state.set_state(BuyStates.custom_name)
    txt = t("ask_custom_name", lang)
    if edit:
        await target.edit_text(txt, reply_markup=custom_name_kb(lang))
        await state.update_data(ui_msg_id=target.message_id)
    else:
        await _advance(target, state, txt, reply_markup=custom_name_kb(lang))


def _gb_text(plan, lang):
    return t("unlimited", lang) if plan.gb == 0 else t("gb_unit", lang, n=plan.gb)


def _days_text(plan, lang):
    return t("unlimited", lang) if plan.days == 0 else t("days_unit", lang, n=plan.days)


# ==================== نقطه‌ی ورود خرید ====================

@router.callback_query(F.data == "menu:buy")
async def buy_entry_cb(call: CallbackQuery, state: FSMContext):
    await _do_buy_entry(call, state, is_callback=True)


async def buy_entry(message: Message, state: FSMContext):
    await _do_buy_entry(message, state, is_callback=False)


async def _do_buy_entry(update, state: FSMContext, is_callback: bool = False):
    lang = repo.get_lang(update.from_user.id)
    from app.services.settings_store import sale_mode
    mode = sale_mode()

    async def _reply(text, **kwargs):
        if is_callback:
            try:
                await update.message.edit_text(text, **kwargs)
            except Exception:
                await update.message.answer(text, **kwargs)
            await update.answer()
        else:
            await update.answer(text, **kwargs)

    if mode == "both":
        # کاربر انتخاب می‌کند: پلن ثابت یا گیگ آزاد
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [ikb("📦 پلن ثابت", style=SUCCESS, callback_data="buy:mode:plan"),
             ikb("⚖️ گیگ آزاد", style=PRIMARY, callback_data="buy:mode:volume")],
        ])
        title = "🛒 روش خرید را انتخاب کنید:" if lang == "fa" else "🛒 Choose purchase method:"
        await _reply(title, reply_markup=kb)
        return

    if mode == "volume":
        await _show_vol_panels(update, lang, is_callback)
    else:
        await _show_plan_cats(update, lang, is_callback)


async def _show_plan_cats(update, lang: str, is_callback: bool):
    async def _reply(text, **kwargs):
        if is_callback:
            try:
                await update.message.edit_text(text, **kwargs)
            except Exception:
                await update.message.answer(text, **kwargs)
            await update.answer()
        else:
            await update.answer(text, **kwargs)

    with get_session() as s:
        cats = [c[0] for c in s.query(Plan.category)
                .filter(Plan.is_active.is_(True)).distinct().all()]
    if not cats:
        await _reply("فعلاً پلنی موجود نیست." if lang == "fa" else "No plans yet.")
        return
    await _reply(t("choose_category", lang), reply_markup=categories_kb(cats, lang))


async def _show_vol_panels(update, lang: str, is_callback: bool):
    async def _reply(text, **kwargs):
        if is_callback:
            try:
                await update.message.edit_text(text, **kwargs)
            except Exception:
                await update.message.answer(text, **kwargs)
            await update.answer()
        else:
            await update.answer(text, **kwargs)

    with get_session() as s:
        panels = s.query(Panel).filter(Panel.is_active.is_(True)).all()
        panel_data = [
            (p.id, p.name,
             float(p.price_per_gb),
             int(getattr(p, "min_gb", 1) or 1))
            for p in panels
            # پنل بدون قیمت هر گیگ (۰/خراب) در فروش حجمی نمایش داده نمی‌شود
            if _finite_nonnegative(getattr(p, "price_per_gb", None))
            and float(p.price_per_gb) > 0
        ]
    if not panel_data:
        no_srv = "فعلاً سروری موجود نیست." if lang == "fa" else "No servers available."
        await _reply(no_srv)
        return
    await _reply(t("vol_choose_location", lang),
                 reply_markup=vol_locations_kb(panel_data, lang))


# ==================== انتخاب روش در حالت «هر دو» ====================

@router.callback_query(F.data == "buy:mode:plan")
async def buy_mode_plan(call: CallbackQuery, state: FSMContext):
    from app.services.settings_store import sale_mode
    lang = repo.get_lang(call.from_user.id)
    if sale_mode() not in ("plan", "both"):
        await call.answer("خرید پلن ثابت در حال حاضر فعال نیست.", show_alert=True)
        return
    await _show_plan_cats(call, lang, is_callback=True)


@router.callback_query(F.data == "buy:mode:volume")
async def buy_mode_volume(call: CallbackQuery, state: FSMContext):
    from app.services.settings_store import sale_mode
    lang = repo.get_lang(call.from_user.id)
    if sale_mode() not in ("volume", "both"):
        await call.answer("خرید حجمی در حال حاضر فعال نیست.", show_alert=True)
        return
    await _show_vol_panels(call, lang, is_callback=True)


# ==================== جریان پلن ثابت ====================

@router.callback_query(F.data.startswith("cat:"))
async def show_plans(call: CallbackQuery):
    from app.services.settings_store import sale_mode
    lang = repo.get_lang(call.from_user.id)
    if sale_mode() not in ("plan", "both"):
        await call.answer("خرید پلن ثابت در حال حاضر فعال نیست.", show_alert=True)
        return
    with get_session() as s:
        cats = [c[0] for c in s.query(Plan.category)
                .filter(Plan.is_active.is_(True)).distinct().all()]
        # دسته‌های فارسی بلند به‌صورت هشی می‌آیند (سقف ۶۴ بایتی callback_data)
        cat = resolve_category_callback(call.data, cats)
        if cat is None:
            await call.answer("این دسته‌بندی دیگر وجود ندارد.", show_alert=True)
            return
        plans = s.query(Plan).filter_by(category=cat, is_active=True).all()
        s.expunge_all()
    await call.message.edit_text(t("choose_plan", lang), reply_markup=plans_kb(plans, lang))


@router.callback_query(F.data.startswith("plan:"))
async def show_plan_detail(call: CallbackQuery):
    lang = repo.get_lang(call.from_user.id)
    raw = call.data.split(":", 1)[1]
    if not raw.isdigit():
        return
    plan_id = int(raw)
    from app.services.settings_store import sale_mode
    with get_session() as s:
        plan = s.query(Plan).filter_by(id=plan_id).first()
        error = plan_sale_error(
            exists=plan is not None,
            is_active=bool(plan and plan.is_active),
            price=plan.price if plan else None,
            mode=sale_mode(),
            has_active_panel=_plan_has_active_panel(s, plan_id) if plan else False,
        )
        if error:
            await call.answer(error, show_alert=True)
            return
        text = t("plan_card", lang, title=plan.title, desc=plan.description or "",
                 gb=_gb_text(plan, lang), days=_days_text(plan, lang),
                 price=format_toman(plan.price))
        # مقایسه آسان: قیمت هر گیگ / هر روز
        if plan.price:
            bits = []
            if plan.gb:
                bits.append(f"گیگی {int(round(plan.price / plan.gb)):,} تومان" if lang == "fa"
                            else f"{int(round(plan.price / plan.gb)):,} per GB")
            if plan.days:
                bits.append(f"روزی {int(round(plan.price / plan.days)):,} تومان" if lang == "fa"
                            else f"{int(round(plan.price / plan.days)):,} per day")
            if bits:
                text += "\n💡 " + " • ".join(bits)
    await call.message.edit_text(text, reply_markup=confirm_buy_kb(plan_id, lang))


@router.callback_query(F.data == "buy:back")
async def buy_back(call: CallbackQuery):
    lang = repo.get_lang(call.from_user.id)
    with get_session() as s:
        cats = [c[0] for c in s.query(Plan.category)
                .filter(Plan.is_active.is_(True)).distinct().all()]
    await call.message.edit_text(t("choose_category", lang), reply_markup=categories_kb(cats, lang))


@router.callback_query(F.data.startswith("buyconfirm:"))
async def buy_confirm(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    raw = call.data.split(":")[1]
    if not raw.isdigit():
        await call.answer("یافت نشد", show_alert=True)
        return
    plan_id = int(raw)

    from app.services.settings_store import sale_mode
    with get_session() as s:
        plan = s.query(Plan).filter_by(id=plan_id).first()
        error = plan_sale_error(
            exists=plan is not None,
            is_active=bool(plan and plan.is_active),
            price=plan.price if plan else None,
            mode=sale_mode(),
            has_active_panel=_plan_has_active_panel(s, plan_id) if plan else False,
        )
        if error:
            await call.answer(error, show_alert=True)
            return

    await state.update_data(plan_id=plan_id, discount=None, ui_msg_id=call.message.message_id)
    await state.set_state(BuyStates.discount)
    await call.message.edit_text(t("discount_prompt", lang), reply_markup=_discount_kb(lang))
    await call.answer()


@router.callback_query(F.data == "disc:skip", BuyStates.discount)
async def discount_skip(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if not data.get("plan_id"):
        await call.answer("منقضی شده، دوباره تلاش کنید", show_alert=True)
        await state.clear()
        return
    await call.answer()
    await _ask_custom_name(call.message, state, call.from_user.id, edit=True)


@router.message(BuyStates.discount)
async def discount_received(message: Message, state: FSMContext):
    lang = repo.get_lang(message.from_user.id)
    code = (message.text or "").strip()
    if code in ("/skip", "-"):
        await _ask_custom_name(message, state, message.from_user.id)
        return
    d = discount.validate(code)
    if not d:
        await _advance(message, state, t("discount_invalid", lang),
                       reply_markup=_discount_kb(lang))
        return
    await state.update_data(discount=d)
    applied = t("discount_applied", lang, percent=d["percent"])
    name_prompt = t("ask_custom_name", lang)
    await state.set_state(BuyStates.custom_name)
    await _advance(message, state, f"{applied}\n\n{name_prompt}",
                   reply_markup=custom_name_kb(lang))


async def _grant_milestone_rewards(bot, buyer_tg_id: int, amount: float) -> None:
    try:
        rewards = await referral.evaluate_milestone_after_purchase(bot, buyer_tg_id, amount)
        if not rewards:
            return
        referrer_tg = repo.get_referrer_id(buyer_tg_id)
        if not referrer_tg:
            return
        lang_ref = repo.get_lang(referrer_tg)
        size = referral.milestone_size()
        days = referral.milestone_days()
        for result in rewards:
            try:
                await bot.send_message(
                    referrer_tg,
                    t("ref_milestone_service_granted", lang_ref, n=size, days=days,
                      link=result.get("pretty_sub_link") or result.get("config", "")),
                    parse_mode="HTML",
                )
            except Exception:
                pass
    except Exception:
        pass


async def _finalize_purchase(bot, tg_id: int, plan_id: int, lang: str,
                              custom_name: str, edit_message: Message,
                              discount_info: dict | None = None) -> None:
    # اعتبارسنجی دوباره در لحظه‌ی نهایی‌سازی (نه فقط هنگام نمایش منو):
    # پلن فعال، قیمت سالم، حالت فروش مجاز و پنل فعال.
    from app.services.settings_store import sale_mode
    with get_session() as s:
        plan = s.query(Plan).filter_by(id=plan_id).first()
        error = plan_sale_error(
            exists=plan is not None,
            is_active=bool(plan and plan.is_active),
            price=plan.price if plan else None,
            mode=sale_mode(),
            has_active_panel=_plan_has_active_panel(s, plan_id) if plan else False,
        )
        if error:
            await edit_message.edit_text(error)
            return
        price = float(plan.price)
        title = plan.title
        plan_gb = plan.gb

    # درصد تخفیف از دیتابیس بازخوانی می‌شود، نه اسنپ‌شات FSM
    fresh = _fresh_discount(discount_info)
    if discount_info and not fresh:
        await edit_message.answer(
            "⚠️ کد تخفیف دیگر قابل استفاده نیست؛ خرید با قیمت کامل ادامه می‌یابد."
        )
    discount_info = fresh

    # رزرو کد تخفیف
    consumed_code_id = None
    if discount_info:
        if discount.try_consume(discount_info["id"]):
            consumed_code_id = discount_info["id"]
        else:
            await edit_message.answer(
                "⚠️ کد تخفیف دیگر قابل استفاده نیست؛ خرید با قیمت کامل ادامه می‌یابد."
            )
            discount_info = None

    percent = discount.clamp_percent(discount_info["percent"]) if discount_info else 0
    final_price = float(discount.apply_price(price, percent)) if percent else price

    # ===== کسر گیگ رایگان (بخش D) =====
    # تا حدی که موجودی free_gb کاربر پوشش می‌دهد، از قیمت کم می‌شود.
    # مقدار کسری (مثلاً ۰٫۹ گیگ) دقیقاً و اتمیک مصرف می‌شود؛ قبلاً int()
    # می‌شد و همان ۰٫۹ گیگ در هر خرید دوباره تخفیف می‌داد.
    free_used_gb: float = 0.0
    free_discount_amount: float = 0.0
    if plan_gb and plan_gb > 0 and final_price > 0:
        avail_free = wallet.get_free_gb(tg_id)
        usable_gb, _est_discount, _est_payable = free_gb_plan_discount(
            final_price, plan_gb, avail_free)
        if usable_gb > 0:
            free_used_gb = wallet.consume_free_gb(tg_id, usable_gb)
            if free_used_gb > 0:
                price_per_gb_unit = final_price / plan_gb
                free_discount_amount = min(free_used_gb * price_per_gb_unit,
                                           final_price)
                final_price = max(0.0, final_price - free_discount_amount)

    desc = f"خرید پلن {title}" + (f" (تخفیف {percent}%)" if percent else "")
    if free_used_gb:
        desc += f" (گیگ رایگان: {round(free_used_gb, 3)})"

    def _restore_free(n: float):
        if n and n > 0:
            wallet.add_free_gb(tg_id, n, description="بازگشت گیگ رایگان خرید ناموفق")

    balance = wallet.get_balance(tg_id)
    if balance < final_price:
        if consumed_code_id:
            discount.release(consumed_code_id)
        _restore_free(free_used_gb)
        await edit_message.edit_text(t("insufficient_balance", lang,
                                        balance=format_toman(balance),
                                        price=format_toman(final_price)),
                                     reply_markup=back_to_menu_kb(lang))
        return

    if final_price > 0 and not wallet.deduct(tg_id, final_price, description=desc):
        if consumed_code_id:
            discount.release(consumed_code_id)
        _restore_free(free_used_gb)
        await edit_message.edit_text(t("insufficient_balance", lang,
                                        balance=format_toman(balance),
                                        price=format_toman(final_price)),
                                     reply_markup=back_to_menu_kb(lang))
        return

    await edit_message.edit_text("⏳ در حال ساخت سرویس..." if lang == "fa" else "⏳ Creating service...")
    try:
        res = await provisioning.create_service(tg_id, plan_id, custom_name=custom_name)
    except Exception as e:
        if final_price > 0:
            wallet.add_balance(tg_id, final_price, kind="refund",
                               description=f"بازگشت وجه خرید ناموفق: {e}")
        if consumed_code_id:
            discount.release(consumed_code_id)
        _restore_free(free_used_gb)
        await edit_message.edit_text(
            f"❌ خطا در ساخت سرویس و بازگشت وجه:\n{e}", parse_mode=None
        )
        return

    log_action(tg_id, "purchase",
               f"plan={plan_id} service={res['service_id']} paid={final_price} "
               f"discount={percent} free_gb={free_used_gb}")

    config_block = config_delivery_text(res["config"], res.get("pretty_sub_link", ""), lang)
    msg = t("buy_success", lang, config=config_block)
    if free_used_gb:
        msg += "\n\n" + t("buy_breakdown_free", lang,
                           free_gb=round(free_used_gb, 3),
                           discount=format_toman(free_discount_amount))
    if res.get("post_text"):
        msg += f"\n\n{res['post_text']}"
    await edit_message.edit_text(msg, parse_mode="HTML",
                                 reply_markup=delivery_kb(res["service_id"], lang))

    await _grant_milestone_rewards(bot, tg_id, final_price)


@router.callback_query(F.data == "name:skip", BuyStates.custom_name)
async def name_skip(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    data = await state.get_data()
    plan_id = data.get("plan_id")
    disc = data.get("discount")
    await state.clear()
    if not plan_id:
        await call.answer("منقضی شده، دوباره تلاش کنید", show_alert=True)
        return
    await call.answer()
    await _finalize_purchase(call.bot, call.from_user.id, plan_id, lang, "", call.message,
                             discount_info=disc)


@router.message(BuyStates.custom_name)
async def name_received(message: Message, state: FSMContext):
    lang = repo.get_lang(message.from_user.id)
    data = await state.get_data()
    plan_id = data.get("plan_id")
    disc = data.get("discount")
    if not plan_id:
        await state.clear()
        await message.answer("منقضی شده، دوباره تلاش کنید.")
        return

    raw_name = (message.text or "").strip()
    clean_name = provisioning.sanitize_custom_name(raw_name)
    if not clean_name:
        await _advance(message, state, t("custom_name_invalid", lang),
                       reply_markup=custom_name_kb(lang))
        return

    sent = await _advance(message, state, "⏳" if lang == "fa" else "⏳")
    await state.clear()
    await _finalize_purchase(message.bot, message.from_user.id, plan_id, lang, clean_name, sent,
                             discount_info=disc)


# ==================== جریان فروش حجمی (بخش C) ====================

def _fresh_volume_panel(panel_id: int):
    """پنل حجمی را تازه از دیتابیس می‌خواند و اعتبارسنجی می‌کند.

    خروجی: (panel_dict | None, error | None). قیمت/حداقل از اسنپ‌شات FSM
    خوانده نمی‌شود تا تغییر قیمت یا غیرفعال‌شدن پنل وسط خرید اعمال شود.
    """
    from app.services.settings_store import sale_mode
    with get_session() as s:
        panel = s.query(Panel).filter_by(id=panel_id).first()
        error = volume_sale_error(
            exists=panel is not None,
            is_active=bool(panel and panel.is_active),
            price_per_gb=getattr(panel, "price_per_gb", None) if panel else None,
            mode=sale_mode(),
        )
        if error:
            return None, error
        return {
            "id": panel.id,
            "name": panel.name,
            "price_per_gb": float(panel.price_per_gb),
            "min_gb": max(1, int(getattr(panel, "min_gb", 1) or 1)),
        }, None


@router.callback_query(F.data.startswith("vol:panel:"))
async def vol_panel_chosen(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    raw = call.data.split(":")[2]
    if not raw.isdigit():
        await call.answer("این سرور دیگر موجود نیست", show_alert=True)
        return
    panel_id = int(raw)
    panel, error = _fresh_volume_panel(panel_id)
    if error:
        await call.answer(error, show_alert=True)
        return
    price_per_gb = panel["price_per_gb"]
    min_gb = panel["min_gb"]
    panel_name = panel["name"]

    await state.update_data(vol_panel_id=panel_id, vol_price_per_gb=price_per_gb,
                             vol_min_gb=min_gb, vol_panel_name=panel_name,
                             ui_msg_id=call.message.message_id)
    await state.set_state(BuyStates.volume_gb)

    msg = t("vol_ask_gb", lang, min_gb=min_gb,
            price=format_toman(price_per_gb))
    cancel_kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb(t("cancel", lang), style=DANGER, callback_data="state:cancel")]
    ])
    await call.message.edit_text(msg, reply_markup=cancel_kb)
    await call.answer()


@router.message(BuyStates.volume_gb)
async def vol_gb_received(message: Message, state: FSMContext):
    lang = repo.get_lang(message.from_user.id)
    data = await state.get_data()
    panel_id = data.get("vol_panel_id")

    cancel_kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb(t("cancel", lang), style=DANGER, callback_data="state:cancel")]
    ])
    # پنل/قیمت تازه خوانده می‌شود، نه اسنپ‌شات FSM
    panel, error = _fresh_volume_panel(panel_id) if panel_id else (None, "منقضی شده، دوباره تلاش کنید")
    if error:
        await _advance(message, state, error, reply_markup=cancel_kb)
        return
    price_per_gb = panel["price_per_gb"]
    min_gb = panel["min_gb"]
    panel_name = panel["name"]

    text = (message.text or "").strip()
    if not text.isdigit():
        await _advance(message, state, "⚠️ لطفاً فقط یک عدد صحیح ارسال کنید:",
                       reply_markup=cancel_kb)
        return

    total_gb = int(text)
    if total_gb < min_gb:
        await _advance(message, state, t("vol_min_error", lang, min_gb=min_gb),
                       reply_markup=cancel_kb)
        return
    if total_gb > MAX_VOLUME_GB:
        await _advance(message, state,
                       f"⚠️ حداکثر حجم هر سفارش {MAX_VOLUME_GB} گیگ است:",
                       reply_markup=cancel_kb)
        return

    total_price = total_gb * price_per_gb
    await state.update_data(vol_gb=total_gb, vol_total_price=total_price)

    # محاسبه گیگ رایگان قابل استفاده (بخش D — فروش حجمی)
    free_gb_balance = wallet.get_free_gb(message.from_user.id)
    used_free = min(free_gb_balance, float(total_gb))
    free_discount = used_free * price_per_gb
    final_price = max(0.0, total_price - free_discount)

    balance = wallet.get_balance(message.from_user.id)

    if used_free > 0:
        summary = t("vol_summary_free", lang,
                    server=panel_name,
                    gb=total_gb,
                    price=format_toman(total_price),
                    free_gb=round(used_free, 2),
                    discount=format_toman(free_discount),
                    final_price=format_toman(final_price),
                    balance=format_toman(balance))
    else:
        summary = t("vol_summary", lang,
                    server=panel_name,
                    gb=total_gb,
                    price=format_toman(total_price),
                    balance=format_toman(balance))
    await _advance(message, state, summary, reply_markup=vol_confirm_kb(panel_id, lang))


@router.callback_query(F.data.startswith("vol:confirm:"), BuyStates.volume_gb)
async def vol_confirm(call: CallbackQuery, state: FSMContext):
    """تأیید خرید حجمی — بررسی موجودی، سپس درخواست نام دلخواه."""
    lang = repo.get_lang(call.from_user.id)
    data = await state.get_data()
    # پنل از state خوانده می‌شود؛ آی‌دی داخل callback قابل دستکاری است و
    # باید با state یکی باشد.
    panel_id = data.get("vol_panel_id")
    total_gb = data.get("vol_gb")

    if not panel_id or not total_gb or call.data.split(":")[2] != str(panel_id):
        await call.answer("منقضی شده، دوباره تلاش کنید", show_alert=True)
        await state.clear()
        return

    panel, error = _fresh_volume_panel(panel_id)
    if error:
        await call.answer(error, show_alert=True)
        await state.clear()
        return
    from app.services.settings_store import sale_mode
    error = volume_sale_error(
        exists=True, is_active=True, price_per_gb=panel["price_per_gb"],
        mode=sale_mode(), total_gb=total_gb, min_gb=panel["min_gb"])
    if error:
        await call.answer(error, show_alert=True)
        await state.clear()
        return
    price_per_gb = panel["price_per_gb"]
    total_price = total_gb * price_per_gb
    await state.update_data(vol_total_price=total_price,
                            vol_price_per_gb=price_per_gb)

    # بررسی اولیه موجودی با احتساب گیگ رایگان (بخش D — فروش حجمی)
    tg_id = call.from_user.id
    free_gb_balance = wallet.get_free_gb(tg_id)
    used_free = min(free_gb_balance, float(total_gb))
    payable = max(0.0, total_price - used_free * price_per_gb)

    balance = wallet.get_balance(tg_id)
    if balance < payable:
        await state.clear()
        await call.answer()
        await call.message.edit_text(
            t("insufficient_balance", lang,
              balance=format_toman(balance), price=format_toman(payable)),
            reply_markup=back_to_menu_kb(lang),
        )
        return

    # موجودی کافی است — درخواست نام دلخواه
    await state.set_state(BuyStates.volume_name)
    await call.answer()
    skip_label = t("skip_custom_name", lang)
    await call.message.edit_text(
        t("ask_custom_name", lang),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [ikb(skip_label, style=PRIMARY, callback_data="vol:name:skip")],
            [ikb(t("cancel", lang), style=DANGER, callback_data="state:cancel")],
        ]),
    )


async def _finalize_volume_purchase(bot, tg_id: int, lang: str,
                                    panel_id: int, total_gb: int,
                                    total_price: float,
                                    custom_name: str,
                                    edit_msg) -> None:
    """کسر گیگ رایگان + کیف‌پول و ساخت سرویس حجمی. edit_msg: شیء Message برای ویرایش."""
    # اعتبارسنجی نهایی با داده‌ی تازه‌ی پنل؛ total_price ورودی (اسنپ‌شات FSM)
    # ملاک نیست و قیمت از price_per_gb فعلی پنل دوباره حساب می‌شود.
    panel, error = _fresh_volume_panel(panel_id)
    if not error:
        from app.services.settings_store import sale_mode
        error = volume_sale_error(
            exists=True, is_active=True, price_per_gb=panel["price_per_gb"],
            mode=sale_mode(), total_gb=total_gb, min_gb=panel["min_gb"])
    if error:
        await edit_msg.edit_text(error)
        return
    price_per_gb = panel["price_per_gb"]
    total_price = total_gb * price_per_gb

    # ===== کسر گیگ رایگان (بخش D — فروش حجمی) =====
    free_gb_balance = wallet.get_free_gb(tg_id)
    usable_gb = min(free_gb_balance, float(total_gb))
    free_discount_amount = usable_gb * price_per_gb
    final_price = max(0.0, total_price - free_discount_amount)

    # کسر اتمیک گیگ رایگان از کیف پول
    free_used_gb: float = 0.0
    if usable_gb > 0:
        free_used_gb = wallet.consume_free_gb(tg_id, usable_gb)
        final_price = max(0.0, total_price - free_used_gb * price_per_gb)

    def _restore_free(n: float) -> None:
        if n > 0:
            wallet.add_free_gb(tg_id, n, description="بازگشت گیگ رایگان سرویس حجمی ناموفق")

    desc = f"خرید سرویس حجمی {total_gb}GB"
    if free_used_gb:
        desc += f" (گیگ رایگان: {round(free_used_gb, 2)})"

    if final_price > 0 and not wallet.deduct(tg_id, final_price, description=desc):
        _restore_free(free_used_gb)
        balance = wallet.get_balance(tg_id)
        await edit_msg.edit_text(
            t("insufficient_balance", lang,
              balance=format_toman(balance), price=format_toman(final_price)),
            reply_markup=back_to_menu_kb(lang),
        )
        return

    await edit_msg.edit_text("⏳ در حال ساخت سرویس..." if lang == "fa" else "⏳ Creating service...")
    try:
        res = await provisioning.create_volume_service(
            tg_id, panel_id, total_gb, custom_name=custom_name)
    except Exception as e:
        if final_price > 0:
            wallet.add_balance(tg_id, final_price, kind="refund",
                               description=f"بازگشت وجه سرویس حجمی ناموفق: {e}")
        _restore_free(free_used_gb)
        await edit_msg.edit_text(
            f"❌ خطا در ساخت سرویس و بازگشت وجه:\n{e}", parse_mode=None
        )
        return

    log_action(tg_id, "purchase_volume",
               f"panel={panel_id} gb={total_gb} service={res['service_id']} paid={final_price} free_gb={free_used_gb}")
    config_block = config_delivery_text(res["config"], res.get("pretty_sub_link", ""), lang)
    msg = t("buy_success", lang, config=config_block)
    if free_used_gb:
        breakdown = t("buy_breakdown_free", lang,
                      free_gb=round(free_used_gb, 2),
                      discount=format_toman(free_used_gb * price_per_gb))
        msg = breakdown + "\n\n" + msg
    await edit_msg.edit_text(msg, parse_mode="HTML",
                             reply_markup=delivery_kb(res["service_id"], lang))


@router.callback_query(F.data == "vol:name:skip", BuyStates.volume_name)
async def vol_name_skip(call: CallbackQuery, state: FSMContext):
    """رد کردن نام دلخواه در فروش حجمی."""
    lang = repo.get_lang(call.from_user.id)
    data = await state.get_data()
    panel_id = data.get("vol_panel_id")
    total_gb = data.get("vol_gb")
    total_price = float(data.get("vol_total_price", 0))
    await state.clear()
    if not panel_id or not total_gb:
        await call.answer("منقضی شده، دوباره تلاش کنید", show_alert=True)
        return
    await call.answer()
    await _finalize_volume_purchase(
        call.bot, call.from_user.id, lang,
        panel_id, total_gb, total_price, "", call.message)


@router.message(BuyStates.volume_name)
async def vol_name_received(message: Message, state: FSMContext):
    """دریافت نام دلخواه برای سرویس حجمی."""
    lang = repo.get_lang(message.from_user.id)
    data = await state.get_data()
    panel_id = data.get("vol_panel_id")
    total_gb = data.get("vol_gb")
    total_price = float(data.get("vol_total_price", 0))

    if not panel_id or not total_gb:
        await state.clear()
        await message.answer("منقضی شده، دوباره تلاش کنید.")
        return

    raw_name = (message.text or "").strip()
    clean_name = provisioning.sanitize_custom_name(raw_name)
    if not clean_name:
        await _advance(
            message, state,
            t("custom_name_invalid", lang),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [ikb(t("skip_custom_name", lang), style=PRIMARY,
                     callback_data="vol:name:skip")],
                [ikb(t("cancel", lang), style=DANGER, callback_data="state:cancel")],
            ]),
        )
        return

    sent = await _advance(message, state, "⏳" if lang == "fa" else "⏳")
    await state.clear()
    await _finalize_volume_purchase(
        message.bot, message.from_user.id, lang,
        panel_id, total_gb, total_price, clean_name, sent)
