# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""کیف پول و شروع فرایند شارژ با نمایش نرخ زنده"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from app.handlers.states import ChargeStates
from app.keyboards.menus import back_to_menu_kb, cancel_home_kb, cancel_only_kb, wallet_page_kb
from app.keyboards.styled import DANGER, PRIMARY, SUCCESS, ikb
from app.services import pricing, repo, wallet
from app.utils.helpers import format_toman
from app.utils.i18n import t

router = Router()


def _fmt_gb(gb: float) -> str:
    """نمایش تمیز گیگ: عدد صحیح بدون اعشار، در غیر این صورت با یک رقم اعشار."""
    return str(int(gb)) if float(gb).is_integer() else f"{gb:.1f}"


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


@router.callback_query(F.data == "menu:wallet")
async def wallet_info(update):
    from aiogram.types import CallbackQuery as CQ
    lang = repo.get_lang(update.from_user.id)
    bal = wallet.get_balance(update.from_user.id)
    fg = wallet.get_free_gb(update.from_user.id)
    text = t("wallet_page", lang, balance=format_toman(bal), free_gb=_fmt_gb(fg))
    kb = wallet_page_kb(lang)
    if isinstance(update, CQ):
        try:
            await update.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        except Exception:
            await update.message.answer(text, reply_markup=kb, parse_mode="HTML")
        await update.answer()
    else:
        await update.answer(text, reply_markup=kb, parse_mode="HTML")


@router.callback_query(F.data == "wallet:charge")
async def wallet_charge_cb(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    await state.set_state(ChargeStates.amount)
    await state.update_data(ui_msg_id=call.message.message_id)
    try:
        await call.message.edit_text(t("charge_prompt", lang), reply_markup=cancel_only_kb(lang))
    except Exception:
        await call.message.answer(t("charge_prompt", lang), reply_markup=cancel_only_kb(lang))
    await call.answer()


@router.callback_query(F.data == "wallet:history")
async def wallet_history_cb(call: CallbackQuery):
    lang = repo.get_lang(call.from_user.id)
    from app.database.db import get_session
    from app.database.models import Transaction, User
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=call.from_user.id).first()
        txs = (s.query(Transaction)
               .filter(Transaction.user_id == u.id)
               .order_by(Transaction.id.desc()).limit(15).all()) if u else []
        rows = [(tx.kind, tx.amount, tx.status, tx.description or "",
                 tx.created_at) for tx in txs]
    if not rows:
        await call.answer(t("no_transactions", lang), show_alert=True)
        return
    lines = [t("tx_history_title", lang)]
    for kind, amount, status, desc, created in rows:
        date = created.strftime("%Y-%m-%d") if created else "—"
        if kind == "free_gb":
            lines.append(f"🎁 {desc} — {date}")
        else:
            sign = "➕" if (amount or 0) >= 0 else "➖"
            lines.append(f"{sign} {format_toman(abs(amount or 0))} ت — {desc or kind} ({status}) — {date}")
    back_kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("🔙 بازگشت" if lang == "fa" else "🔙 Back", style=PRIMARY, callback_data="menu:wallet")],
    ])
    try:
        await call.message.edit_text("\n".join(lines), reply_markup=back_kb)
    except Exception:
        await call.message.answer("\n".join(lines), reply_markup=back_kb)
    await call.answer()


@router.callback_query(F.data == "wallet:purchases")
async def wallet_purchases_cb(call: CallbackQuery):
    """تاریخچه خریدها — فقط تراکنش‌های نوع purchase و renew."""
    lang = repo.get_lang(call.from_user.id)
    from app.database.db import get_session
    from app.database.models import Transaction, User
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=call.from_user.id).first()
        txs = (s.query(Transaction)
               .filter(
                   Transaction.user_id == u.id,
                   Transaction.kind.in_(["purchase", "renew", "upgrade"]),
               )
               .order_by(Transaction.id.desc()).limit(20).all()) if u else []
        rows = [(tx.kind, tx.amount, tx.status, tx.description or "",
                 tx.created_at) for tx in txs]

    if not rows:
        no_msg = "هنوز هیچ خریدی ثبت نشده." if lang == "fa" else "No purchases yet."
        await call.answer(no_msg, show_alert=True)
        return

    kind_icon = {"purchase": "🛒", "renew": "🔄", "upgrade": "⬆️"}
    title = "🛒 <b>تاریخچه خریدها</b>\n" if lang == "fa" else "🛒 <b>Purchase History</b>\n"
    lines = [title]
    total = 0.0
    for kind, amount, _status, desc, created in rows:
        date = created.strftime("%Y-%m-%d") if created else "—"
        amt = abs(amount or 0)
        total += amt
        icon = kind_icon.get(kind, "🛒")
        lines.append(f"{icon} {format_toman(amt)} ت — {desc or kind} — <code>{date}</code>")

    lines.append("")
    if lang == "fa":
        lines.append(f"📊 جمع کل: <b>{format_toman(total)} تومان</b>")
    else:
        lines.append(f"📊 Total: <b>{format_toman(total)} T</b>")

    back_kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("🔙 بازگشت" if lang == "fa" else "🔙 Back", style=PRIMARY, callback_data="menu:wallet")],
    ])
    try:
        await call.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=back_kb)
    except Exception:
        await call.message.answer("\n".join(lines), parse_mode="HTML", reply_markup=back_kb)
    await call.answer()


