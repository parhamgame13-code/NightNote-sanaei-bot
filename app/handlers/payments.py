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
  ③ Telegram pre_checkout_query → ربات payload/مبلغ/ارز/تازگی invoice را تأیید می‌کند
  ④ کاربر پرداخت می‌کند → successful_payment → موجودی کیف پول اعتباردهی می‌شود

امنیت Stars:
  • payload = "topup:<toman>:<stars>:<issued_at>" — فرمت قدیمی بدون زمان
    صدور دیگر قبول نمی‌شود (invoiceهای قدیمی منقضی‌اند، فاکتور جدید بگیرید).
  • invoice بعد از STARS_INVOICE_TTL_SEC منقضی می‌شود (در pre_checkout رد).
  • مبلغ و ارز باید دقیقاً با invoice یکی باشد (XTR و همان تعداد ستاره).
  • idempotency: telegram_payment_charge_id در external_ref با ایندکس یکتا
    ثبت می‌شود؛ یک پرداخت هرگز دوبار اعتبار نمی‌دهد.
  • refund فقط مدیر (owner/full)، با تأیید دومرحله‌ای، و فقط وقتی موجودی
    کاربر برای کسر کافی باشد — پول خرج‌شده با کفِ صفر بخشیده نمی‌شود.

امنیت فیش کارت:
  • فقط عکس یا سند قبول است (متن تنها رد می‌شود).
  • file_unique_id فیش هش و یکتا ثبت می‌شود؛ همان فیش دوباره قابل ارسال نیست.
  • تأیید/رد فقط مدیر (owner/full) و فقط برای تراکنش فیشیِ در انتظار.
"""
from __future__ import annotations

import hashlib
import math
import time

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.database.db import get_session
from app.database.models import Transaction, User
from app.handlers.states import ChargeStates
from app.keyboards.menus import back_to_menu_kb, cancel_home_kb
from app.keyboards.styled import DANGER, PRIMARY, SUCCESS, ikb
from app.services import pricing, repo, ton, wallet
from app.services.settings_store import get_biz
from app.utils.helpers import code_html, esc, format_toman, log_action
from app.utils.i18n import t

router = Router()

# حداقل stars برای ارسال invoice (محدودیت Telegram)
STARS_MIN = 1
# عمر invoice استارز؛ بعد از آن در pre_checkout رد می‌شود تا با نرخ قدیمی
# پرداخت انجام نشود. کاربر فاکتور تازه می‌گیرد.
STARS_INVOICE_TTL_SEC = 2 * 3600
# سقف مبلغ شارژ در هر سفارش (تومان) — جلوی عددهای اشتباه/غیرعادی را می‌گیرد.
MAX_TOPUP_TOMAN = 100_000_000
# نوع تراکنش‌هایی که فیش دستی‌اند و مدیر می‌تواند تأیید/ردشان کند.
RECEIPT_KINDS = ("card", "crypto")


def _valid_topup_amount(amount) -> bool:
    return (isinstance(amount, (int, float))
            and not isinstance(amount, bool)
            and math.isfinite(float(amount))
            and 0 < float(amount) <= MAX_TOPUP_TOMAN)


def _admin_receipt_kb(tx_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        ikb("✅ تایید", style=SUCCESS, callback_data=f"rcpt_ok:{tx_id}"),
        ikb("❌ رد", style=DANGER, callback_data=f"rcpt_no:{tx_id}"),
    ]])


def _stars_refund_kb(tx_id: int) -> InlineKeyboardMarkup:
    """کیبورد ادمین برای refund تراکنش Stars (مرحله‌ی اول: درخواست تأیید)."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        ikb("↩️ بازگشت Stars به کاربر", style=DANGER, callback_data=f"stars_refund:{tx_id}"),
    ]])


# ─────────────────── کارت‌به‌کارت (تأیید دستی) ───────────────────

