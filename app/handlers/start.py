# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""شروع، عضویت اجباری، انتخاب زبان"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.keyboards.menus import force_join_kb, lang_kb, main_menu_kb
from app.services import referral, repo
from app.services.settings_store import free_trial_enabled, get_force_channels
from app.middlewares.guard import not_joined_channels
from app.utils.helpers import esc
from app.utils.i18n import SUPPORTED_LANGS, normalize_lang, t

router = Router()


async def _not_joined_channels(bot, user_id: int) -> list[str]:
    """کانال‌های عضو‌نشده — fail-closed: خطای API یعنی «عضویت تأیید نشد»
    و همه‌ی کانال‌ها pending حساب می‌شوند (قبلاً هر خطایی یعنی عضو است و
    عضویت اجباری با یک خطای شبکه دور زده می‌شد). اجرای اصلی روی همه‌ی
    هندلرها با ForceJoinMiddleware است؛ اینجا فقط برای /start و checkjoin."""
    channels = get_force_channels()
    if not channels:
        return []
    try:
        return await not_joined_channels(bot, user_id, channels)
    except Exception:
        return channels


async def _grant_referral_signup_gb(bot, user_id: int) -> None:
    try:
        res = await referral.grant_referral_signup_gb(bot, user_id)
        if res:
            referrer_tg, gb = res
            lang_ref = repo.get_lang(referrer_tg)
            await bot.send_message(referrer_tg, t("ref_signup_gb_granted", lang_ref, gb=gb), parse_mode="HTML")
    except Exception:
        pass


def _main_kb(lang: str, is_admin: bool):
    return main_menu_kb(lang, is_admin=is_admin, trial_enabled=free_trial_enabled())


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    # همیشه state پاک می‌شه تا تیکت/تنظیمات قبلی قاتی نشه
    await state.clear()

    args = message.text.split(maxsplit=1)
    referrer = None
    if len(args) > 1 and args[1].startswith("ref"):
        try:
            referrer = int(args[1][3:])
        except ValueError:
            pass

    u = repo.get_or_create_user(
        message.from_user.id,
        message.from_user.username or "",
        message.from_user.full_name or "",
        referrer_id=referrer,
    )
    lang = u["lang"]

    if u["created"]:
        gb = referral.grant_welcome_gb(message.from_user.id)
        if gb:
            try:
                await message.answer(t("welcome_gb_granted", lang, gb=gb), parse_mode="HTML")
            except Exception:
                pass

    if u["is_banned"]:
        await message.answer(t("banned", lang))
        return

    if not u["is_admin"]:
        pending = await _not_joined_channels(message.bot, message.from_user.id)
        if pending:
            await message.answer(
                t("force_join", lang),
                reply_markup=force_join_kb(pending, lang),
            )
            return

    await _grant_referral_signup_gb(message.bot, message.from_user.id)
    await message.answer(
        t("start", lang, name=esc(message.from_user.first_name)),
        reply_markup=_main_kb(lang, u["is_admin"]),
    )


@router.message(Command("cancel"))
async def cancel_anywhere(message: Message, state: FSMContext):
    """دستور /cancel در هر مرحله (هر FSM state) کار می‌کند و به منوی اصلی برمی‌گرداند.
    باید در اولین router ثبت‌شده (start) باشد تا قبل از هندلرهای state-محورِ
    routerهای بعدی (wallet/buy/admin/...) اجرا شود."""
    lang = repo.get_lang(message.from_user.id)
    current = await state.get_state()
    if current is None:
        await message.answer(t("nothing_to_cancel", lang))
        return
    data = await state.get_data()
    old_id = data.get("ui_msg_id")
    if old_id:
        try:
            await message.bot.delete_message(message.chat.id, old_id)
        except Exception:
            pass
    try:
        await message.delete()
    except Exception:
        pass
    await state.clear()
    is_admin = repo.is_admin(message.from_user.id)
    await message.answer(t("operation_cancelled", lang),
                         reply_markup=_main_kb(lang, is_admin))


@router.callback_query(F.data == "state:cancel")
async def cancel_state_cb(call: CallbackQuery, state: FSMContext):
    """دکمه‌ی «❌ لغو» عمومی: هر FSM state ای که باشیم پاک می‌شود و به منوی اصلی برمی‌گردیم.
    پیام فعلی ادیت می‌شود (نه پیام جدید) تا چت شلوغ نشود."""
    await state.clear()
    lang = repo.get_lang(call.from_user.id)
    is_admin = repo.is_admin(call.from_user.id)
    kb = _main_kb(lang, is_admin)
    try:
        await call.message.edit_text(t("operation_cancelled", lang), reply_markup=kb)
    except Exception:
        # مثلاً پیام قابل ادیت نیست (خیلی قدیمی/رسانه‌ای)؛ در این حالت پیام قدیمی حذف
        # و یک پیام تازه جایگزین می‌شود.
        try:
            await call.message.delete()
        except Exception:
            pass
        await call.message.answer(t("operation_cancelled", lang), reply_markup=kb)
    await call.answer()


@router.callback_query(F.data == "menu:home")
async def menu_home(call: CallbackQuery, state: FSMContext):
    """بازگشت به منوی اصلی — state پاک می‌شه تا چیزی قاتی نشه."""
    await state.clear()
    lang = repo.get_lang(call.from_user.id)
    is_admin = repo.is_admin(call.from_user.id)
    kb = _main_kb(lang, is_admin)
    text = t("start", lang, name=esc(call.from_user.first_name))
    try:
        await call.message.edit_text(text, reply_markup=kb)
    except Exception:
        await call.message.answer(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data == "checkjoin")
async def check_join(call: CallbackQuery, state: FSMContext):
    await state.clear()
    lang = repo.get_lang(call.from_user.id)
    pending = await _not_joined_channels(call.bot, call.from_user.id)
    if not pending:
        await _grant_referral_signup_gb(call.bot, call.from_user.id)
        await call.message.delete()
        await call.message.answer(
            t("start", lang, name=esc(call.from_user.first_name)),
            reply_markup=_main_kb(lang, repo.is_admin(call.from_user.id)),
        )
    else:
        await call.answer(t("not_joined", lang), show_alert=True)


@router.callback_query(F.data == "menu:lang")
async def choose_lang(update, state: FSMContext):
    await state.clear()
    if isinstance(update, CallbackQuery):
        try:
            await update.message.edit_text(
                "🌐 زبان ربات را انتخاب کنید:\nChoose your language:",
                reply_markup=lang_kb(),
            )
        except Exception:
            await update.message.answer(
                "🌐 زبان ربات را انتخاب کنید:\nChoose your language:",
                reply_markup=lang_kb(),
            )
        await update.answer()
    else:
        await update.answer(
            "🌐 زبان ربات را انتخاب کنید:\nChoose your language:",
            reply_markup=lang_kb(),
        )


@router.callback_query(F.data.startswith("setlang:"))
async def set_lang(call: CallbackQuery, state: FSMContext):
    await state.clear()
    raw = call.data.split(":", 1)[1]
    # فقط زبان‌های پشتیبانی‌شده؛ مقدار دستکاری‌شده (مثل ../) ذخیره نمی‌شود.
    lang = raw if raw in SUPPORTED_LANGS else normalize_lang(raw)
    repo.set_lang(call.from_user.id, lang)
    kb = _main_kb(lang, repo.is_admin(call.from_user.id))
    try:
        await call.message.edit_text(t("lang_set", lang), reply_markup=kb)
    except Exception:
        await call.message.answer(t("lang_set", lang), reply_markup=kb)