async def charge_start(message: Message, state: FSMContext):
    lang = repo.get_lang(message.from_user.id)
    await state.set_state(ChargeStates.amount)
    await message.answer(t("charge_prompt", lang), reply_markup=cancel_only_kb(lang))


def _methods_kb(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb(t("pay_card", lang), style=SUCCESS, callback_data="pay:card")],
        [ikb("🪙 Gram (تأیید خودکار)", style=PRIMARY, callback_data="pay:ton")],
        [ikb("💎 Telegram Stars", style=PRIMARY, callback_data="pay:stars")],
        [ikb(t("cancel", lang), style=DANGER, callback_data="state:cancel")],
    ])


MIN_TOPUP_TOMAN = 1000
MAX_TOPUP_TOMAN = 100_000_000  # سقف منطقی هر شارژ (جلوگیری از مبلغ‌های نجومی/اشتباه تایپی)


@router.message(ChargeStates.amount)
async def charge_amount(message: Message, state: FSMContext):
    lang = repo.get_lang(message.from_user.id)
    raw = (message.text or "").replace(",", "").replace("،", "").strip()
    if len(raw) > 12 or not raw.isdigit() or not (MIN_TOPUP_TOMAN <= int(raw) <= MAX_TOPUP_TOMAN):
        await _advance(
            message, state,
            "⚠️ مبلغ نامعتبر است.\nحداقل مبلغ شارژ ۱۰۰۰ و حداکثر ۱۰۰ میلیون تومان می‌باشد."
            if lang == "fa"
            else "⚠️ Invalid amount. Top-up must be between 1,000 and 100,000,000 Toman.",
            reply_markup=cancel_only_kb(lang),
        )
        return
    amount = int(raw)
    await state.update_data(amount=amount)

    # نمایش نرخ زنده تبدیل
    q = await pricing.quote(amount)
    if lang == "fa":
        text = (
            f"💱 معادل لحظه‌ای مبلغ {format_toman(amount)} تومان:\n\n"
            f"• 💵 دلار: ${q['usd']}\n"
            f"• 🪙 Gram: {q['ton']} GRAM  (نرخ هر Gram: ${q['ton_usd']})\n"
            f"• 💎 Stars: {q['stars']} ⭐️\n\n"
            f"(نرخ دلار: {format_toman(q['usd_toman'])} تومان)\n\n"
            "روش پرداخت را انتخاب کنید:"
        )
    else:
        text = (
            f"💱 Equivalent of {format_toman(amount)} Toman:\n\n"
            f"• 💵 USD: ${q['usd']}\n"
            f"• 🪙 TON: {q['ton']} TON  (TON rate: ${q['ton_usd']})\n"
            f"• 💎 Stars: {q['stars']} ⭐️\n\n"
            f"(USD rate: {format_toman(q['usd_toman'])} Toman)\n\n"
            "Choose a payment method:"
        )
    await state.set_state(ChargeStates.method)
    await _advance(message, state, text, reply_markup=_methods_kb(lang))


# ============ 🎁 هدیه‌دادن موجودی به دوست ============
from app.handlers.states import GiftStates  # noqa: E402