@router.callback_query(F.data == "pay:card", ChargeStates.method)
async def pay_card(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    data = await state.get_data()
    amount = data.get("amount", 0)
    if not _valid_topup_amount(amount):
        await call.answer("مبلغ نامعتبر است. دوباره شروع کنید.", show_alert=True)
        await state.clear()
        return
    await state.update_data(method="card")
    await state.set_state(ChargeStates.receipt)
    await call.message.edit_text(
        t("card_info", lang, amount=format_toman(amount),
          card=get_biz("card_number") or "—", holder=get_biz("card_holder") or "—"),
        parse_mode="HTML", reply_markup=cancel_home_kb(lang),
    )


# ─────────────────── TON (تأیید خودکار روی بلاکچین) ───────────────────

@router.callback_query(F.data == "pay:ton", ChargeStates.method)
async def pay_ton(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    data = await state.get_data()
    amount = data.get("amount", 0)
    if not _valid_topup_amount(amount):
        await call.answer("مبلغ نامعتبر است. دوباره شروع کنید.", show_alert=True)
        await state.clear()
        return
    wallet_addr = get_biz("ton_wallet")
    if not wallet_addr:
        await call.answer("آدرس Gram تنظیم نشده است. با پشتیبانی تماس بگیرید.", show_alert=True)
        return

    ton_amount = await pricing.toman_to_ton(amount)
    if not ton_amount or not math.isfinite(float(ton_amount)) or ton_amount <= 0:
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

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("🔄 پرداخت کردم / بررسی", style=PRIMARY, callback_data=f"tonchk:{tx_id}")],
        [ikb("🏠 منوی اصلی" if lang == "fa" else "🏠 Main Menu",
             style=PRIMARY, callback_data="menu:home")],
    ])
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
    try:
        tx_id = int(call.data.split(":")[1])
    except (IndexError, ValueError):
        await call.answer("نامعتبر", show_alert=True)
        return
    # فقط صاحب سفارش می‌تواند بررسی‌اش کند.
    with get_session() as s:
        tx = s.query(Transaction).filter_by(id=tx_id).first()
        owner_tg = None
        if tx:
            u = s.query(User).filter_by(id=tx.user_id).first()
            owner_tg = u.tg_id if u else None
    if owner_tg != call.from_user.id and not repo.can_manage(call.from_user.id):
        await call.answer("⛔️ این سفارش متعلق به شما نیست.", show_alert=True)
        return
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
            "مطمئن شوید کد کامنت را دقیق وارد کرده‌اید و مبلغ را کامل فرستاده‌اید.")


# ─────────────────── دریافت فیش (کارت / TON دستی) ───────────────────

def receipt_external_ref(file_unique_id: str) -> str:
    """شناسه‌ی یکتای فیش از file_unique_id تلگرام (هش‌شده؛ خود شناسه ذخیره نمی‌شود)."""
    digest = hashlib.sha256((file_unique_id or "").encode()).hexdigest()
    return f"rcpt:{digest}"


