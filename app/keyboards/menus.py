# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""کیبوردهای ربات (منوی شیشه‌ای Inline) — با رنگ‌بندی style (Bot API 9.4).

منطق رنگ‌بندی:
  • success (سبز) → فقط عمل اصلی/مثبت هر صفحه
  • danger (قرمز) → فقط لغو/حذف/خروج
  • primary (آبی) → پیمایش، اطلاعات و گزینه‌های خنثی
"""
from __future__ import annotations

import hashlib

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.keyboards.styled import DANGER, PRIMARY, SUCCESS, ikb
from app.utils.i18n import t


def _home_btn(lang: str) -> InlineKeyboardButton:
    """دکمه‌ی «منوی اصلی» — در انتهای بیشتر کیبوردها تکرار می‌شد، حالا یک‌جا تعریف شده."""
    return ikb("🏠 منوی اصلی" if lang == "fa" else "🏠 Main Menu",
               style=PRIMARY, callback_data="menu:home")


def main_menu_kb(lang: str, is_admin: bool = False,
                 trial_enabled: bool = False) -> InlineKeyboardMarkup:
    """منوی اصلی مشتری‌محور: خرید تمام‌عرض و برجسته، بقیه در ردیف‌های دوتایی."""
    fa = lang == "fa"
    rows = [
        [ikb("🛒 خرید اشتراک" if fa else "🛒 Buy Subscription",
             style=SUCCESS, callback_data="menu:buy")],
        [
            ikb("📦 سرویس‌های من" if fa else "📦 My Services",
                style=PRIMARY, callback_data="menu:services"),
            ikb("💰 کیف پول" if fa else "💰 Wallet",
                style=PRIMARY, callback_data="menu:wallet"),
        ],
    ]
    if trial_enabled:
        rows.append([ikb("🎁 تست رایگان" if fa else "🎁 Free Trial",
                         style=SUCCESS, callback_data="menu:trial")])
    rows += [
        [
            ikb("🎁 دعوت دوستان" if fa else "🎁 Invite Friends",
                style=PRIMARY, callback_data="menu:referral"),
            ikb("💬 پشتیبانی" if fa else "💬 Support",
                style=PRIMARY, callback_data="menu:support"),
        ],
        [
            ikb("📚 آموزش اتصال" if fa else "📚 Setup Guide",
                style=PRIMARY, callback_data="menu:tutorial"),
            ikb("🌙 چرا NightNote؟" if fa else "🌙 Why NightNote?",
                style=PRIMARY, callback_data="menu:why"),
        ],
        [
            ikb("💎 تعرفه‌ها" if fa else "💎 Pricing",
                style=PRIMARY, callback_data="menu:tariffs"),
            ikb("🌐 زبان" if fa else "🌐 Language",
                style=PRIMARY, callback_data="menu:lang"),
        ],
    ]
    if is_admin:
        rows.append([ikb("⚙️ پنل مدیریت" if fa else "⚙️ Admin Panel",
                         style=PRIMARY, callback_data="menu:admin")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_to_menu_kb(lang: str) -> InlineKeyboardMarkup:
    """دکمه‌ی بازگشت به منوی اصلی."""
    return InlineKeyboardMarkup(inline_keyboard=[[_home_btn(lang)]])


def admin_nav_kb(back_callback: str = "adm:back",
                 back_label: str = "🔙 پنل مدیریت") -> InlineKeyboardMarkup:
    """ناوبری پایانی پیام‌های ادمین: برگشت به بخش + منوی اصلی.

    هیچ پیام تأیید/خطای ادمین نباید بن‌بست باشد و ادمین را مجبور به
    /start زدن کند."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        ikb(back_label, style=PRIMARY, callback_data=back_callback),
        _home_btn("fa"),
    ]])


