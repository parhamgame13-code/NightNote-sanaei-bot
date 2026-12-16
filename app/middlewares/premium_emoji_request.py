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
from collections.abc import Callable
from typing import Any

from aiogram.client.default import Default
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.methods import EditMessageText, SendMessage

from app.utils.premium_emoji import render_message_emoji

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
            # فقط وقتی پیام واقعاً با HTML رندر می‌شود تگ <tg-emoji> معنا دارد:
            #   • parse_mode="HTML" صریح، یا
            #   • سنتینل Default (یعنی پیش‌فرض بات، که در bot.py روی HTML است).
            # parse_mode=None صریح یعنی «متن ساده» — دست‌کاری‌اش تگ خام را
            # جلوی چشم کاربر می‌گذارد، پس رد می‌شود. پیام‌های دارای entities
            # هم رد می‌شوند: درج تگ، offsetهای entityها را جابه‌جا و پیام
            # را خراب می‌کند (تلگرام parse_mode+entities را با هم نمی‌پذیرد).
            safe = isinstance(pm, Default) or pm == "HTML"
            entities = getattr(method, "entities", None)
            text = getattr(method, "text", None)
            if safe and text and not entities:
                try:
                    method.text = render_message_emoji(text)
                except Exception:
                    # ایموجی پریمیوم تزئینی است؛ خطایش هرگز نباید ارسال
                    # پیام اصلی را خراب کند — متن اصلی دست‌نخورده می‌رود.
                    log.exception("premium emoji render failed; sending original")
        return await make_request(bot, method)