@router.message(ChargeStates.receipt)
async def receive_receipt(message: Message, state: FSMContext):
    lang = repo.get_lang(message.from_user.id)
    data = await state.get_data()
    amount = data.get("amount", 0)
    method = data.get("method", "card")
    if method not in RECEIPT_KINDS:
        method = "card"
    if not _valid_topup_amount(amount):
        await state.clear()
        await message.answer("مبلغ شارژ نامعتبر/منقضی شده است. لطفاً دوباره شروع کنید."
                             if lang == "fa" else
                             "Top-up amount is invalid/expired. Please start again.")
        return

    # فقط عکس یا سند؛ متن تنها فیش نیست و state هم پاک نمی‌شود تا کاربر
    # همان‌جا فیش واقعی را بفرستد.
    file_id = ""
    file_unique_id = ""
    if message.photo:
        file_id = message.photo[-1].file_id
        file_unique_id = message.photo[-1].file_unique_id
    elif message.document:
        file_id = message.document.file_id
        file_unique_id = message.document.file_unique_id
    if not file_id or not file_unique_id:
        await message.answer(
            "⚠️ لطفاً فیش پرداخت را به‌صورت عکس یا فایل ارسال کنید (متن تنها قبول نیست)."
            if lang == "fa" else
            "⚠️ Please send the payment receipt as a photo or file (text alone is not accepted).")
        return

    # ضد تکراری: همین فیش (file_unique_id) قبلاً برای هر سفارشی ثبت شده باشد،
    # دوباره قبول نمی‌شود — ایندکس یکتای DB هم پشتوانه‌ی همین چک است.
    ref = receipt_external_ref(file_unique_id)
    with get_session() as s:
        duplicate = (s.query(Transaction)
                     .filter(Transaction.external_ref == ref).first())
        if duplicate:
            await state.clear()
            await message.answer(
                "⚠️ این فیش قبلاً ارسال شده است و دوباره قابل ثبت نیست. "
                "اگر پرداخت جدیدی انجام داده‌اید، فیش همان پرداخت را بفرستید."
                if lang == "fa" else
                "⚠️ This receipt was already submitted and cannot be reused.")
            log_action(message.from_user.id, "receipt_duplicate",
                       f"dup_of_tx={duplicate.id}")
            return
        u = s.query(User).filter_by(tg_id=message.from_user.id).first()
        if not u:
            await state.clear()
            await message.answer("کاربر یافت نشد. /start را بزنید و دوباره تلاش کنید.")
            return
        tx = Transaction(
            user_id=u.id, amount=amount, kind=method, status="pending",
            description=f"شارژ {method} - در انتظار تایید",
            receipt_file_id=file_id, external_ref=ref,
        )
        s.add(tx)
        try:
            s.flush()
        except IntegrityError:
            s.rollback()
            await state.clear()
            await message.answer(
                "⚠️ این فیش قبلاً ارسال شده است و دوباره قابل ثبت نیست."
                if lang == "fa" else
                "⚠️ This receipt was already submitted.")
            return
        tx_id = tx.id
    await state.clear()
    await message.answer(t("receipt_received", lang),
                         reply_markup=back_to_menu_kb(lang))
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

    async def _deliver(chat_id: int) -> str | None:
        """یک نسخه از اعلان فیش را به chat_id می‌فرستد. در صورت خطا، متن خطا را
        برمی‌گرداند (وگرنه None)."""
        try:
            if message.photo:
                await message.bot.send_photo(chat_id, file_id, caption=caption,
                                             reply_markup=_admin_receipt_kb(tx_id))
            else:
                await message.bot.send_document(chat_id, file_id, caption=caption,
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


# ─────────────────── تأیید / رد فیش توسط مدیر ───────────────────

def _receipt_decision(tx_id: int, approve: bool) -> tuple[dict | None, str]:
    """تصمیم روی فیش: فقط تراکنش فیشیِ (card/crypto) در انتظار و دارای فیش.
    خروجی: (نتیجه‌ی wallet یا None، دلیل رد). ضد دوباره‌شارژ داخل
    wallet.approve_transaction با UPDATE شرطی اتمیک حفظ شده است."""
    with get_session() as s:
        tx = s.query(Transaction).filter_by(id=tx_id).first()
        if not tx:
            return None, "تراکنش یافت نشد"
        if tx.kind not in RECEIPT_KINDS:
            return None, "این تراکنش فیش دستی نیست و از اینجا تأیید نمی‌شود"
        if tx.status != "pending":
            return None, "قبلاً پردازش شده"
        if approve and not (tx.receipt_file_id or "").strip():
            return None, "این سفارش فیش پیوست ندارد و قابل تأیید نیست"
    res = (wallet.approve_transaction(tx_id) if approve
           else wallet.reject_transaction(tx_id))
    if not res:
        return None, "قبلاً پردازش شده"
    return res, ""


@router.callback_query(F.data.startswith("rcpt_ok:"))
async def receipt_ok(call: CallbackQuery):
    # پشتیبانی (support) حق تأیید فیش ندارد؛ فقط owner/full.
    if not repo.can_manage(call.from_user.id):
        await call.answer("⛔️ فقط مدیر می‌تواند فیش را تأیید کند.", show_alert=True)
        return
    try:
        tx_id = int(call.data.split(":")[1])
    except (IndexError, ValueError):
        await call.answer("نامعتبر", show_alert=True)
        return
    res, reason = _receipt_decision(tx_id, approve=True)
    if not res:
        await call.answer(reason, show_alert=True)
        return
    await call.answer("تایید شد ✅")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    try:
        await call.bot.send_message(
            res["tg_id"],
            f"✅ شارژ {format_toman(res['amount'])} تومانی شما تایید و به کیف پول اضافه شد.")
    except Exception:
        pass
    log_action(call.from_user.id, "receipt_approved", f"tx={tx_id}")


@router.callback_query(F.data.startswith("rcpt_no:"))
async def receipt_no(call: CallbackQuery):
    if not repo.can_manage(call.from_user.id):
        await call.answer("⛔️ فقط مدیر می‌تواند فیش را رد کند.", show_alert=True)
        return
    try:
        tx_id = int(call.data.split(":")[1])
    except (IndexError, ValueError):
        await call.answer("نامعتبر", show_alert=True)
        return
    res, reason = _receipt_decision(tx_id, approve=False)
    if not res:
        await call.answer(reason, show_alert=True)
        return
    await call.answer("رد شد ❌")
    try:
        await call.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    try:
        await call.bot.send_message(res["tg_id"],
                                    "❌ فیش شارژ شما رد شد. در صورت اشتباه با پشتیبانی تماس بگیرید.")
    except Exception:
        pass
    log_action(call.from_user.id, "receipt_rejected", f"tx={tx_id}")


# ═══════════════════════════════════════════════════════════════
# ⭐  TELEGRAM STARS — تأیید خودکار (درون‌برنامه‌ای)
# ═══════════════════════════════════════════════════════════════

def _stars_payload(toman: int, stars: int, issued_at: int | None = None) -> str:
    """payload invoice: مبلغ تومانی + تعداد Stars + زمان صدور (برای انقضا)."""
    ts = int(time.time()) if issued_at is None else int(issued_at)
    return f"topup:{int(toman)}:{int(stars)}:{ts}"


def _parse_stars_payload(payload: str) -> dict | None:
    """parse سخت‌گیرانه‌ی payload. فقط فرمت فعلی topup:TOMAN:STARS:TS قبول
    است؛ فرمت قدیمی بدون زمان صدور (topup:TOMAN[:STARS]) عمداً رد می‌شود."""
    parts = (payload or "").split(":")
    if len(parts) != 4 or parts[0] != "topup":
        return None
    try:
        toman, stars, issued_at = int(parts[1]), int(parts[2]), int(parts[3])
    except ValueError:
        return None
    if toman <= 0 or stars <= 0 or issued_at <= 0:
        return None
    if toman > MAX_TOPUP_TOMAN:
        return None
    return {"toman": toman, "stars": stars, "issued_at": issued_at}


def validate_stars_invoice(payload: str, currency: str, total_amount: int,
                           now: int | None = None,
                           enforce_expiry: bool = True) -> tuple[bool, str, dict | None]:
    """اعتبارسنجی invoice استارز: فرمت payload، ارز XTR، برابری دقیق مبلغ
    با تعداد ستاره‌ی داخل payload و (در pre_checkout) منقضی نبودن.
    خروجی: (معتبر؟، دلیل رد، payload parse‌شده)."""
    parsed = _parse_stars_payload(payload)
    if not parsed:
        return False, "invalid_payload", None
    if currency != "XTR":
        return False, "invalid_currency", parsed
    if int(total_amount or 0) != parsed["stars"]:
        return False, "amount_mismatch", parsed
    if enforce_expiry:
        now_ts = int(time.time()) if now is None else int(now)
        age = now_ts - parsed["issued_at"]
        if age > STARS_INVOICE_TTL_SEC or age < -300:
            return False, "invoice_expired", parsed
    return True, "", parsed


@router.callback_query(F.data == "pay:stars", ChargeStates.method)
async def pay_stars(call: CallbackQuery, state: FSMContext):
    lang = repo.get_lang(call.from_user.id)
    data = await state.get_data()
    amount = data.get("amount", 0)
    if not _valid_topup_amount(amount):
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

    payload = _stars_payload(int(amount), int(stars))
    try:
        await call.message.answer_invoice(
            title=title,
            description=desc,
            payload=payload,
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label=title, amount=stars)],
        )
        await call.answer()
        log_action(call.from_user.id, "stars_invoice_sent",
                   f"toman={amount} stars={stars}")
    except Exception as e:
        log_action(call.from_user.id, "stars_invoice_failed", str(e))
        await call.answer("خطا در ساخت فاکتور ⭐️", show_alert=True)
        await call.message.answer(t("stars_invoice_error", lang, err=esc(str(e))),
                                  parse_mode="HTML")


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery):
    """تأیید/رد pre_checkout: payload معتبر و تازه، ارز XTR و مبلغ دقیق.
    رد شدن در این مرحله یعنی پولی از کاربر کم نمی‌شود."""
    ok, reason, parsed = validate_stars_invoice(
        query.invoice_payload or "", query.currency or "",
        query.total_amount or 0)
    if not ok:
        messages = {
            "invoice_expired": "این فاکتور منقضی شده است. لطفاً فاکتور جدیدی بگیرید.",
            "amount_mismatch": "مبلغ فاکتور با پرداخت مطابقت ندارد. لطفاً فاکتور جدیدی بگیرید.",
            "invalid_currency": "ارز پرداخت نامعتبر است.",
        }
        await query.answer(
            ok=False,
            error_message=messages.get(
                reason, "فاکتور نامعتبر است. لطفاً دوباره از ابتدا شروع کنید."))
        log_action(query.from_user.id, "stars_pre_checkout_rejected",
                   f"reason={reason}")
        return
    await query.answer(ok=True)