def admin_cancel_nav_kb() -> InlineKeyboardMarkup:
    """لغو + پنل مدیریت + منوی اصلی، برای مراحل منتظر ورودی ادمین."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb("❌ انصراف", style=DANGER, callback_data="state:cancel")],
        [ikb("🔙 پنل مدیریت", style=PRIMARY, callback_data="adm:back"),
         _home_btn("fa")],
    ])


def cancel_home_kb(lang: str) -> InlineKeyboardMarkup:
    """لغو + منوی اصلی، برای پیام‌هایی که منتظر ورودی کاربرند."""
    return InlineKeyboardMarkup(inline_keyboard=[[
        ikb("❌ لغو" if lang == "fa" else "❌ Cancel",
            style=DANGER, callback_data="state:cancel"),
        _home_btn(lang),
    ]])


def wallet_page_kb(lang: str) -> InlineKeyboardMarkup:
    purchase_label = "🛒 تاریخچه خرید" if lang == "fa" else "🛒 Purchase History"
    gift_label = "🎁 هدیه به دوست" if lang == "fa" else "🎁 Gift to Friend"
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb(t("btn_charge", lang), style=SUCCESS, callback_data="wallet:charge"),
         ikb(gift_label, style=PRIMARY, callback_data="wallet:gift")],
        [ikb(t("btn_tx_history", lang), style=PRIMARY, callback_data="wallet:history")],
        [ikb(purchase_label, style=PRIMARY, callback_data="wallet:purchases")],
        [_home_btn(lang)],
    ])


def category_callback_data(category: str) -> str:
    """callback_data دسته‌بندی با سقف ۶۴ بایتی تلگرام.

    نام دسته‌ی فارسی بلند در UTF-8 از ۶۴ بایت رد می‌شود و تلگرام کل کیبورد
    را رد می‌کند؛ برای آن‌ها به‌جای خود نام، هش کوتاهش می‌رود
    (cat:#<hash>) و هندلر با resolve_category_callback نام را از روی لیست
    دسته‌های موجود پیدا می‌کند. نام‌های کوتاه مثل قبل cat:<نام> می‌مانند
    تا کیبوردهای قدیمی هم کار کنند.
    """
    raw = f"cat:{category}"
    if len(raw.encode("utf-8")) <= 64 and ":" not in category \
            and not category.startswith("#"):
        return raw
    digest = hashlib.sha256(category.encode("utf-8")).hexdigest()[:16]
    return f"cat:#{digest}"


def resolve_category_callback(data: str, categories: list[str]) -> str | None:
    """برگرداندن نام دسته از callback_data ساخته‌شده با category_callback_data.
    برای فرم قدیمی cat:<نام> خود نام برمی‌گردد؛ برای فرم هشی، دسته‌ای از
    لیست که هشش یکی است. پیدا نشد = None."""
    if not data or not data.startswith("cat:"):
        return None
    value = data.split(":", 1)[1]
    if value.startswith("#"):
        for cat in categories:
            digest = hashlib.sha256(cat.encode("utf-8")).hexdigest()[:16]
            if digest == value[1:]:
                return cat
        return None
    return value or None


def categories_kb(categories: list[str], lang: str) -> InlineKeyboardMarkup:
    rows = [[ikb(c, style=PRIMARY, callback_data=category_callback_data(c))]
            for c in categories]
    rows.append([_home_btn(lang)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def best_value_plan_id(plans):
    """بهترین ارزش خرید: کمترین قیمت هر گیگ (پلن نامحدود: کمترین قیمت هر روز)."""
    best, best_score = None, None
    for p in plans:
        if not p.price or p.price <= 0:
            continue
        if p.gb:
            score = p.price / p.gb
        elif p.days:
            score = p.price / p.days
        else:
            continue
        if best_score is None or score < best_score:
            best, best_score = p.id, score
    return best if len(plans) > 1 else None


def plans_kb(plans, lang: str) -> InlineKeyboardMarkup:
    rows = []
    best_id = best_value_plan_id(plans)
    for p in plans:
        gb_str = f"{p.gb} GB" if p.gb else "∞"
        days_str = (f"{p.days} روز" if lang == "fa" else f"{p.days}d") if p.days else "∞"
        label = f"{p.title}  •  {gb_str}  •  {days_str}  •  {int(p.price):,}ت"
        if p.gb and p.price:
            label += f"  •  گیگی {int(round(p.price / p.gb)):,}ت" if lang == "fa" else f"  •  {int(round(p.price / p.gb)):,}/GB"
        if p.id == best_id:
            label = ("⭐ پیشنهاد ما • " if lang == "fa" else "⭐ Best value • ") + label
        rows.append([ikb(label, style=SUCCESS if p.id == best_id else PRIMARY,
                         callback_data=f"plan:{p.id}")])
    rows.append([ikb(t("back", lang), style=DANGER, callback_data="buy:back")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def confirm_buy_kb(plan_id: int, lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb(t("confirm_buy", lang), style=SUCCESS, callback_data=f"buyconfirm:{plan_id}")],
        [ikb(t("cancel", lang), style=DANGER, callback_data="buy:back")],
    ])


def custom_name_kb(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb(t("skip_custom_name", lang), style=PRIMARY, callback_data="name:skip")],
        [ikb(t("cancel", lang), style=DANGER, callback_data="state:cancel")],
    ])


def service_actions_kb(service_id: int, lang: str,
                       is_trial: bool = False,
                       auto_renew: bool = False) -> InlineKeyboardMarkup:
    refresh_btn = ikb(
        "🔄 بروزرسانی وضعیت" if lang == "fa" else "🔄 Refresh",
        style=PRIMARY, callback_data=f"svc_refresh:{service_id}",
    )
    home_btn = _home_btn(lang)
    if is_trial:
        return InlineKeyboardMarkup(inline_keyboard=[
            [ikb(t("btn_config", lang), style=SUCCESS,
                 callback_data=f"svc_cfg:{service_id}")],
            [refresh_btn],
            [home_btn],
        ])
    ar_label = (
        ("♻️ تمدید خودکار: ✅ فعال" if auto_renew else "♻️ تمدید خودکار: ❌ غیرفعال")
        if lang == "fa" else
        (f"♻️ Auto-Renew: {'✅ ON' if auto_renew else '❌ OFF'}")
    )
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            ikb(t("btn_config", lang), style=SUCCESS, callback_data=f"svc_cfg:{service_id}"),
            ikb(t("btn_renew", lang), style=PRIMARY, callback_data=f"svc_renew:{service_id}"),
        ],
        [ikb(t("btn_upgrade", lang), style=PRIMARY, callback_data=f"svc_upgrade:{service_id}")],
        [ikb(ar_label, style=PRIMARY, callback_data=f"svc_autorenew:{service_id}")],
        [refresh_btn],
        [home_btn],
    ])


def services_list_kb(services: list, lang: str) -> InlineKeyboardMarkup:
    """یک ردیف دکمه به‌ازای هر سرویس (لیست فشرده، به‌جای ارسال پیام جدا برای هرکدام).
    زدن هر دکمه، همین پیام را با کارت کامل همان سرویس جایگزین می‌کند (ادیت درجا)."""
    rows = []
    for svc in services:
        is_trial = bool(getattr(svc, "is_trial", False))
        base = "🎁 " if is_trial else "📦 "
        status = getattr(svc, "status", "active")
        if status == "expired":
            prefix = "⏰ "
        elif status == "disabled":
            prefix = "🟠 "
        else:
            prefix = base
        label = f"{prefix}{svc.remark}"
        rows.append([ikb(label, style=PRIMARY, callback_data=f"svc_detail:{svc.id}")])
    rows.append([_home_btn(lang)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def config_picker_kb(service_id: int, lang: str, items: list) -> InlineKeyboardMarkup:
    """دکمه‌های انتخاب کانفیگ. items: لیستی از (label, index) — index همان جایگاه
    کانفیگ در لیست کامل (اصلی‌ها + نسخه‌های کلین‌آی‌پی) است."""
    rows = []
    row = []
    for label, idx in items:
        style = SUCCESS if idx == 0 else PRIMARY
        row.append(ikb(label, style=style, callback_data=f"svc_cfgpick:{service_id}:{idx}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([
        ikb("🔙 سرویس" if lang == "fa" else "🔙 Service",
            style=PRIMARY, callback_data=f"svc_detail:{service_id}"),
        _home_btn(lang),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def cancel_only_kb(lang: str) -> InlineKeyboardMarkup:
    """یک دکمه‌ی «❌ لغو» برای زیر پیام‌هایی که منتظر ورودی متنی کاربرند
    (state:cancel در app/handlers/start.py هندل می‌شود)."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb("❌ لغو" if lang == "fa" else "❌ Cancel", style=DANGER, callback_data="state:cancel")],
    ])


