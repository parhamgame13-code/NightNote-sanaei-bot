# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""پشتیبانی (تیکت) و آموزش"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from app.config import settings
from app.database.db import get_session
from app.database.models import Plan, Ticket, TicketMessage, User
from app.handlers.states import SupportStates
from app.keyboards.menus import back_to_menu_kb
from app.keyboards.styled import DANGER, PRIMARY, SUCCESS, ikb
from app.services import repo
from app.services.settings_store import get_biz
from app.utils.helpers import esc
from app.utils.i18n import t

router = Router()


WHY_TEXT = {
    "fa": ("🌙 <b>چرا NightNote؟</b>\n\n"
           "⚡️ <b>دو مسیر اتصال:</b> ریالیتی پرسرعت + CDN برای وقتی شبکه شلوغه؛ "
           "هر دو توی یک لینک اشتراک\n"
           "🚀 <b>تحویل آنی:</b> بلافاصله بعد از پرداخت، بدون انتظار\n"
           "📊 <b>شفاف:</b> حجم و روزهای باقی‌مانده همیشه جلوی چشمته\n"
           "🎁 <b>تست رایگان و هدیه دعوت:</b> اول تست کن، بعد بخر؛ دوستت رو بیار، گیگ هدیه بگیر\n"
           "💬 <b>پشتیبانی پاسخ‌گو</b> همین‌جا توی ربات"),
    "en": ("🌙 <b>Why NightNote?</b>\n\n"
           "⚡️ <b>Two routes:</b> fast Reality + CDN for busy networks, in one subscription link\n"
           "🚀 <b>Instant delivery</b> right after payment\n"
           "📊 <b>Transparent:</b> remaining data and days always visible\n"
           "🎁 <b>Free trial & invite gifts</b>\n"
           "💬 <b>Responsive support</b> inside the bot"),
}


@router.callback_query(F.data == "menu:why")
async def why_nightnote(call: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = repo.get_lang(call.from_user.id)
    fa = lang == "fa"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("🛒 خرید اشتراک" if fa else "🛒 Buy Subscription",
             style=SUCCESS, callback_data="menu:buy")],
        [ikb("🎁 تست رایگان" if fa else "🎁 Free Trial",
             style=PRIMARY, callback_data="menu:trial"),
         ikb("🏠 منوی اصلی" if fa else "🏠 Main Menu",
             style=PRIMARY, callback_data="menu:home")],
    ])
    try:
        await call.message.edit_text(WHY_TEXT.get(lang, WHY_TEXT["fa"]),
                                     parse_mode="HTML", reply_markup=kb)
    except Exception:
        await call.message.answer(WHY_TEXT.get(lang, WHY_TEXT["fa"]),
                                  parse_mode="HTML", reply_markup=kb)
    await call.answer()



def tariffs_text(lang: str = "fa") -> str:
    """متن تعرفه‌ها از پلن‌های فعال دیتابیس — قیمت همیشه با خرید یکی است."""
    fa = lang == "fa"
    with get_session() as s:
        plans = (s.query(Plan).filter_by(is_active=True)
                 .order_by(Plan.price).all())
        rows = [(pl.title, pl.gb, pl.days, pl.price) for pl in plans]
    # فقط ایموجی‌هایی که نگاشت پریمیوم دارند تا همه‌اش پریمیوم رندر شود
    lines = ["🌙✨ <b>تعرفه‌های NightNote VPN</b> ✨🌙" if fa
             else "🌙✨ <b>NightNote VPN Pricing</b> ✨🌙", ""]
    if fa:
        lines += ["⚡️ اینترنت پرسرعت و پایدار، بدون قطعی 🔥",
                  "💎 تحویل آنی بعد از پرداخت",
                  "⭐️ قابل استفاده روی ۲ دستگاه همزمان", ""]
    else:
        lines += ["⚡️ Fast, stable connection 🔥",
                  "💎 Instant delivery after payment",
                  "⭐️ Use on 2 devices at the same time", ""]
    medals = ["🥉", "🥈", "👑", "💎"]
    for i, (title, gb, days, price) in enumerate(rows):
        icon = medals[i] if i < len(medals) else "💎"
        vol = ("نامحدود ♾️" if fa else "Unlimited ♾️") if not gb else \
            (f"{gb} گیگابایت" if fa else f"{gb} GB")
        per = "روزه" if fa else "days"
        lines.append(f"{icon} <b>{esc(title)}</b> | {vol} | {days} {per}")
        lines.append(f"💰 {int(price):,} تومان" if fa
                     else f"💰 {int(price):,} Toman")
        lines.append("")
    lines.append("🆓 تست رایگان هم داریم، اول تست کن بعد بخر! 🎉" if fa
                 else "🆓 Free trial available — try before you buy! 🎉")
    return "\n".join(lines).strip()