def _credit_stars_once(tg_id: int, amount: float, charge_id: str,
                       stars: int) -> int | None:
    """اعتباردهی استارز دقیقاً یک بار به‌ازای هر charge_id.

    ایندکس یکتای (kind, external_ref) پشتوانه است: اگر همین charge_id قبلاً
    ثبت شده باشد (تکراری/race) None برمی‌گردد و موجودی دست نمی‌خورد.
    """
    ref = f"stars:{charge_id}"[:191]
    try:
        with get_session() as s:
            u = s.query(User).filter_by(tg_id=tg_id).first()
            if not u:
                return None
            tx = Transaction(
                user_id=u.id, amount=amount, kind="stars", status="approved",
                description=f"شارژ با {stars} ⭐️ Telegram Stars",
                pay_code=charge_id, external_ref=ref,
            )
            s.add(tx)
            s.flush()  # برخورد ایندکس یکتا همین‌جا معلوم می‌شود
            bal = func.coalesce(User.balance, 0)
            s.execute(update(User).where(User.id == u.id)
                      .values(balance=bal + amount))
            return tx.id
    except IntegrityError:
        return None


@router.message(F.successful_payment)
async def stars_paid(message: Message):
    """تأیید نهایی پرداخت Stars — اعتباردهی یک‌باره‌ی کیف پول.

    مبلغ تومانی از payload معتبر خوانده می‌شود؛ اگر payload قدیمی/نامعتبر
    بود ولی پرداخت واقعی XTR انجام شده (پول از کاربر کم شده)، معادل تومانی
    همان تعداد ستاره‌ی پرداختی اعتبار داده و به مدیر اطلاع داده می‌شود —
    پول کاربر گم نمی‌شود و بیش از پرداختی‌اش هم اعتبار نمی‌گیرد.
    """
    lang = repo.get_lang(message.from_user.id)
    sp = message.successful_payment
    payload = sp.invoice_payload or ""
    charge_id = (sp.telegram_payment_charge_id or "").strip()

    if not charge_id or sp.currency != "XTR" or (sp.total_amount or 0) <= 0:
        log_action(message.from_user.id, "stars_paid_invalid",
                   f"currency={sp.currency} total={sp.total_amount}")
        await message.answer(
            "⚠️ پرداخت شما ثبت شد اما تأیید خودکار ممکن نشد؛ "
            "با پشتیبانی تماس بگیرید تا دستی بررسی شود."
            if lang == "fa" else
            "⚠️ Your payment was received but could not be auto-confirmed; "
            "please contact support.")
        for admin_id in settings.ADMIN_IDS:
            try:
                await message.bot.send_message(
                    admin_id,
                    f"⚠️ پرداخت Stars نامعتبر/بدون charge_id از "
                    f"{message.from_user.id}: currency={sp.currency} "
                    f"total={sp.total_amount} payload={payload}")
            except Exception:
                pass
        return

    ok, reason, parsed = validate_stars_invoice(
        payload, sp.currency, sp.total_amount, enforce_expiry=False)
    if ok and parsed:
        amount = float(parsed["toman"])
    else:
        amount = float(int(pricing.stars_to_toman(sp.total_amount)))
        log_action(message.from_user.id, "stars_paid_legacy_payload",
                   f"reason={reason} stars={sp.total_amount} toman={amount}")
    if amount <= 0:
        amount = float(int(pricing.stars_to_toman(sp.total_amount)))

    tx_id = _credit_stars_once(message.from_user.id, amount, charge_id,
                               sp.total_amount)
    if tx_id is None:
        # یا تکراری است (قبلاً اعتبار داده شده) یا کاربر در DB نیست.
        log_action(message.from_user.id, "stars_paid_duplicate",
                   f"charge_id={charge_id}")
        await message.answer(
            "✅ پرداخت Stars شما قبلاً ثبت و به کیف پول اضافه شده است."
            if lang == "fa" else
            "✅ Your Stars payment was already credited to your wallet.")
        return

    log_action(message.from_user.id, "stars_paid",
               f"stars={sp.total_amount} toman={amount} charge_id={charge_id} tx={tx_id}")
    await message.answer(
        t("stars_paid_ok", lang, stars=sp.total_amount,
          toman=format_toman(amount), tx_id=tx_id),
        parse_mode="HTML", reply_markup=back_to_menu_kb(lang),
    )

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