def delivery_kb(service_id: int, lang: str) -> InlineKeyboardMarkup:
    """کیبورد زیر پیام تحویل سرویس (خرید موفق / تست رایگان): به‌جای ارسال خودکار
    کانفیگ خام در پیام جدا، کاربر با همین دکمه خودش درخواستش می‌کند."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb(t("btn_config", lang), style=SUCCESS, callback_data=f"svc_cfg:{service_id}")],
        [ikb("🎁 دعوت دوست، هدیه بگیر" if lang == "fa" else "🎁 Invite a friend, get a gift",
             style=PRIMARY, callback_data="menu:referral")],
        [_home_btn(lang)],
    ])


def charge_methods_kb(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb(t("pay_card", lang), style=SUCCESS, callback_data="pay:card")],
        [ikb("🪙 Gram (تأیید خودکار)", style=PRIMARY, callback_data="pay:ton")],
        [ikb("💎 Telegram Stars", style=PRIMARY, callback_data="pay:stars")],
        [_home_btn(lang)],
    ])


def lang_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb("🇮🇷 فارسی", style=PRIMARY, callback_data="setlang:fa")],
        [ikb("🇬🇧 English", style=PRIMARY, callback_data="setlang:en")],
        [_home_btn("fa")],
    ])


def force_join_kb(channels, lang: str) -> InlineKeyboardMarkup:
    if isinstance(channels, str):
        channels = [channels]
    rows = [[ikb("📢 @" + ch, style=PRIMARY, url=f"https://t.me/{ch}")]
            for ch in channels if ch]
    rows.append([ikb(t("joined_check", lang), style=SUCCESS, callback_data="checkjoin")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


# ============ زیرمجموعه‌گیری (رفرال) ============
def referral_menu_kb(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb(t("ref_my_link", lang), style=PRIMARY, callback_data="ref:link")],
        [ikb(t("ref_stats", lang), style=PRIMARY, callback_data="ref:stats")],
        [ikb(t("ref_freegb", lang), style=SUCCESS, callback_data="ref:freegb")],
        [ikb(t("ref_rules", lang), style=PRIMARY, callback_data="ref:rules")],
        [_home_btn(lang)],
    ])


def referral_back_kb(lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb(t("ref_back", lang), style=PRIMARY, callback_data="ref:menu")],
        [_home_btn(lang)],
    ])


# ============ فروش حجمی (بخش C+D) ============
def vol_locations_kb(panels: list[tuple], lang: str) -> InlineKeyboardMarkup:
    rows = []
    for pid, name, price, min_gb in panels:
        price_str = f"{int(price):,}" if price else "—"
        label = f"🌍 {name}  ·  💰 {price_str} ت/گیگ  ·  📦 حداقل {min_gb} گیگ"
        rows.append([ikb(label, style=PRIMARY, callback_data=f"vol:panel:{pid}")])
    rows.append([ikb(t("cancel", lang), style=DANGER, callback_data="state:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def vol_confirm_kb(panel_id: int, lang: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [ikb(t("confirm_buy", lang), style=SUCCESS, callback_data=f"vol:confirm:{panel_id}")],
        [ikb(t("cancel", lang), style=DANGER, callback_data="state:cancel")],
    ])


# ============ پنل مدیریت ============
def admin_menu_kb(lang: str, role: str = "owner") -> InlineKeyboardMarkup:
    is_manager = role in ("owner", "full")
    rows = []

    if is_manager:
        rows.append([
            ikb("📊 آمار", style=PRIMARY, callback_data="adm:stats"),
            ikb("💳 فیش‌ها", style=SUCCESS, callback_data="adm:receipts"),
        ])
    else:
        rows.append([ikb("📊 آمار", style=PRIMARY, callback_data="adm:stats")])

    rows.append([
        ikb("👤 کاربران", style=PRIMARY, callback_data="adm:users"),
        ikb("🔍 جستجوی سرویس", style=PRIMARY, callback_data="adm:search_service"),
    ])

    if is_manager:
        rows.append([
            ikb("🎫 تیکت‌ها", style=PRIMARY, callback_data="adm:tickets"),
            ikb("📣 همگانی", style=PRIMARY, callback_data="adm:broadcast"),
        ])
    else:
        rows.append([ikb("🎫 تیکت‌ها", style=PRIMARY, callback_data="adm:tickets")])

    if is_manager:
        rows.append([
            ikb("🖥 پنل‌ها", style=PRIMARY, callback_data="adm:panels"),
            ikb("📦 پلن‌ها", style=PRIMARY, callback_data="adm:plans"),
        ])
        rows.append([
            ikb("🎟 تخفیف‌ها", style=PRIMARY, callback_data="adm:discounts"),
            ikb("📝 متن‌ها", style=PRIMARY, callback_data="adm:texts"),
        ])
        rows.append([ikb("⚙️ تنظیمات", style=PRIMARY, callback_data="adm:settings")])
        rows.append([
            ikb("💾 بکاپ", style=PRIMARY, callback_data="adm:backup"),
            ikb("♻️ بازیابی", style=DANGER, callback_data="adm:restore"),
        ])
        rows.append([ikb("🎒 بک‌آپ‌های ساب", style=PRIMARY, callback_data="adm:subbackups")])

    if role == "owner":
        rows.append([ikb("👥 ادمین‌ها", style=PRIMARY, callback_data="adm:admins")])

    rows.append([ikb("🏠 منوی اصلی", style=PRIMARY, callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)
