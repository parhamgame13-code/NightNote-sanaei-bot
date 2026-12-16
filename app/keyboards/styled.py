# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""لایه‌ی سازگار برای رنگ‌بندی و آیکن-اموجی دکمه‌ها (فیلدهای style و
icon_custom_emoji_id در Bot API 9.4).

فیلد `style` با مقادیر primary (آبی) / success (سبز) / danger (قرمز) و فیلد
`icon_custom_emoji_id` (نمایش یک ایموجی پریمیوم قبل از متن دکمه) هر دو از
Bot API 9.4 (فوریه ۲۰۲۶) اضافه شده و در aiogram از نسخه‌ی 3.25.0 به بعد
پشتیبانی می‌شوند.

این ماژول دو سازنده‌ی امن می‌دهد:
  - ikb(...)  → InlineKeyboardButton با style و تشخیص خودکار ایموجی پریمیوم
  - kbtn(...) → KeyboardButton با style و تشخیص خودکار ایموجی پریمیوم

تشخیص ایموجی کاملاً خودکار است: هر متنی که به ikb/kbtn داده شود (چه هاردکد
در کد، چه از پنل «ویرایش متن‌ها») با app.utils.premium_emoji.render_button_emoji
بررسی می‌شود — اگر یکی از ایموجی‌های ثبت‌شده در آن باشد و سوییچ پریمیوم روشن
باشد، آن کاراکتر از متن حذف و آیکن پریمیومش روی خودِ دکمه ست می‌شود؛ در غیر
این صورت متن دقیقاً همان‌طور که داده شده (با همان ایموجی یونیکد) می‌ماند.
یعنی همیشه دقیقاً یکی از این دو حالت دیده می‌شود، نه هردو با هم — و بدون
نیاز به این‌که هر جای کد صریحاً چیزی درباره‌ی پریمیوم بداند.

اگر نسخه‌ی نصب‌شده‌ی aiogram فیلدهای style/icon_custom_emoji_id را نداشته
باشد، بی‌سر‌و‌صدا حذف می‌شوند تا دکمه بدون آن‌ها ساخته شود (به‌جای خطا یا
ارسال فیلد ناشناخته به تلگرام).
"""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, KeyboardButton

from app.utils.premium_emoji import render_button_emoji

# مقادیر مجاز style
PRIMARY = "primary"
SUCCESS = "success"
DANGER = "danger"

# آیا نسخه‌ی نصب‌شده‌ی aiogram فیلدهای style / icon_custom_emoji_id را پشتیبانی می‌کند؟
_INLINE_SUPPORTS_STYLE = "style" in getattr(InlineKeyboardButton, "model_fields", {})
_REPLY_SUPPORTS_STYLE = "style" in getattr(KeyboardButton, "model_fields", {})
_INLINE_SUPPORTS_EMOJI_ICON = "icon_custom_emoji_id" in getattr(InlineKeyboardButton, "model_fields", {})
_REPLY_SUPPORTS_EMOJI_ICON = "icon_custom_emoji_id" in getattr(KeyboardButton, "model_fields", {})


def style_supported() -> bool:
    """آیا رنگ‌بندی دکمه روی این نسخه‌ی aiogram فعال است؟ (برای لاگ/تشخیص)."""
    return _INLINE_SUPPORTS_STYLE or _REPLY_SUPPORTS_STYLE


def emoji_icon_supported() -> bool:
    """آیا آیکن-اموجی پریمیوم روی دکمه در این نسخه‌ی aiogram فعال است؟"""
    return _INLINE_SUPPORTS_EMOJI_ICON or _REPLY_SUPPORTS_EMOJI_ICON


def ikb(text: str, *, style: str | None = None, **kwargs) -> InlineKeyboardButton:
    """ساخت دکمه‌ی شیشه‌ای با style و تشخیص خودکار ایموجی پریمیوم.

    سایر پارامترها (callback_data, url, web_app, ...) مثل InlineKeyboardButton عادی.
    """
    if style and _INLINE_SUPPORTS_STYLE:
        kwargs["style"] = style
    clean_text, emoji_id = render_button_emoji(text)
    if emoji_id and _INLINE_SUPPORTS_EMOJI_ICON:
        kwargs["icon_custom_emoji_id"] = emoji_id
        text = clean_text
    return InlineKeyboardButton(text=text, **kwargs)


def kbtn(text: str, *, style: str | None = None, **kwargs) -> KeyboardButton:
    """ساخت دکمه‌ی reply (پایین صفحه) با style و تشخیص خودکار ایموجی پریمیوم."""
    if style and _REPLY_SUPPORTS_STYLE:
        kwargs["style"] = style
    clean_text, emoji_id = render_button_emoji(text)
    if emoji_id and _REPLY_SUPPORTS_EMOJI_ICON:
        kwargs["icon_custom_emoji_id"] = emoji_id
        text = clean_text
    return KeyboardButton(text=text, **kwargs)