# ─────────────────── بازگشت Stars توسط مدیر ───────────────────

def stars_refund_decision(kind: str, status: str, balance: float,
                          amount: float) -> tuple[bool, str]:
    """تصمیم refund استارز: فقط تراکنش stars تأییدشده و فقط وقتی موجودی
    فعلی کاربر برای کسر کامل کافی باشد. اگر پول خرج شده باشد refund
    مسدود می‌شود (کاربر هم سرویس را نگه نمی‌دارد هم پول را پس نمی‌گیرد)."""
    if kind != "stars":
        return False, "این تراکنش از نوع Stars نیست"
    if status == "refunded":
        return False, "قبلاً refund شده است"
    if status != "approved":
        return False, "این تراکنش در وضعیت قابل refund نیست"
    if not math.isfinite(float(amount)) or float(amount) <= 0:
        return False, "مبلغ تراکنش نامعتبر است"
    if float(balance or 0) < float(amount):
        return False, (
            "موجودی کیف پول کاربر برای کسر مبلغ کافی نیست "
            f"(موجودی: {format_toman(balance)} تومان، مبلغ refund: "
            f"{format_toman(amount)} تومان) — پول احتمالاً خرج شده است. "
            "refund انجام نشد؛ اول با کاربر هماهنگ کنید یا موجودی را "
            "دستی تنظیم کنید.")
    return True, ""


