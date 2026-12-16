# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""میدلورِ session (نه dispatcher) — روی هر درخواست خروجی به Bot API اجرا می‌شود،
نه روی آپدیت‌های ورودی. با این کار جایگزینی ایموجی پریمیوم روی *همه‌ی* متن‌های
پیام اعمال می‌شود، حتی آن‌هایی که مستقیم با f-string نوشته شده‌اند و از
app.utils.i18n.t() رد نمی‌شوند — نه فقط متن‌های قابل‌ویرایش از پنل ادمین.

فقط SendMessage و EditMessageText را دست‌کاری می‌کند و فقط وقتی مطمئنیم پیام
واقعاً با HTML رندر می‌شود. طبق امضای رسمی خودِ aiogram،
parse_mode: str | Default | None — یعنی وقتی صدازننده اصلاً parse_mode را
نمی‌دهد (مثل اکثر message.answer()/edit_text() های همین ربات)، مقدار واقعیِ
فیلد در این نقطه از پایپ‌لاین نه None است و نه رشته‌ی "HTML"، بلکه خودِ شیء
سنتینلِ Default('parse_mode') است (که بعداً به‌طور جداگانه به پیش‌فرض بات
یعنی HTML resolve می‌شود). قبلاً این حالت اصلاً چک نمی‌شد.
"""
from __future__ import annotations

import logging
from typing import Any, Callable

from aiogram.client.default import Default
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.methods import EditMessageText, SendMessage

from app.utils.premium_emoji import is_premium_active, render_message_emoji

log = logging.getLogger("premium_emoji")

# فقط این متدها متن اصلی پیام دارند و parse_mode=HTML رویشان معنا دارد.
_TEXT_METHODS = (SendMessage, EditMessageText)


class PremiumEmojiRequestMiddleware(BaseRequestMiddleware):
    """روی هر SendMessage/EditMessageText، فیلد text را از render_message_emoji رد می‌کند."""

    async def __call__(
        self,
        make_request: Callable[..., Any],
        bot: Any,
        method: Any,
    ) -> Any:
        if isinstance(method, _TEXT_METHODS):
            pm = getattr(method, "parse_mode", None)
            # None یا سنتینلِ حل‌نشده‌ی Default → یعنی پیش‌فرض بات (HTML) اعمال
            # خواهد شد؛ رشته‌ی صریح "HTML" هم که خودش قابل‌قبول است.
            safe = pm is None or isinstance(pm, Default) or pm == "HTML"
            text = getattr(method, "text", None)
            if safe and text:
                new_text = render_message_emoji(text)
                changed = new_text != text
                method.text = new_text
                # لاگ تشخیصی موقت — با پیشوند PREMIUM_EMOJI_DEBUG قابل grep است.
                log.info(
                    "PREMIUM_EMOJI_DEBUG method=%s active=%s pm_type=%s changed=%s text_head=%r",
                    type(method).__name__, is_premium_active(), type(pm).__name__,
                    changed, text[:30],
                )
            elif text:
                log.info(
                    "PREMIUM_EMOJI_DEBUG SKIPPED method=%s pm=%r pm_type=%s text_head=%r",
                    type(method).__name__, pm, type(pm).__name__, text[:30],
                )
        return await make_request(bot, method)
