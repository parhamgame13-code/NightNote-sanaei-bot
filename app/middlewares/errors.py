# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""میدلور سراسری خطا: هر خطای پیش‌بینی‌نشده در هندلرها را می‌گیرد،
به کاربر پیام «مشکلی پیش اومد» می‌دهد (به‌جای سکوت یا کرش) و خلاصه‌ی
خطا + traceback را مستقیم برای ادمین(ها) در تلگرام می‌فرستد."""
from __future__ import annotations

import logging
import traceback
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware, Bot
from aiogram.types import CallbackQuery, Message, TelegramObject

from app.config import settings

log = logging.getLogger("errors")

_USER_MSG_FA = "⚠️ مشکلی پیش اومد. تیم فنی مطلع شد؛ لطفاً چند لحظه دیگر دوباره امتحان کنید."
_USER_MSG_EN = "⚠️ Something went wrong. Our team has been notified; please try again shortly."

# جلوگیری از اسپم‌شدن ادمین با یک خطای تکراری پشت‌سرهم
_last_sent: dict[str, float] = {}
_COOLDOWN_SEC = 30


class ErrorReportMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        try:
            return await handler(event, data)
        except Exception as exc:  # noqa: BLE001 — عمداً همه‌چیز گرفته می‌شود
            await self._handle(exc, event, data)
            return None

    async def _handle(self, exc: Exception, event: TelegramObject, data: dict[str, Any]) -> None:
        tb = traceback.format_exc()
        log.error("Unhandled error: %s\n%s", exc, tb)

        # پیام مبهم/سکوت را برای کاربر جبران کن
        try:
            if isinstance(event, CallbackQuery):
                lang = "fa"
                try:
                    await event.answer(_USER_MSG_FA if lang == "fa" else _USER_MSG_EN, show_alert=True)
                except Exception:
                    pass
                if event.message:
                    await event.message.answer(_USER_MSG_FA)
            elif isinstance(event, Message):
                await event.answer(_USER_MSG_FA)
        except Exception:
            pass  # اگر ارسال پیام به کاربر هم شکست خورد، حداقل ادمین مطلع می‌شود

        await self._notify_admins(exc, tb, event, data)

    async def _notify_admins(self, exc: Exception, tb: str, event: TelegramObject, data: dict[str, Any]) -> None:
        import time
        key = f"{type(exc).__name__}:{str(exc)[:120]}"
        now = time.monotonic()
        if now - _last_sent.get(key, 0) < _COOLDOWN_SEC:
            return
        _last_sent[key] = now

        bot: Bot | None = data.get("bot")
        if not bot or not settings.ADMIN_IDS:
            return

        user_id = None
        if isinstance(event, (Message, CallbackQuery)):
            user_id = event.from_user.id if event.from_user else None

        short_tb = tb[-3000:]  # جلوگیری از رد شدن از سقف طول پیام تلگرام
        text = (
            "🔴 <b>خطای پیش‌بینی‌نشده</b>\n"
            f"کاربر: <code>{user_id}</code>\n"
            f"نوع: <code>{type(exc).__name__}</code>\n"
            f"پیام: <code>{str(exc)[:300]}</code>\n\n"
            f"<pre>{short_tb}</pre>"
        )
        for admin_id in settings.ADMIN_IDS:
            try:
                await bot.send_message(admin_id, text)
            except Exception:
                # اگر HTML فرمتِ traceback شکسته باشد، بدون فرمت دوباره امتحان کن
                try:
                    await bot.send_message(
                        admin_id,
                        f"خطای پیش‌بینی‌نشده از کاربر {user_id}: {exc}",
                    )
                except Exception:
                    log.error("Failed to notify admin %s about error", admin_id)