def _load_stars_tx(tx_id: int) -> dict | None:
    with get_session() as s:
        tx = s.query(Transaction).filter_by(id=tx_id).first()
        if not tx:
            return None
        u = s.query(User).filter_by(id=tx.user_id).first()
        return {
            "kind": tx.kind, "status": tx.status, "amount": tx.amount,
            "charge_id": tx.pay_code or "",
            "user_tg_id": u.tg_id if u else None,
            "balance": (u.balance or 0) if u else 0,
        }


@router.callback_query(F.data.startswith("stars_refund:"))
async def stars_refund_ask(call: CallbackQuery):
    """مرحله‌ی اول refund: نمایش خلاصه و گرفتن تأیید صریح مدیر."""
    if not repo.can_manage(call.from_user.id):
        await call.answer("⛔️ فقط مدیر می‌تواند Stars را refund کند.",
                          show_alert=True)
        return
    try:
        tx_id = int(call.data.split(":")[1])
    except (IndexError, ValueError):
        await call.answer("نامعتبر", show_alert=True)
        return
    info = _load_stars_tx(tx_id)
    if not info or not info["user_tg_id"]:
        await call.answer("تراکنش/کاربر یافت نشد", show_alert=True)
        return
    ok, reason = stars_refund_decision(info["kind"], info["status"],
                                       info["balance"], info["amount"])
    if not ok:
        await call.answer(reason, show_alert=True)
        return
    if not info["charge_id"]:
        await call.answer("charge_id موجود نیست — refund ممکن نیست",
                          show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        ikb("✅ بله، refund کن", style=DANGER,
            callback_data=f"stars_refund_yes:{tx_id}"),
        ikb("❌ انصراف", style=PRIMARY,
            callback_data=f"stars_refund_no:{tx_id}"),
    ]])
    await call.message.answer(
        f"↩️ تأیید refund تراکنش #{tx_id}\n"
        f"👤 کاربر: {info['user_tg_id']}\n"
        f"💰 مبلغ کسر از کیف پول: {format_toman(info['amount'])} تومان\n"
        f"👛 موجودی فعلی کاربر: {format_toman(info['balance'])} تومان\n\n"
        f"Stars به کاربر در تلگرام برمی‌گردد و همین مبلغ از کیف پولش کم می‌شود. ادامه می‌دهید؟",
        reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("stars_refund_no:"))
async def stars_refund_cancel(call: CallbackQuery):
    if not repo.can_manage(call.from_user.id):
        await call.answer("⛔️", show_alert=True)
        return
    try:
        await call.message.edit_text("refund لغو شد.")
    except Exception:
        pass
    await call.answer()


