# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""حالت‌های FSM"""
from aiogram.fsm.state import State, StatesGroup


class ChargeStates(StatesGroup):
    amount = State()
    method = State()
    receipt = State()


class GiftStates(StatesGroup):
    """هدیه‌دادن موجودی کیف‌پول به کاربر دیگر."""
    target = State()   # آیدی عددی یا یوزرنیم گیرنده
    amount = State()    # مبلغ هدیه (تومان)
    confirm = State()   # تأیید نهایی قبل از انتقال


class BuyStates(StatesGroup):
    discount = State()
    custom_name = State()
    # حالت فروش حجمی
    volume_gb = State()       # دریافت تعداد گیگ از کاربر
    volume_name = State()     # دریافت نام سرویس برای سرویس حجمی


class SupportStates(StatesGroup):
    message = State()


class ServiceStates(StatesGroup):
    renew_discount = State()
    upgrade_discount = State()


class AdminStates(StatesGroup):
    broadcast = State()
    broadcast_schedule = State()
    wiz_panel = State()
    set_clean_ips = State()   # دریافت لیست آی‌پی‌های تمیز یک پنل
    wiz_plan = State()
    wiz_discount = State()
    find_user = State()
    search_service = State()    # جستجوی سرویس بر اساس remark یا یوزرنیم
    set_rate = State()
    edit_text = State()
    ticket_reply = State()
    set_biz = State()
    adjust_balance = State()
    adjust_balance_confirm = State()  # تأیید نهایی تغییر موجودی (ضد دابل‌کلیک/اشتباه)
    restore_wait = State()
    broadcast_confirm = State()  # تأیید پیام همگانی پس از پیش‌نمایش
    # مدیریت ادمین‌ها (بخش F)
    manage_admin_id = State()   # دریافت آیدی ادمین جدید
    # همگام‌سازی کلاینت‌های قدیمی پنل (بخش G)
    sync_assign_user = State()  # دریافت آیدی/یوزرنیم برای تخصیص کلاینت یتیم
    set_premium_emoji = State()  # دریافت ایموجی پریمیوم برای یکی از اسلات‌های premium_emoji
    # بک‌آپ‌های شخصی ساب (بخش H)
    backup_add_url = State()    # دریافت «نام | لینک ساب» برای بک‌آپ نوع URL
    backup_add_raw = State()    # دریافت متن خام کانفیگ‌ها برای بک‌آپ نوع raw (بعد از گرفتن نام)
    backup_add_raw_name = State()  # دریافت نام بک‌آپ نوع raw، قبل از متن کانفیگ‌ها
