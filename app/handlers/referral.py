# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""بخش زیرمجموعه‌گیری (رفرال غیرپولی): منو + آمار + موجودی گیگ رایگان + قوانین."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from app.keyboards.menus import referral_back_kb, referral_menu_kb
from app.services import referral, repo, wallet
from app.utils.helpers import expandable_quote
from app.utils.i18n import t

router = Router()


def _fmt_gb(gb: float) -> str:
    return str(int(gb)) if float(gb).is_integer() else f"{gb:.1f}"


async def _invite_link(bot, tg_id: int) -> str:
    me = await bot.get_me()
    return f"https://t.me/{me.username}?start=ref{tg_id}"


def _stats_text(tg_id: int, lang: str) -> str:
    st = referral.referral_stats(tg_id)
    bar = referral.progress_bar(st["progress"], st["size"])
    return t(
        "ref_stats_text", lang,
        members=st["members"],
        qualified=st["qualified"],
        rewards=st["rewards_issued"],
        reward_days=st["reward_days"],
        bar=bar,
        remaining=st["remaining"],
        free_gb=_fmt_gb(st["free_gb_balance"]),
    )


def _freegb_text(tg_id: int, lang: str) -> str:
    st = referral.referral_stats(tg_id)
    return t(
        "ref_freegb_text", lang,
        free_gb=_fmt_gb(st["free_gb_balance"]),
        welcome=st["earned_welcome"],
        ref_count=st["members"],
        per=st["per_referral_gb"],
        ref_gb=st["earned_referrals"],
        milestone_count=st["rewards_issued"],
        milestone_days=st["reward_days"],
    )


@router.callback_query(F.data == "menu:referral")
async def referral_entry(update):
    lang = repo.get_lang(update.from_user.id)
    kb = referral_menu_kb(lang)
    if isinstance(update, CallbackQuery):
        try:
            await update.message.edit_text(t("ref_menu_title", lang), reply_markup=kb)
        except Exception:
            await update.message.answer(t("ref_menu_title", lang), reply_markup=kb)
        await update.answer()
    else:
        await update.answer(t("ref_menu_title", lang), reply_markup=kb)


@router.callback_query(F.data == "ref:menu")
async def ref_menu(call: CallbackQuery):
    lang = repo.get_lang(call.from_user.id)
    await call.message.edit_text(t("ref_menu_title", lang),
                                 reply_markup=referral_menu_kb(lang))
    await call.answer()


@router.callback_query(F.data == "ref:link")
async def ref_link(call: CallbackQuery):
    lang = repo.get_lang(call.from_user.id)
    link = await _invite_link(call.bot, call.from_user.id)
    await call.message.edit_text(t("ref_link_text", lang, link=link),
                                 reply_markup=referral_back_kb(lang),
                                 disable_web_page_preview=True)
    await call.answer()


@router.callback_query(F.data == "ref:stats")
async def ref_stats(call: CallbackQuery):
    lang = repo.get_lang(call.from_user.id)
    await call.message.edit_text(_stats_text(call.from_user.id, lang),
                                 reply_markup=referral_back_kb(lang))
    await call.answer()


@router.callback_query(F.data == "ref:freegb")
async def ref_freegb(call: CallbackQuery):
    lang = repo.get_lang(call.from_user.id)
    await call.message.edit_text(_freegb_text(call.from_user.id, lang),
                                 reply_markup=referral_back_kb(lang))
    await call.answer()


@router.callback_query(F.data == "ref:rules")
async def ref_rules(call: CallbackQuery):
    lang = repo.get_lang(call.from_user.id)
    raw_text = t("ref_rules_text", lang,
                 welcome=referral.welcome_gb(),
                 per=referral.per_referral_gb(),
                 size=referral.milestone_size(),
                 days=referral.milestone_days())
    body, entities = expandable_quote(raw_text)
    await call.message.edit_text(
        body,
        entities=entities,
        reply_markup=referral_back_kb(lang),
    )
    await call.answer()