@router.callback_query(F.data == "menu:tariffs")
async def tariffs(call: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = repo.get_lang(call.from_user.id)
    fa = lang == "fa"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [ikb("🛒 خرید اشتراک" if fa else "🛒 Buy Subscription",
             style=SUCCESS, callback_data="menu:buy")],
        [ikb("🎁 تست رایگان" if fa else "🎁 Free Trial",
             style=PRIMARY, callback_data="menu:trial"),
         ikb("🏠 منوی اصلی" if fa else "🏠 Main Menu",
             style=PRIMARY, callback_data="menu:home")],
    ])
    text = tariffs_text(lang)
    try:
        await call.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    except Exception:
        await call.message.answer(text, parse_mode="HTML", reply_markup=kb)
    await call.answer()

@router.callback_query(F.data == "menu:tutorial")
async def tutorial(update, state: FSMContext):
    await state.clear()  # پیمایش به آموزش، عملیات نیمه‌کاره را لغو می‌کند
    lang = repo.get_lang(update.from_user.id)
    kb = back_to_menu_kb(lang)
    if isinstance(update, CallbackQuery):
        try:
            await update.message.edit_text(t("tutorial", lang),
                                           parse_mode="HTML", reply_markup=kb)
        except Exception:
            await update.message.answer(t("tutorial", lang),
                                        parse_mode="HTML", reply_markup=kb)
        await update.answer()
    else:
        await update.answer(t("tutorial", lang), parse_mode="HTML", reply_markup=kb)


def _support_cancel_kb(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        ikb("❌ انصراف" if lang == "fa" else "❌ Cancel",
            style=DANGER, callback_data="menu:home"),
    ]])


@router.callback_query(F.data == "menu:support")
async def support_start(update, state: FSMContext):
    lang = repo.get_lang(update.from_user.id)
    await state.set_state(SupportStates.message)
    support = get_biz("support_username")
    extra = f"\n@{support}" if support else ""
    text = t("support_prompt", lang) + extra
    kb = _support_cancel_kb(lang)
    if isinstance(update, CallbackQuery):
        try:
            await update.message.edit_text(text, reply_markup=kb)
        except Exception:
            await update.message.answer(text, reply_markup=kb)
        await update.answer()
    else:
        await update.answer(text, reply_markup=kb)


@router.message(SupportStates.message)
async def support_message(message: Message, state: FSMContext):
    lang = repo.get_lang(message.from_user.id)
    if not (message.text or "").strip():
        await message.answer(
            "⚠️ لطفاً پیام خود را به‌صورت متنی ارسال کنید."
            if lang == "fa" else
            "⚠️ Please send your message as text.",
            reply_markup=_support_cancel_kb(lang),
        )
        return
    # کاربر ممکن است از کیبورد قدیمی آمده و هنوز در DB نباشد.
    repo.get_or_create_user_minimal(message.from_user.id)
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=message.from_user.id).first()
        ticket = (s.query(Ticket)
                  .filter(Ticket.user_id == u.id, Ticket.status.in_(["open", "answered"]))
                  .order_by(Ticket.id.desc()).first())
        is_new = ticket is None
        if is_new:
            ticket = Ticket(user_id=u.id, subject=(message.text or "")[:60], status="open")
            s.add(ticket)
            s.flush()
        else:
            ticket.status = "open"
        s.add(TicketMessage(ticket_id=ticket.id, sender="user", text=message.text or ""))
        tid = ticket.id
    await state.clear()
    await message.answer(t("ticket_created", lang), reply_markup=back_to_menu_kb(lang))

    head = "🆕 تیکت" if is_new else "💬 پیام جدید در تیکت"
    for admin_id in settings.ADMIN_IDS:
        try:
            await message.bot.send_message(
                admin_id,
                f"{head} #{tid} از {esc(message.from_user.full_name)} "
                f"(@{esc(message.from_user.username)} / {message.from_user.id}):\n\n"
                f"{esc(message.text)}\n\n"
                f"برای پاسخ: /reply {tid} پاسخ‌شما\n"
                f"یا از «🎫 تیکت‌ها» در پنل مدیریت.")
        except Exception:
            pass
