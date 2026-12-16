# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""تجمیع و ثبت همه روترها"""
from aiogram import Dispatcher

from app.handlers import (admin, buy, misc, payments, referral, services,
                          start, wallet)


def register_all(dp: Dispatcher) -> None:
    dp.include_router(start.router)
    dp.include_router(buy.router)
    dp.include_router(wallet.router)
    dp.include_router(payments.router)
    dp.include_router(services.router)
    dp.include_router(referral.router)
    dp.include_router(misc.router)
    dp.include_router(admin.router)
