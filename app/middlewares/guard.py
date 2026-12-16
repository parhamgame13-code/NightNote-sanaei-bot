# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""میدلورهای گارد: بن، حالت تعمیر، ضد فلود و عضویت اجباری (force-join).

قاعده‌ی معافیت در همه‌ی گاردها یکی است: فقط مالک (ADMIN_IDS در .env) معاف
است تا همیشه بتواند ربات را نجات دهد؛ ادمین‌های full/support مثل بقیه
مشمول بن/تعمیر/فلود می‌شوند (قبلاً هر ادمینی از همه‌چیز معاف بود).

ثبت در bot.py:
    dp.update.middleware(BanMiddleware())
    dp.update.middleware(MaintenanceMiddleware())
    dp.update.middleware(ForceJoinMiddleware())
    dp.message.middleware(throttle); dp.callback_query.middleware(throttle)
"""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from app.config import settings
from app.services import repo

log = logging.getLogger("guard")


class BanMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user and not repo.is_owner(user.id) and repo.is_banned(user.id):
            return  # نادیده گرفتن کاربر بن‌شده (مالک هرگز قفل نمی‌شود)
        return await handler(event, data)


class MaintenanceMiddleware(BaseMiddleware):
    """وقتی ربات خاموش است، همه جز مالک مسدود و پیام «موقتاً خاموش» می‌گیرند."""

    _MSG = "🔴 ربات موقتاً در دسترس نیست.\nلطفاً کمی بعد دوباره امتحان کنید."

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user and not repo.is_owner(user.id):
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
    """محدودیت ضد فلود: اگر کاربر سریع‌تر از THROTTLE_RATE پیام/کلیک بفرستد،
    نادیده گرفته می‌شود. فقط مالک معاف است.
    حافظه‌ی ساده‌ی in-memory با پاکسازی خودکار برای جلوگیری از رشد بی‌رویه.
    """

    def __init__(self, rate: float | None = None) -> None:
        super().__init__()
        self.rate = rate if rate is not None else settings.THROTTLE_RATE
        self._last: dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if self.rate <= 0:
            return await handler(event, data)
        user = data.get("event_from_user")
        # فقط روی پیام و کلیک دکمه اعمال شود؛ بقیه‌ی آپدیت‌ها رد شوند
        if user and isinstance(event, (Message, CallbackQuery)) \
                and not repo.is_owner(user.id):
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


# ─────────────────── عضویت اجباری (force-join) ───────────────────

_CHANNEL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,}$")
_MEMBER_STATUSES = ("member", "administrator", "creator")


def valid_force_channels(channels: list[str]) -> list[str]:
    """فقط کانال‌های معتبر: یوزرنیم عمومی یا آیدی عددی -100... .
    مقدار خراب در تنظیمات نادیده گرفته می‌شود (و لاگ می‌شود) تا یک تایپ
    اشتباه، همه‌ی کاربران را برای همیشه قفل نکند."""
    out = []
    for ch in channels or []:
        ch = str(ch).strip().lstrip("@")
        if _CHANNEL_RE.match(ch) or re.fullmatch(r"-100\d+", ch):
            out.append(ch)
        elif ch:
            log.warning("force-join channel ignored (invalid): %r", ch)
    return out


def member_status_joined(status: str, is_member: bool | None = None) -> bool:
    """آیا وضعیت عضویت یعنی «عضو است»؟ restricted فقط وقتی is_member باشد."""
    if status in _MEMBER_STATUSES:
        return True
    if status == "restricted":
        return bool(is_member)
    return False


async def not_joined_channels(bot, user_id: int,
                              channels: list[str]) -> list[str]:
    """کانال‌هایی که کاربر عضوشان نیست. خطای API تلگرام عمداً بالا می‌رود
    تا صدازننده fail-closed رفتار کند (قبلاً هر خطایی یعنی «عضو است»)."""
    pending = []
    for ch in valid_force_channels(channels):
        chat_id: str | int = int(ch) if ch.startswith("-100") else f"@{ch}"
        member = await bot.get_chat_member(chat_id, user_id)
        if not member_status_joined(member.status,
                                     getattr(member, "is_member", None)):
            pending.append(ch)
    return pending


class ForceJoinMiddleware(BaseMiddleware):
    """عضویت اجباری روی همه‌ی هندلرهای کاربر (نه فقط /start) — fail-closed.

    • ادمین‌ها (owner/full/support) معاف‌اند.
    • خطای بررسی عضویت = مسدود با پیام «دوباره تلاش کنید»، نه عبور آزاد.
    • کیبوردهای قدیمی هم نمی‌توانند دور بزنند، چون چک قبل از هر هندلر است.
    • استثناها: /start و دکمه‌ی «عضو شدم» (checkjoin) تا کاربر راه ورود
      داشته باشد، انتخاب زبان، لغو عملیات، و successful_payment (پول
      گرفته شده؛ اعتباردهی نباید به‌خاطر عضویت گم شود).
    """

    _RETRY_FA = ("⚠️ بررسی عضویت کانال موقتاً ممکن نیست. "
                 "چند لحظه دیگر دوباره تلاش کنید.")
    _RETRY_EN = ("⚠️ Channel membership check is temporarily unavailable. "
                 "Please try again in a moment.")
    _CACHE_TTL = 60.0        # کش نتیجه‌ی مثبت (عضو است) برای کم‌کردن تماس API
    _NOTICE_COOLDOWN = 15.0  # فاصله‌ی حداقلی بین دو پیام راهنمای عضویت

    def __init__(self) -> None:
        super().__init__()
        self._joined_cache: dict[tuple[int, tuple[str, ...]], float] = {}
        self._last_notice: dict[int, float] = {}

    @staticmethod
    def _is_exempt(event: TelegramObject) -> bool:
        if isinstance(event, Message):
            if event.successful_payment:
                return True
            text = (event.text or "").strip()
            return text.startswith("/start") or text.startswith("/cancel")
        if isinstance(event, CallbackQuery):
            data = event.data or ""
            return (data in ("checkjoin", "menu:lang", "state:cancel")
                    or data.startswith("setlang:"))
        return True  # آپدیت‌های دیگر (pre_checkout و...) اینجا بررسی نمی‌شوند

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if not user or self._is_exempt(event):
            return await handler(event, data)
        if repo.is_admin(user.id):
            return await handler(event, data)

        from app.services.settings_store import get_force_channels
        channels = valid_force_channels(get_force_channels())
        if not channels:
            return await handler(event, data)

        cache_key = (user.id, tuple(channels))
        now = time.monotonic()
        if self._joined_cache.get(cache_key, 0.0) > now:
            return await handler(event, data)

        bot = data.get("bot")
        lang = repo.get_lang(user.id)
        try:
            pending = await not_joined_channels(bot, user.id, channels)
        except Exception:
            log.exception("force-join check failed for user %s", user.id)
            await self._block(event, user.id,
                              self._RETRY_FA if lang == "fa" else self._RETRY_EN,
                              kb=None)
            return None

        if not pending:
            self._joined_cache[cache_key] = now + self._CACHE_TTL
            if len(self._joined_cache) > 10000:
                self._joined_cache = {
                    k: v for k, v in self._joined_cache.items() if v > now}
            return await handler(event, data)

        from app.keyboards.menus import force_join_kb
        from app.utils.i18n import t
        await self._block(event, user.id, t("force_join", lang),
                          kb=force_join_kb(pending, lang))
        return None

    async def _block(self, event: TelegramObject, user_id: int,
                     text: str, kb) -> None:
        now = time.monotonic()
        if isinstance(event, CallbackQuery):
            try:
                await event.answer(text, show_alert=True)
            except Exception:
                pass
            # پیام راهنما با دکمه‌های عضویت فقط گاهی فرستاده می‌شود تا
            # کلیک‌های پشت‌سرهم روی کیبورد قدیمی چت را پر نکند.
            if kb is not None and event.message is not None \
                    and now - self._last_notice.get(user_id, 0.0) \
                    >= self._NOTICE_COOLDOWN:
                self._last_notice[user_id] = now
                try:
                    await event.message.answer(text, reply_markup=kb)
                except Exception:
                    pass
        elif isinstance(event, Message):
            if now - self._last_notice.get(user_id, 0.0) \
                    < self._NOTICE_COOLDOWN and kb is not None:
                return
            self._last_notice[user_id] = now
            try:
                await event.answer(text, reply_markup=kb)
            except Exception:
                pass