@router.callback_query(F.data.startswith("stars_refund_yes:"))
async def stars_refund_do(call: CallbackQuery):
    """مرحله‌ی دوم refund — اتمیک و ضد دابل‌کلیک:

    ① تراکنش approved→refund_pending قفل می‌شود (فقط یک اجرا برنده است).
    ② مبلغ با UPDATE شرطی از موجودی رزرو/کسر می‌شود؛ موجودی ناکافی = توقف.
    ③ refund در Bot API؛ خطا = برگشت موجودی و وضعیت.
    ④ موفقیت = وضعیت refunded + ثبت تراکنش stars_refund.
    """
    if not repo.can_manage(call.from_user.id):
        await call.answer("⛔️ فقط مدیر می‌تواند Stars را refund کند.",
                          show_alert=True)
        return
    try:
        tx_id = int(call.data.split(":")[1])
    except (IndexError, ValueError):
        await call.answer("نامعتبر", show_alert=True)
        return
    info = _load_stars_tx(tx_id)
    if not info or not info["user_tg_id"] or not info["charge_id"]:
        await call.answer("تراکنش/کاربر/charge_id یافت نشد", show_alert=True)
        return
    ok, reason = stars_refund_decision(info["kind"], info["status"],
                                       info["balance"], info["amount"])
    if not ok:
        await call.answer(reason, show_alert=True)
        return
    user_tg_id, charge_id, amount = (info["user_tg_id"], info["charge_id"],
                                     float(info["amount"]))

    # ① قفل اتمیک تراکنش
    with get_session() as s:
        claimed = s.execute(
            update(Transaction)
            .where(Transaction.id == tx_id,
                   Transaction.status == "approved")
            .values(status="refund_pending"))
        if (claimed.rowcount or 0) == 0:
            await call.answer("قبلاً پردازش شده/در حال پردازش است",
                              show_alert=True)
            return

    def _rollback_refund() -> None:
        with get_session() as s:
            s.execute(update(Transaction)
                      .where(Transaction.id == tx_id,
                             Transaction.status == "refund_pending")
                      .values(status="approved"))

    # ② رزرو مبلغ از موجودی (شرطی؛ کف صفر و بخشش پول خرج‌شده نداریم)
    with get_session() as s:
        bal = func.coalesce(User.balance, 0)
        deducted = s.execute(
            update(User)
            .where(User.tg_id == user_tg_id, bal >= amount)
            .values(balance=bal - amount))
        reserved = (deducted.rowcount or 0) > 0
    if not reserved:
        _rollback_refund()
        await call.answer(
            "موجودی کاربر کافی نیست؛ refund انجام نشد.", show_alert=True)
        return

    # ③ refund واقعی در تلگرام
    try:
        await call.bot.refund_star_payment(
            user_id=user_tg_id,
            telegram_payment_charge_id=charge_id,
        )
    except Exception as e:
        # برگشت رزرو و وضعیت تا مدیر بتواند دوباره تلاش کند.
        with get_session() as s:
            bal = func.coalesce(User.balance, 0)
            s.execute(update(User).where(User.tg_id == user_tg_id)
                      .values(balance=bal + amount))
        _rollback_refund()
        await call.answer(f"❌ خطا در refund: {e}", show_alert=True)
        log_action(call.from_user.id, "stars_refund_failed",
                   f"tx={tx_id} charge_id={charge_id} error={e}")
        return

    # ④ ثبت نهایی
    with get_session() as s:
        tx = s.query(Transaction).filter_by(id=tx_id).first()
        u = s.query(User).filter_by(tg_id=user_tg_id).first()
        if tx:
            tx.status = "refunded"
        if u:
            s.add(Transaction(
                user_id=u.id, amount=-amount, kind="stars_refund",
                status="approved",
                description=f"Stars refund برای تراکنش #{tx_id}",
                external_ref=f"stars-refund:{charge_id}"[:191],
            ))

    await call.answer("✅ Stars با موفقیت به کاربر بازگشت داده شد.",
                      show_alert=True)
    log_action(call.from_user.id, "stars_refunded",
               f"tx={tx_id} user={user_tg_id} charge_id={charge_id} amount={amount}")
    try:
        await call.bot.send_message(
            user_tg_id,
            f"↩️ مبلغ {format_toman(amount)} تومان (معادل پرداخت ⭐️ شما) "
            f"بازگشت داده شد. Stars شما در Telegram قابل استفاده هستند.")
    except Exception:
        pass
    try:
        await call.message.edit_text(
            f"✅ Stars refund انجام شد — tx={tx_id} user={user_tg_id}")
    except Exception:
        pass
