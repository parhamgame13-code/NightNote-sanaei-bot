# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""پرداخت‌ها: کارت‌به‌کارت، TON (تأیید خودکار) و Telegram Stars (تأیید خودکار)

جریان Telegram Stars:
  ① کاربر مبلغ تومانی وارد می‌کند → ② ربات تعداد ⭐️ معادل را محاسبه و invoice می‌فرستد
  ③ Telegram pre_checkout_query → ربات payload و مبلغ را تأیید می‌کند
  ④ کاربر پرداخت می‌کند → successful_payment → موجودی کیف پول اعتباردهی می‌شود

نکات فنی Stars:
  • currency = "XTR" (کد ارز Stars)
  • provider_token = "" (Stars نیاز به provider ندارد)
  • حداقل مقدار: ۱ ستاره
  • refund از طریق Bot API: bot.refund_star_payment(user_id, telegram_payment_charge_id)
  • charge_id در فیلد pay_code تراکنش ذخیره می‌شود تا در صورت نیاز refund شود

جریان anti-tampering:
  • payload = "topup:<toman_amount>:<expected_stars>"
  • در pre_checkout_query بررسی می‌شود که stars واقعی با expected_stars تطابق دارد
  • اگر ± STARS_TOLERANCE_PCT تفاوت داشت، پرداخت رد می‌شود
"""
from __future__ import annotations

import math
from typing import Optional

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (CallbackQuery, InlineKeyboardButton,
                           InlineKeyboardMarkup, LabeledPrice, Message,
                           PreCheckoutQuery)

from app.keyboards.styled import DANGER, PRIMARY, SUCCESS, ikb

from app.config import settings
from app.handlers.states import ChargeStates
from app.services import pricing, repo, ton, wallet
from app.services.settings_store import get_biz
from app.utils.helpers import code_html, esc, format_toman, log_action
from app.utils.i18n import t

router = Router()

# درصد تلورانس مجاز بین stars محاسبه‌شده و stars واقعی (به دلیل نوسان نرخ لحظه‌ای)
STARS_TOLERANCE_PCT = 10

# حداقل stars برای ارسال invoice (محدودیت Telegram)
STARS_MIN = 1


def _admin_receipt_kb(tx_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        ikb("✅ تایید", style=SUCCESS, callback_data=f"rcpt_ok:{tx_id}"),
        ikb("❌ رد", style=DANGER, callback_data=f"rcpt_no:{tx_id}"),
    ]])


def _stars_refund_kb(tx_id: int) -> InlineKeyboardMarkup:
    """کیبورد ادمین برای refund تراکنش Stars."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        ikb("↩️ بازگشت Stars به کاربر", style=DANGER, callback_data=f"stars_refund:{tx_id}"),
    ]])


# ─────────────────── کارت‌به‌کارت (تأیید دستی) ───────────────────