@router.callback_query(F.data == "wallet:gift")
async def gift_start(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    bal = wallet.get_balance(call.from_user.id)
    if bal <= 0:
        no_bal = ("💰 موجودی کیف پول شما صفر است." if lang == "fa"
                  else "💰 Your wallet balance is zero.")
        await call.answer(no_bal, show_alert=True)
        return
    await state.set_state(GiftStates.target)
    await state.update_data(ui_msg_id=call.message.message_id)
    prompt = (
        f"🎁 <b>هدیه به دوست</b>\nموجودی فعلی شما: <b>{format_toman(bal)} تومان</b>\n\n"
        "آیدی عددی یا یوزرنیم (با یا بدون @) گیرنده را بفرستید:"
        if lang == "fa" else
        f"🎁 <b>Gift to Friend</b>\nYour balance: <b>{format_toman(bal)} Toman</b>\n\n"
        "Send the recipient's numeric ID or username:"
    )
    try:
        await call.message.edit_text(prompt, parse_mode="HTML", reply_markup=cancel_only_kb(lang))
    except Exception:
        await call.message.answer(prompt, parse_mode="HTML", reply_markup=cancel_only_kb(lang))
    await call.answer()


@router.message(GiftStates.target)
async def gift_target(message: Message, state: FSMContext):
    lang = repo.get_lang(message.from_user.id)
    target = repo.find_user_by_identifier(message.text or "")
    if not target:
        err = ("❌ کاربری با این مشخصات پیدا نشد. دوباره امتحان کنید یا روی «لغو» بزنید."
               if lang == "fa" else
               "❌ User not found. Try again or tap Cancel.")
        await _advance(message, state, err, reply_markup=cancel_only_kb(lang))
        return
    if target["tg_id"] == message.from_user.id:
        err = ("❌ نمی‌توانید به خودتان هدیه بدهید." if lang == "fa"
               else "❌ You can't gift yourself.")
        await _advance(message, state, err, reply_markup=cancel_only_kb(lang))
        return
    await state.update_data(gift_target_tg_id=target["tg_id"],
                            gift_target_name=target.get("username") or str(target["tg_id"]))
    await state.set_state(GiftStates.amount)
    ask = (f"مبلغ هدیه به @{target['username']} را به تومان بفرستید:"
           if target.get("username") else
           f"مبلغ هدیه به کاربر {target['tg_id']} را به تومان بفرستید:") if lang == "fa" else \
          "Enter the gift amount (Toman):"
    await _advance(message, state, ask, reply_markup=cancel_only_kb(lang))


@router.message(GiftStates.amount)
async def gift_amount(message: Message, state: FSMContext):
    lang = repo.get_lang(message.from_user.id)
    raw = (message.text or "").replace(",", "").strip()
    if len(raw) > 12 or not raw.isdigit() or int(raw) <= 0:
        err = ("❌ لطفاً فقط عدد مثبت بفرستید." if lang == "fa"
               else "❌ Please send a positive number.")
        await _advance(message, state, err, reply_markup=cancel_only_kb(lang))
        return
    amount = float(int(raw))
    bal = wallet.get_balance(message.from_user.id)
    if amount > bal:
        err = (f"❌ موجودی کافی نیست. موجودی شما: {format_toman(bal)} تومان"
               if lang == "fa" else
               f"❌ Insufficient balance. Your balance: {format_toman(bal)} Toman")
        await _advance(message, state, err, reply_markup=cancel_only_kb(lang))
        return

    data = await state.get_data()
    await state.update_data(gift_amount=amount)
    await state.set_state(GiftStates.confirm)
    target_name = data.get("gift_target_name")
    confirm_kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("✅ تأیید و ارسال" if lang == "fa" else "✅ Confirm", style=SUCCESS,
             callback_data="gift:confirm"),
         ikb("❌ انصراف" if lang == "fa" else "❌ Cancel", style=DANGER,
             callback_data="gift:cancel")],
    ])
    text = (f"🎁 <b>{format_toman(amount)} تومان</b> به <b>{target_name}</b> هدیه داده شود؟"
            if lang == "fa" else
            f"🎁 Send <b>{format_toman(amount)} Toman</b> to <b>{target_name}</b>?")
    await _advance(message, state, text, reply_markup=confirm_kb, parse_mode="HTML")


@router.callback_query(F.data == "gift:cancel", GiftStates.confirm)
async def gift_cancel(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    await state.clear()
    await call.message.edit_text("لغو شد." if lang == "fa" else "Cancelled.",
                                 reply_markup=wallet_page_kb(lang))
    await call.answer()


@router.callback_query(F.data == "gift:confirm", GiftStates.confirm)
async def gift_confirm(call: CallbackQuery, state: FSMContext, bot):
    lang = repo.get_lang(call.from_user.id)
    data = await state.get_data()
    target_tg_id = data.get("gift_target_tg_id")
    amount = data.get("gift_amount")
    await state.clear()

    ok, err = wallet.transfer_balance(call.from_user.id, target_tg_id, amount)
    if not ok:
        await call.message.edit_text(f"❌ انتقال ناموفق: {err}" if lang == "fa"
                                     else f"❌ Transfer failed: {err}")
        await call.answer()
        return

    await call.message.edit_text(
        f"✅ {format_toman(amount)} تومان با موفقیت هدیه داده شد." if lang == "fa"
        else f"✅ {format_toman(amount)} Toman gifted successfully."
    )
    try:
        recv_lang = repo.get_lang(target_tg_id)
        note = (f"🎁 شما {format_toman(amount)} تومان از یک دوست هدیه گرفتید!"
                if recv_lang == "fa" else
                f"🎁 You received a gift of {format_toman(amount)} Toman!")
        await bot.send_message(target_tg_id, note)
    except Exception:
        pass  # اگر کاربر ربات را بلاک کرده باشد، فقط ارسال پیام هدیه سایلنت رد می‌شود
    await call.answer()
