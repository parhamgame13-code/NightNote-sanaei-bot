# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""میدلورِ session — تور ایمنی ناوبری.

هر پیام متنی/رسانه‌ای خروجی به چت خصوصی که کیبورد ندارد، خودکار دکمه‌ی
«منوی اصلی» می‌گیرد (برای ادمین‌ها دکمه‌ی «پنل مدیریت» هم اضافه می‌شود)
تا هیچ پیام تأیید/خطا/اطلاع‌رسانی بن‌بست نباشد و کاربر مجبور به /start
زدن نشود. پیام‌هایی که خودشان کیبورد دارند دست‌نخورده می‌مانند؛
پیام‌های کانال/گروه (chat_id منفی) و پیام‌های «در حال...» موقت هم
دست‌نخورده‌اند تا وسط عملیات دکمه‌ی فرارِ اشتباه نیاید.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.methods import (
    CopyMessage,
    EditMessageCaption,
    EditMessageText,
    SendDocument,
    SendMessage,
    SendPhoto,
)

log = logging.getLogger("navigation")

# سقف امن متن پیام تلگرام ۴۰۹۶ و کپشن ۱۰۲۴ کاراکتر است؛ متن داینامیک
# بلند (لیست کاربران/سرویس‌ها/گزارش‌ها) نباید MESSAGE_TOO_LONG بدهد.
_MAX_TEXT = 4000
_MAX_CAPTION = 1000
_TRUNCATED_NOTE = "\n\n… (ادامه متن به‌علت محدودیت طول پیام حذف شد)"


def cap_long_text(text: str, limit: int = _MAX_TEXT) -> str:
    """برش امن متن بلند در مرز خط، بدون شکستن تگ HTML باز."""
    if not text or len(text) <= limit:
        return text
    cut = text[:limit - len(_TRUNCATED_NOTE)]
    if "\n" in cut:
        cut = cut.rsplit("\n", 1)[0]
    # تگ ناتمام انتهایی (<tg-emoji ... یا <b) حذف شود
    lt, gt = cut.rfind("<"), cut.rfind(">")
    if lt > gt:
        cut = cut[:lt].rstrip()
    return cut + _TRUNCATED_NOTE

_NAV_METHODS = (SendMessage, EditMessageText, SendPhoto, SendDocument,
                CopyMessage)
_LOADING_PREFIXES = ("⏳",)


def _is_private_chat(chat_id: Any) -> bool:
    try:
        return int(chat_id) > 0
    except (TypeError, ValueError):
        return False


def _nav_kb(chat_id: int):
    from app.keyboards.menus import admin_nav_kb, back_to_menu_kb
    from app.services import repo

    lang = "fa"
    is_admin = False
    try:
        lang = repo.get_lang(chat_id) or "fa"
        is_admin = repo.is_admin(chat_id)
    except Exception:
        log.exception("nav kb lookup failed for chat_id=%s", chat_id)
    if is_admin:
        return admin_nav_kb()
    return back_to_menu_kb(lang)


class NavigationRequestMiddleware(BaseRequestMiddleware):
    """به پیام خصوصیِ بدون کیبورد، دکمه‌ی برگشت به منو اضافه می‌کند."""

    async def __call__(
        self,
        make_request: Callable[..., Any],
        bot: Any,
        method: Any,
    ) -> Any:
        if isinstance(method, (SendMessage, EditMessageText)):
            if getattr(method, "text", None):
                capped = cap_long_text(str(method.text))
                if capped != method.text:
                    method.text = capped
                    method.entities = None
        if isinstance(method, (SendPhoto, SendDocument)):
            if getattr(method, "caption", None):
                capped = cap_long_text(str(method.caption), _MAX_CAPTION)
                if capped != method.caption:
                    method.caption = capped
                    method.caption_entities = None
        if isinstance(method, _NAV_METHODS):
            chat_id = getattr(method, "chat_id", None)
            # کپیِ پیش‌نمایش همگانی در چت خود ادمین عین پیام اصلی می‌ماند.
            is_preview_copy = isinstance(method, CopyMessage) and \
                str(getattr(method, "from_chat_id", "")) == str(chat_id)
            if _is_private_chat(chat_id) and not is_preview_copy \
                    and getattr(method, "reply_markup", None) is None:
                text = getattr(method, "text", None) \
                    or getattr(method, "caption", None) or ""
                if not str(text).lstrip().startswith(_LOADING_PREFIXES):
                    try:
                        method.reply_markup = _nav_kb(int(chat_id))
                    except Exception:
                        # ناوبری تزئینی است؛ خطایش هرگز نباید ارسال پیام
                        # اصلی را خراب کند.
                        log.exception("adding nav keyboard failed; "
                                      "sending original")
        try:
            try:
                return await make_request(bot, method)
            except TelegramNetworkError:
                # قطع لحظه‌ای اتصال به تلگرام (Connection reset) نباید
                # صفحه را خراب کند؛ ویرایش پیام بی‌خطر است و دوباره
                # تلاش می‌شود. ارسال پیام جدید تکرار نمی‌شود تا پیام
                # تکراری نرود.
                if not isinstance(method, (EditMessageText,
                                           EditMessageCaption)):
                    raise
                for delay in (0.5, 1.5):
                    await asyncio.sleep(delay)
                    try:
                        return await make_request(bot, method)
                    except TelegramNetworkError:
                        continue
                raise
        except TelegramBadRequest as exc:
            # پیام عکس/فایل متن ندارد و edit_text روی آن خطا می‌دهد؛
            # به‌جای کرش، همان متن با کیبوردش به‌صورت پیام جدید می‌رود.
            msg = str(exc).lower()
            if "message is not modified" in msg:
                return True
            uneditable = (
                "there is no text in the message to edit" in msg
                or "message can't be edited" in msg
                or "message to edit not found" in msg
                or "there is no caption in the message to edit" in msg
            )
            if uneditable and isinstance(method, (EditMessageText,
                                                   EditMessageCaption)):
                text = getattr(method, "text", None) or \
                    getattr(method, "caption", None)
                if text and getattr(method, "chat_id", None) is not None:
                    log.warning("edit failed (%s); sending new message", exc)
                    return await make_request(bot, SendMessage(
                        chat_id=method.chat_id, text=text,
                        parse_mode=getattr(method, "parse_mode", None),
                        entities=getattr(method, "entities", None) or
                        getattr(method, "caption_entities", None),
                        reply_markup=getattr(method, "reply_markup", None),
                    ))
            raise