@router.callback_query(F.data == "pay:card", ChargeStates.method)
async def pay_card(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    data = await state.get_data()
    amount = data.get("amount", 0)
    await state.update_data(method="card")
    await state.set_state(ChargeStates.receipt)
    await call.message.edit_text(
        t("card_info", lang, amount=format_toman(amount),
          card=get_biz("card_number") or "—", holder=get_biz("card_holder") or "—"),
        parse_mode="HTML",
    )


# ─────────────────── TON (تأیید خودکار روی بلاکچین) ───────────────────

@router.callback_query(F.data == "pay:ton", ChargeStates.method)
async def pay_ton(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    data = await state.get_data()
    amount = data.get("amount", 0)
    wallet_addr = get_biz("ton_wallet")
    if not wallet_addr:
        await call.answer("آدرس Gram تنظیم نشده است. با پشتیبانی تماس بگیرید.", show_alert=True)
        return

    ton_amount = await pricing.toman_to_ton(amount)
    if ton_amount <= 0:
        await call.answer("خطا در محاسبه‌ی نرخ Gram. بعداً تلاش کنید.", show_alert=True)
        return

    pay_code = ton.gen_pay_code()
    tx_id = wallet.add_balance(
        call.from_user.id, amount, kind="ton", status="pending",
        description=f"شارژ Gram ({ton_amount} GRAM) - کد {pay_code} - در انتظار تأیید خودکار",
        ton_amount=ton_amount, pay_code=pay_code,
    )
    await state.clear()
    log_action(call.from_user.id, "ton_pending", f"tx={tx_id} ton={ton_amount} code={pay_code}")

    kb = InlineKeyboardMarkup(inline_keyboard=[[
        ikb("🔄 پرداخت کردم / بررسی", style=PRIMARY, callback_data=f"tonchk:{tx_id}")
    ]])
    if lang == "fa":
        text = (
            f"🪙 برای شارژ <b>{format_toman(amount)} تومان</b>، دقیقاً مبلغ زیر را به آدرس زیر واریز کنید:\n\n"
            f"💎 مبلغ: {code_html(str(ton_amount))} GRAM\n"
            f"📍 آدرس:\n{code_html(wallet_addr)}\n\n"
            f"⚠️ بسیار مهم: حتماً در فیلد «کامنت/Comment/Memo» تراکنش، دقیقاً این کد را بنویسید:\n"
            f"{code_html(pay_code)}\n\n"
            f"<blockquote>⏳ پس از واریز، چند دقیقه صبر کنید؛ پرداخت به‌صورت خودکار تأیید می‌شود. "
            f"برای بررسی فوری روی دکمه‌ی زیر بزنید.</blockquote>"
        )
    else:
        text = (
            f"🪙 To top up <b>{format_toman(amount)} Toman</b>, send exactly:\n\n"
            f"💎 Amount: {code_html(str(ton_amount))} GRAM\n"
            f"📍 Address:\n{code_html(wallet_addr)}\n\n"
            f"⚠️ Important: put this code in the transaction Comment/Memo:\n"
            f"{code_html(pay_code)}\n\n"
            f"<blockquote>⏳ It will be auto-confirmed within minutes. Tap below to check now.</blockquote>"
        )
    await call.message.edit_text(text, parse_mode="HTML", reply_markup=kb)


# ─────────────────── بررسی فوری TON ───────────────────

@router.callback_query(F.data.startswith("tonchk:"))
async def ton_check(call: CallbackQuery):
    tx_id = int(call.data.split(":")[1])
    await call.answer("در حال بررسی روی بلاکچین Gram…")
    try:
        res = await ton.verify_payment(tx_id)
    except Exception as e:
        await call.message.answer(f"❌ خطا در بررسی: {e}", parse_mode=None)
        return
    if res:
        try:
            await call.message.edit_text(
                f"✅ پرداخت Gram تأیید شد.\n{format_toman(res['amount'])} تومان به کیف پول شما اضافه شد.")
        except Exception:
            await call.message.answer(
                f"✅ پرداخت Gram تأیید شد.\n{format_toman(res['amount'])} تومان به کیف پول شما اضافه شد.")
        log_action(call.from_user.id, "ton_verified", f"tx={tx_id}")
    else:
        await call.message.answer(
            "⌛️ هنوز تراکنشی با این کد و مبلغ روی بلاکچین پیدا نشد.\n"
            "اگر تازه واریز کرده‌اید، چند دقیقه صبر کنید و دوباره «بررسی» بزنید. "
            "مطمئن شوید کد کامنت را دقیق وارد کرده‌اید.")


# ─────────────────── دریافت فیش (کارت / TON دستی) ───────────────────

@router.message(ChargeStates.receipt)
async def receive_receipt(message: Message, state: FSMContext):
    lang = repo.get_lang(message.from_user.id)
    data = await state.get_data()
    amount = data.get("amount", 0)
    method = data.get("method", "card")

    file_id = ""
    if message.photo:
        file_id = message.photo[-1].file_id
    elif message.document:
        file_id = message.document.file_id

    tx_id = wallet.add_balance(
        message.from_user.id, amount, kind=method, status="pending",
        description=f"شارژ {method} - در انتظار تایید", receipt_file_id=file_id,
    )
    await state.clear()
    await message.answer(t("receipt_received", lang))
    log_action(message.from_user.id, "receipt_submitted", f"tx={tx_id} method={method}")

    caption = (f"🧾 فیش جدید #{tx_id}\n👤 {esc(message.from_user.full_name)} "
               f"(@{esc(message.from_user.username)})\nID: {message.from_user.id}\n"
               f"💰 مبلغ: {format_toman(amount)} تومان\nروش: {method}")

    admin_ids = settings.ADMIN_IDS[:]
    receipt_channel = get_biz("receipt_channel_id")
    channel_id = None
    if receipt_channel:
        try:
            channel_id = int(receipt_channel)
        except ValueError:
            pass

    async def _deliver(chat_id: int) -> Optional[str]:
        """یک نسخه از اعلان فیش را به chat_id می‌فرستد. در صورت خطا، متن خطا را
        برمی‌گرداند (وگرنه None)."""
        try:
            if file_id and message.photo:
                await message.bot.send_photo(chat_id, file_id, caption=caption,
                                             reply_markup=_admin_receipt_kb(tx_id))
            elif file_id and message.document:
                # قبلاً فایل‌های ارسالی به‌صورت سند (نه عکس فشرده) اصلاً فوروارد
                # نمی‌شدند و فقط یک پیام متنی بدون فیش برای ادمین می‌رفت — همین‌جا
                # درست شده تا خودِ فایل هم پیوست شود.
                await message.bot.send_document(chat_id, file_id, caption=caption,
                                                reply_markup=_admin_receipt_kb(tx_id))
            else:
                await message.bot.send_message(chat_id, caption,
                                               reply_markup=_admin_receipt_kb(tx_id))
            return None
        except Exception as e:
            return str(e)

    admin_errors: dict[int, str] = {}
    for admin_id in admin_ids:
        err = await _deliver(admin_id)
        if err:
            admin_errors[admin_id] = err

    if channel_id is not None:
        err = await _deliver(channel_id)
        if err:
            # کانال/گروه تعیین‌شده جواب نداد — به جای بلعیدن خطا، فوراً به
            # ادمین‌هایی که پیام بهشون رسید هشدار می‌دهیم تا مشکل شناسایی شود
            # (معمولاً یعنی ربات توی اون کانال/گروه ادمین نیست، یا آیدی عددی
            # اشتباه وارد شده — برای سوپرگروه/کانال باید با -100 شروع بشه).
            warn = (f"⚠️ ارسال فیش #{tx_id} به کانال/گروه تنظیم‌شده "
                    f"(<code>{channel_id}</code>) ناموفق بود:\n"
                    f"<code>{esc(err)}</code>\n\n"
                    f"مطمئن شو ربات توی اون کانال/گروه عضو و ادمین است و آیدی "
                    f"عددی درست وارد شده (برای کانال/سوپرگروه باید با -100 شروع شود).")
            for admin_id in admin_ids:
                if admin_id not in admin_errors:
                    try:
                        await message.bot.send_message(admin_id, warn, parse_mode="HTML")
                    except Exception:
                        pass


# ─────────────────── تأیید / رد فیش توسط ادمین ───────────────────

@router.callback_query(F.data.startswith("rcpt_ok:"))
async def receipt_ok(call: CallbackQuery):
    if not repo.is_admin(call.from_user.id):
        await call.answer("⛔️", show_alert=True)
        return
    tx_id = int(call.data.split(":")[1])
    res = wallet.approve_transaction(tx_id)
    if not res:
        await call.answer("قبلاً پردازش شده", show_alert=True)
        return
    await call.answer("تایید شد ✅")
    try:
        await call.bot.send_message(
            res["tg_id"],
            f"✅ شارژ {format_toman(res['amount'])} تومانی شما تایید و به کیف پول اضافه شد.")
    except Exception:
        pass
    log_action(call.from_user.id, "receipt_approved", f"tx={tx_id}")


@router.callback_query(F.data.startswith("rcpt_no:"))
async def receipt_no(call: CallbackQuery):
    if not repo.is_admin(call.from_user.id):
        await call.answer("⛔️", show_alert=True)
        return
    tx_id = int(call.data.split(":")[1])
    res = wallet.reject_transaction(tx_id)
    if not res:
        await call.answer("قبلاً پردازش شده", show_alert=True)
        return
    await call.answer("رد شد ❌")
    try:
        await call.bot.send_message(res["tg_id"],
                                    "❌ فیش شارژ شما رد شد. در صورت اشتباه با پشتیبانی تماس بگیرید.")
    except Exception:
        pass
    log_action(call.from_user.id, "receipt_rejected", f"tx={tx_id}")


# ═══════════════════════════════════════════════════════════════
# ⭐  TELEGRAM STARS — تأیید خودکار (درون‌برنامه‌ای)
# ═══════════════════════════════════════════════════════════════

def _stars_payload(toman: int, stars: int) -> str:
    """ساخت payload با مبلغ تومانی و تعداد Stars مورد انتظار (برای anti-tampering)."""
    return f"topup:{toman}:{stars}"


def _parse_stars_payload(payload: str) -> tuple[int, int] | None:
    """parse payload. خروجی: (toman, expected_stars) یا None اگر فرمت اشتباه باشد."""
    parts = payload.split(":")
    # فرمت جدید: topup:TOMAN:STARS
    if len(parts) == 3 and parts[0] == "topup":
        try:
            return int(parts[1]), int(parts[2])
        except ValueError:
            return None
    # فرمت قدیمی (backward compat): topup:TOMAN
    if len(parts) == 2 and parts[0] == "topup":
        try:
            return int(parts[1]), 0
        except ValueError:
            return None
    return None


@router.callback_query(F.data == "pay:stars", ChargeStates.method)
async def pay_stars(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    data = await state.get_data()
    amount = data.get("amount", 0)
    if not amount:
        await call.answer("مبلغ نامعتبر", show_alert=True)
        await state.clear()
        return

    stars = pricing.toman_to_stars(amount)
    if stars < STARS_MIN:
        msg = (f"⚠️ مبلغ وارد‌شده معادل کمتر از {STARS_MIN} ستاره است.\n"
               f"لطفاً مبلغ بیشتری وارد کنید." if lang == "fa" else
               f"⚠️ Amount is less than {STARS_MIN} Star. Please enter a higher amount.")
        await call.answer(msg, show_alert=True)
        return

    await state.clear()

    title = "شارژ کیف پول" if lang == "fa" else "Wallet top-up"
    desc = (f"شارژ {format_toman(amount)} تومان — معادل {stars} ⭐️" if lang == "fa"
            else f"Top up {format_toman(amount)} Toman — {stars} ⭐️")

    payload = _stars_payload(amount, stars)
    try:
        await call.message.answer_invoice(
            title=title,
            description=desc,
            payload=payload,
            provider_token="",      # برای Stars همیشه خالی است
            currency="XTR",
            prices=[LabeledPrice(label=title, amount=stars)],
        )
        await call.answer()
        log_action(call.from_user.id, "stars_invoice_sent",
                   f"toman={amount} stars={stars}")
    except Exception as e:
        log_action(call.from_user.id, "stars_invoice_failed", str(e))
        await call.answer("خطا در ساخت فاکتور ⭐️", show_alert=True)
        if lang == "fa":
            await call.message.answer(t("stars_invoice_error", lang, err=esc(str(e))),
                                      parse_mode="HTML")
        else:
            await call.message.answer(t("stars_invoice_error", "en", err=esc(str(e))),
                                      parse_mode="HTML")


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery):
    """بررسی و تأیید/رد درخواست pre_checkout از Telegram.

    بررسی‌های انجام‌شده:
    1. فرمت payload معتبر است (topup:TOMAN یا topup:TOMAN:STARS)
    2. اگر expected_stars در payload وجود دارد، با actual stars تطابق ± STARS_TOLERANCE_PCT دارد
    3. مبلغ تومانی معقول است (> 0)
    """
    payload = query.invoice_payload or ""
    parsed = _parse_stars_payload(payload)

    if not parsed:
        await query.answer(ok=False,
                           error_message="فاکتور نامعتبر است. لطفاً دوباره از ابتدا شروع کنید.")
        return

    toman, expected_stars = parsed
    if toman <= 0:
        await query.answer(ok=False, error_message="مبلغ نامعتبر است.")
        return

    # بررسی anti-tampering: اگر expected_stars در payload بود، بررسی می‌شود
    if expected_stars > 0:
        actual_stars = query.total_amount  # تعداد Stars که کاربر قرار است بپردازد
        # محاسبه‌ی تلورانس: ± STARS_TOLERANCE_PCT درصد
        lower = math.floor(expected_stars * (1 - STARS_TOLERANCE_PCT / 100))
        upper = math.ceil(expected_stars * (1 + STARS_TOLERANCE_PCT / 100))
        if not (lower <= actual_stars <= upper):
            await query.answer(
                ok=False,
                error_message=(
                    f"تعداد Stars با فاکتور اصلی مطابقت ندارد "
                    f"(انتظار: {expected_stars} ± {STARS_TOLERANCE_PCT}%). "
                    "لطفاً فاکتور جدیدی بگیرید."
                )
            )
            log_action(query.from_user.id, "stars_tampering_detected",
                       f"expected={expected_stars} actual={actual_stars}")
            return

    # همه چک‌ها پاس شدند
    await query.answer(ok=True)


@router.message(F.successful_payment)
async def stars_paid(message: Message):
    """تأیید نهایی پرداخت Stars — اعتباردهی کیف پول و ثبت تراکنش.

    charge_id در فیلد pay_code ذخیره می‌شود تا در صورت نیاز refund شود.
    kind = "stars" (جدا از شارژ کارتی/TON برای گزارش‌گیری جداگانه).
    """
    lang = repo.get_lang(message.from_user.id)
    sp = message.successful_payment
    payload = sp.invoice_payload or ""
    charge_id = sp.telegram_payment_charge_id or ""

    # محاسبه‌ی مبلغ تومانی
    parsed = _parse_stars_payload(payload)
    if parsed:
        amount = parsed[0]
    else:
        # fallback: محاسبه از روی تعداد Stars
        amount = int(pricing.stars_to_toman(sp.total_amount))

    if amount <= 0:
        amount = int(pricing.stars_to_toman(sp.total_amount))

    tx_id = wallet.add_balance(
        message.from_user.id,
        amount,
        kind="stars",           # نه "wallet" — برای تفکیک در گزارش‌ها
        status="approved",
        description=f"شارژ با {sp.total_amount} ⭐️ Telegram Stars",
        pay_code=charge_id,     # ذخیره charge_id برای امکان refund
    )
    log_action(message.from_user.id, "stars_paid",
               f"stars={sp.total_amount} toman={amount} charge_id={charge_id} tx={tx_id}")

    if lang == "fa":
        await message.answer(
            t("stars_paid_ok", "fa", stars=sp.total_amount,
              toman=format_toman(amount), tx_id=tx_id),
            parse_mode="HTML",
        )
    else:
        await message.answer(
            t("stars_paid_ok", "en", stars=sp.total_amount,
              toman=format_toman(amount), tx_id=tx_id),
            parse_mode="HTML",
        )

    # اطلاع‌رسانی به ادمین‌ها (با دکمه‌ی refund)
    admin_msg = (
        f"⭐️ پرداخت Stars جدید\n"
        f"👤 {esc(message.from_user.full_name)} (ID: {message.from_user.id})\n"
        f"💰 {format_toman(amount)} تومان | {sp.total_amount} ⭐️\n"
        f"🆔 tx={tx_id} | charge_id={charge_id}"
    )
    for admin_id in settings.ADMIN_IDS:
        try:
            await message.bot.send_message(
                admin_id, admin_msg,
                reply_markup=_stars_refund_kb(tx_id)
            )
        except Exception:
            pass


# ─────────────────── بازگشت Stars توسط ادمین ───────────────────

@router.callback_query(F.data.startswith("stars_refund:"))
async def stars_refund(call: CallbackQuery):
    """Refund تراکنش Stars — فقط ادمین.

    ① از pay_code فیلد charge_id را می‌خوانیم
    ② bot.refund_star_payment() فراخوانی می‌شود (پول به کاربر در Telegram برمی‌گردد)
    ③ موجودی کیف پول کاربر کسر می‌شود (چون پول برگشت داده شد)
    ④ وضعیت تراکنش به "refunded" تبدیل می‌شود
    """
    if not repo.is_admin(call.from_user.id):
        await call.answer("⛔️", show_alert=True)
        return

    tx_id = int(call.data.split(":")[1])

    from app.database.db import get_session
    from app.database.models import Transaction, User

    with get_session() as s:
        tx = s.query(Transaction).filter_by(id=tx_id).first()
        if not tx:
            await call.answer("تراکنش یافت نشد", show_alert=True)
            return
        if tx.kind != "stars":
            await call.answer("این تراکنش از نوع Stars نیست", show_alert=True)
            return
        if tx.status == "refunded":
            await call.answer("قبلاً refund شده است", show_alert=True)
            return
        if not tx.pay_code:
            await call.answer("charge_id موجود نیست — refund ممکن نیست", show_alert=True)
            return

        user = s.query(User).filter_by(id=tx.user_id).first()
        if not user:
            await call.answer("کاربر یافت نشد", show_alert=True)
            return

        user_tg_id = user.tg_id
        charge_id = tx.pay_code
        amount = tx.amount

    # فراخوانی Bot API برای refund
    try:
        await call.bot.refund_star_payment(
            user_id=user_tg_id,
            telegram_payment_charge_id=charge_id,
        )
    except Exception as e:
        await call.answer(f"❌ خطا در refund: {e}", show_alert=True)
        log_action(call.from_user.id, "stars_refund_failed",
                   f"tx={tx_id} charge_id={charge_id} error={e}")
        return

    # کسر موجودی کیف پول (چون Stars برگردانده شد)
    with get_session() as s:
        tx = s.query(Transaction).filter_by(id=tx_id).first()
        if tx and tx.status != "refunded":
            tx.status = "refunded"
            user = s.query(User).filter_by(tg_id=user_tg_id).first()
            if user:
                user.balance = max(0, (user.balance or 0) - amount)
                s.add(Transaction(
                    user_id=user.id,
                    amount=-amount,
                    kind="stars_refund",
                    status="approved",
                    description=f"Stars refund برای تراکنش #{tx_id}",
                ))

    await call.answer("✅ Stars با موفقیت به کاربر بازگشت داده شد.", show_alert=True)
    log_action(call.from_user.id, "stars_refunded",
               f"tx={tx_id} user={user_tg_id} charge_id={charge_id} amount={amount}")

    # اطلاع‌رسانی به کاربر
    try:
        await call.bot.send_message(
            user_tg_id,
            f"↩️ مبلغ {format_toman(amount)} تومان (معادل پرداخت ⭐️ شما) "
            f"بازگشت داده شد. Stars شما در Telegram قابل استفاده هستند."
        )
    except Exception:
        pass

    # به‌روزرسانی پیام ادمین
    try:
        await call.message.edit_reply_markup(reply_markup=None)
        await call.message.answer(f"✅ Stars refund انجام شد — tx={tx_id} user={user_tg_id}")
    except Exception:
        pass
