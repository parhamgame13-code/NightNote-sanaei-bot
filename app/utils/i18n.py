# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""مترجم چندزبانه (فارسی/انگلیسی) + امکان override از دیتابیس"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Dict

from app.config import settings

_LOCALE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "locales")


@lru_cache
def _load(lang: str) -> Dict[str, str]:
    path = os.path.join(_LOCALE_DIR, f"{lang}.json")
    if not os.path.exists(path):
        path = os.path.join(_LOCALE_DIR, f"{settings.DEFAULT_LANG}.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def t(key: str, lang: str | None = None, **kwargs) -> str:
    """متن خام (بدون هیچ پردازش ایموجی پریمیوم) را برمی‌گرداند.

    جایگزینی ایموجی پریمیوم عمداً اینجا انجام نمی‌شود؛ چون همین رشته هم برای
    متن پیام‌ها و هم برای برچسب دکمه‌ها استفاده می‌شود و این دو نیاز به
    پردازش متفاوت دارند (پیام‌ها تگ HTML می‌گیرند، دکمه‌ها نه). پیام‌ها را
    app.middlewares.premium_emoji_request.PremiumEmojiRequestMiddleware درست
    قبل از ارسال به تلگرام پردازش می‌کند، و دکمه‌ها را
    app.keyboards.styled.ikb/kbtn — هر دو از همان app.utils.premium_emoji
    استفاده می‌کنند، فقط هرکدام روی خروجی نهایی خودشان.
    """
    lang = lang or settings.DEFAULT_LANG
    # اول از دیتابیس (متن‌های قابل ویرایش) بخوان
    try:
        from app.database.db import get_session
        from app.database.models import BotText
        with get_session() as s:
            row = s.query(BotText).filter_by(key=key, lang=lang).first()
            if row and row.value:
                return row.value.format(**kwargs) if kwargs else row.value
    except Exception:
        pass
    data = _load(lang)
    text = data.get(key, key)
    try:
        return text.format(**kwargs) if kwargs else text
    except (KeyError, IndexError):
        return text


def list_keys() -> list[str]:
    """لیست تمام کلیدهای متن قابل‌ویرایش ربات (برای نمایش در پنل مدیریت)."""
    return sorted(_load(settings.DEFAULT_LANG).keys())


# برچسب فارسی هر کلید برای نمایش خوانا در پنل «ویرایش متن‌ها»
KEY_LABELS_FA: Dict[str, str] = {
    "admin_panel": "پنل مدیریت",
    "ask_custom_name": "درخواست نام دلخواه سرویس",
    "back": "دکمه بازگشت",
    "banned": "پیام کاربر مسدودشده",
    "btn_config": "دکمه دریافت کانفیگ",
    "btn_renew": "دکمه تمدید سرویس",
    "btn_upgrade": "دکمه ارتقاء سرویس",
    "buy_success": "پیام خرید موفق",
    "cancel": "دکمه انصراف",
    "card_info": "اطلاعات کارت‌به‌کارت",
    "charge_methods": "روش‌های شارژ حساب",
    "charge_prompt": "راهنمای شارژ حساب",
    "choose_category": "انتخاب دسته‌بندی",
    "choose_plan": "انتخاب پلن",
    "confirm_buy": "دکمه تأیید خرید",
    "crypto_info": "اطلاعات پرداخت ارز دیجیتال",
    "custom_name_invalid": "خطای نام نامعتبر",
    "days_unit": "واحد روز",
    "discount_applied": "پیام اعمال کد تخفیف",
    "discount_invalid": "پیام کد تخفیف نامعتبر",
    "discount_prompt": "درخواست کد تخفیف",
    "force_join": "پیام عضویت اجباری",
    "gb_unit": "واحد گیگابایت",
    "insufficient_balance": "پیام موجودی ناکافی",
    "joined_check": "دکمه بررسی عضویت",
    "lang_set": "پیام تغییر زبان",
    "menu_admin": "منو: پنل مدیریت",
    "menu_buy": "منو: خرید سرویس",
    "menu_charge": "منو: شارژ حساب",
    "menu_free_trial": "منو: تست رایگان",
    "menu_lang": "منو: زبان",
    "menu_my_services": "منو: سرویس‌های من",
    "menu_referral": "منو: زیرمجموعه‌گیری",
    "menu_support": "منو: پشتیبانی",
    "menu_tutorial": "منو: آموزش",
    "menu_wallet": "منو: کیف پول",
    "no_services": "پیام نبود سرویس",
    "not_joined": "پیام عدم عضویت",
    "notify_expiry": "اعلان انقضای سرویس",
    "notify_traffic": "اعلان اتمام حجم",
    "operation_cancelled": "پیام لغو عملیات",
    "pay_card": "دکمه پرداخت کارتی",
    "pay_crypto": "دکمه پرداخت ارزی",
    "plan_card": "کارت نمایش پلن",
    "receipt_received": "پیام دریافت فیش",
    "referral_info": "متن زیرمجموعه‌گیری",
    "service_card": "کارت نمایش سرویس",
    "skip_custom_name": "دکمه رد کردن نام دلخواه",
    "start": "پیام خوش‌آمدگویی (شروع)",
    "support_prompt": "راهنمای پشتیبانی",
    "ticket_created": "پیام ثبت تیکت",
    "trial_disabled": "پیام غیرفعال بودن تست رایگان",
    "trial_limit": "پیام اتمام سقف تست رایگان",
    "trial_success": "پیام موفقیت تست رایگان",
    "tutorial": "متن راهنما / آموزش",
    "unlimited": "واژه «نامحدود»",
    "wallet_info": "متن کیف پول",
}


def key_label(key: str) -> str:
    """برچسب فارسی خوانا برای یک کلید متن؛ اگر تعریف نشده باشد، خود کلید برمی‌گردد."""
    return KEY_LABELS_FA.get(key, key)
