# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""میدلور: مسدودسازی کاربران بن‌شده + ضد اسپم/فلود + حالت تعمیر"""
from __future__ import annotations

import time
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from app.config import settings
from app.services import repo


class BanMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user and repo.is_banned(user.id) and not repo.is_admin(user.id):
            return  # نادیده گرفتن کاربر بن‌شده
        return await handler(event, data)


class MaintenanceMiddleware(BaseMiddleware):
    """وقتی ربات خاموش است، کاربران عادی را مسدود و پیام «موقتاً خاموش» می‌فرستد.

    ادمین‌ها در هر صورت می‌توانند از ربات استفاده کنند.
    """

    _MSG = "🔴 ربات موقتاً در دسترس نیست.\nلطفاً کمی بعد دوباره امتحان کنید."

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user and not repo.is_admin(user.id):
            from app.services.settings_store import get_bot_active
            if not get_bot_active():
                if isinstance(event, Message):
                    try:
                        await event.answer(self._MSG)
                    except Exception:
                        pass
                elif isinstance(event, CallbackQuery):
                    try:
                        await event.answer(self._MSG, show_alert=True)
                    except Exception:
                        pass
                return
        return await handler(event, data)


class ThrottleMiddleware(BaseMiddleware):
    """محدودیت ضد فلود: اگر کاربر سریع‌تر از THROTTLE_RATE پیام/کلیک بفرستد، نادیده گرفته می‌شود.

    روی هر دو نوع آپدیت پیام و کلیک دکمه اعمال می‌شود و ادمین‌ها مستثنی هستند.
    حافظه‌ی ساده‌ی in-memory با پاکسازی خودکار برای جلوگیری از رشد بی‌رویه.
    """

    def __init__(self, rate: float | None = None) -> None:
        super().__init__()
        self.rate = rate if rate is not None else settings.THROTTLE_RATE
        self._last: Dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        if self.rate <= 0:
            return await handler(event, data)
        user = data.get("event_from_user")
        # فقط روی پیام و کلیک دکمه اعمال شود؛ بقیه‌ی آپدیت‌ها رد شوند
        if user and isinstance(event, (Message, CallbackQuery)) and not repo.is_admin(user.id):
            now = time.monotonic()
            last = self._last.get(user.id, 0.0)
            if now - last < self.rate:
                # فلود: نادیده بگیر (برای کلیک، یک پاسخ کوتاه بده تا اسپینر دکمه بسته شود)
                if isinstance(event, CallbackQuery):
                    try:
                        await event.answer("⏳ کمی آرام‌تر…", show_alert=False)
                    except Exception:
                        pass
                return
            self._last[user.id] = now
            # پاکسازی دوره‌ای حافظه
            if len(self._last) > 5000:
                cutoff = now - 60
                self._last = {k: v for k, v in self._last.items() if v > cutoff}
        return await handler(event, data)
