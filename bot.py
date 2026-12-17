# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""نقطه ورود ربات — اجرا با Polling (بدون نیاز به Webhook)"""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault

from app.config import settings
from app.database.db import init_db
from app.handlers import register_all
from app.middlewares.errors import ErrorReportMiddleware
from app.middlewares.guard import BanMiddleware, ForceJoinMiddleware, MaintenanceMiddleware, ThrottleMiddleware
from app.middlewares.navigation import NavigationRequestMiddleware
from app.middlewares.premium_emoji_request import PremiumEmojiRequestMiddleware
from app.scheduler import setup_scheduler
from app.webserver.server import start_webserver

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("bot")


async def setup_bot_commands(bot: Bot) -> None:
    """منوی دستورات (/) — یک لیست عمومی برای همه و یک لیست کامل‌تر فقط برای ادمین‌ها،
    تا لازم نباشه دستورات رو حفظ باشید؛ کافیه روی / بزنید."""
    public_cmds = [
        BotCommand(command="start", description="شروع / منوی اصلی"),
    ]
    await bot.set_my_commands(public_cmds, scope=BotCommandScopeDefault())

    admin_cmds = public_cmds + [
        BotCommand(command="revenue", description="📈 گزارش مالی/درآمد"),
        BotCommand(command="health", description="🩺 وضعیت زنده پنل‌ها/صف پرداخت/بکاپ"),
        BotCommand(command="inbounds", description="📡 لیست inboundهای پنل"),
        BotCommand(command="setinbound", description="🔧 تنظیم inbound پنل"),
        BotCommand(command="setrate", description="💱 تنظیم نرخ ارز دستی"),
        BotCommand(command="settext", description="✏️ ویرایش متن‌های ربات"),
        BotCommand(command="reply", description="💬 پاسخ به تیکت کاربر"),
        BotCommand(command="cleanexpired", description="🧹 پاک‌سازی فوری سرویس‌های منقضی"),
        BotCommand(command="fixremarks", description="🏷 اصلاح اسم‌های خراب سرویس‌های قدیمی"),
        BotCommand(command="fixsublinks", description="🔗 ترمیم لینک ساب سرویس‌های قدیمی"),
        BotCommand(command="subdebug", description="🔍 پاسخ خام سرور ساب برای یک سرویس"),
    ]
    for admin_id in settings.ADMIN_IDS:
        try:
            await bot.set_my_commands(admin_cmds, scope=BotCommandScopeChat(chat_id=admin_id))
        except Exception:
            log.warning("Could not set command menu for admin %s", admin_id)


async def main() -> None:
    settings.validate()
    init_db()
    log.info("Database ready.")

    bot = Bot(
        token=settings.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    # روی هر پیام خروجی (SendMessage/EditMessageText)، ایموجی‌های پریمیومِ ثبت‌شده
    # را خودکار جایگزین می‌کند — چه متن از t() آمده باشد چه هاردکد در کد باشد.
    bot.session.middleware(PremiumEmojiRequestMiddleware())
    # تور ایمنی ناوبری: پیام خصوصیِ بدون کیبورد خودکار دکمه‌ی منوی اصلی
    # می‌گیرد تا هیچ صفحه‌ای بن‌بست نباشد و کاربر /start نزند.
    bot.session.middleware(NavigationRequestMiddleware())
    dp = Dispatcher(storage=MemoryStorage())

    # میدلورها
    # اول از همه: هر خطای پیش‌بینی‌نشده در هر هندلری را می‌گیرد و به ادمین گزارش می‌دهد
    dp.update.middleware(ErrorReportMiddleware())
    dp.update.middleware(BanMiddleware())
    dp.update.middleware(MaintenanceMiddleware())
    # عضویت اجباری کانال برای همه هندلرها (fail-closed) — نه فقط /start
    dp.update.middleware(ForceJoinMiddleware())
    # ضد اسپم/فلود روی پیام‌ها و کلیک دکمه‌ها
    throttle = ThrottleMiddleware()
    dp.message.middleware(throttle)
    dp.callback_query.middleware(throttle)

    # روترها
    register_all(dp)

    # زمان‌بند
    setup_scheduler(bot)
    log.info("Scheduler started.")

    # وب‌سرور داخلی ساب (اگر در .env فعال باشد) — کنار Polling بالا می‌آید
    web_runner = None
    if settings.WEB_ENABLED:
        try:
            web_runner = await start_webserver()
        except Exception:
            log.exception("Webserver failed to start; continuing with polling only.")

    import aiogram
    log.info("aiogram %s (Telegram Bot API 10.5)", aiogram.__version__)
    me = await bot.get_me()
    log.info("Bot @%s is up. Polling...", me.username)
    await setup_bot_commands(bot)
    # آپدیت‌های معلقِ دوران خاموشی دور ریخته می‌شوند تا بعد از ری‌استارت
    # دستورهای قدیمی (مثلاً کلیک خرید) دوباره اجرا نشوند — آگاهانه و لاگ‌شده.
    log.warning("Dropping pending updates from downtime (drop_pending_updates=True).")
    await bot.delete_webhook(drop_pending_updates=True)
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        # خاموشی تمیز: وب‌سرور، زمان‌بند و سشن HTTP بات
        if web_runner is not None:
            await web_runner.cleanup()
        try:
            from app.scheduler import scheduler
            if scheduler.running:
                scheduler.shutdown(wait=False)
        except Exception:
            log.exception("Scheduler shutdown failed")
        await bot.session.close()
        log.info("Bot shut down cleanly.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        log.info("Bot stopped.")
