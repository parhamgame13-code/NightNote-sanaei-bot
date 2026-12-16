# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""مدیریت کیف پول، تراکنش‌ها و کمیسیون رفرال"""
from __future__ import annotations

import math
from typing import Optional

from app.database.db import get_session, get_setting
from app.database.models import Transaction, User


def is_valid_positive_amount(amount) -> bool:
    """مبلغ پولی معتبر: عدد متناهی و strictly مثبت.

    مبلغ صفر/منفی/NaN/بی‌نهایت در کسر، شارژ و هدیه رد می‌شود؛ مخصوصاً
    deduct(منفی) که قبلاً عملاً پول چاپ می‌کرد (balance - (-x)).
    """
    try:
        value = float(amount)
    except (TypeError, ValueError):
        return False
    return math.isfinite(value) and value > 0


def _round_gb(gb: float) -> float:
    """گیگ رایگان با دقت ۳ رقم اعشار (جلوگیری از خطای شناور و خرده‌مانده‌ی ابدی)."""
    return round(float(gb), 3)

# درصد کمیسیون رفرال (قابل تنظیم از تنظیمات)
DEFAULT_REFERRAL_PERCENT = 45

# پاداش ثابت ثبت‌نام هر زیرمجموعه به تومان (قابل تنظیم از تنظیمات)
DEFAULT_REFERRAL_SIGNUP_BONUS = 10000


def get_balance(tg_id: int) -> float:
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        return u.balance if u else 0.0


# ============ گیگ رایگان (موجودی دیتایی، جدا از کیف پول ریالی) ============
def get_free_gb(tg_id: int) -> float:
    """موجودی گیگ رایگان کاربر (هرگز به پول تبدیل نمی‌شود)."""
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        return _round_gb(u.free_gb or 0.0) if u else 0.0


def add_free_gb(tg_id: int, gb: float, description: str = "") -> bool:
    """افزودن گیگ رایگان به حساب کاربر (مثلاً پاداش رفرال یا هدیه‌ی خوش‌آمد)."""
    if not is_valid_positive_amount(gb):
        return False
    gb = _round_gb(gb)
    if gb <= 0:
        return False
    from sqlalchemy import func, update

    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        if not u:
            return False
        # افزایش اتمیک تا پاداش‌های هم‌زمان روی هم نیفتند/گم نشوند
        res = s.execute(
            update(User)
            .where(User.id == u.id)
            .values(free_gb=func.coalesce(User.free_gb, 0.0) + gb)
        )
        if (res.rowcount or 0) == 0:
            return False
        # ثبت یک تراکنش اطلاعاتی (kind=free_gb) برای تاریخچه؛ amount=0 تا روی موجودی ریالی اثر نگذارد
        s.add(Transaction(user_id=u.id, amount=0, kind="free_gb",
                          status="approved", description=f"+{gb}GB {description}".strip()))
        return True


def consume_free_gb(tg_id: int, gb: float) -> float:
    """مصرف اتمیک گیگ رایگان تا سقف موجودی. مقدار واقعاً مصرف‌شده را برمی‌گرداند.

    مثلاً اگر کاربر ۳ گیگ رایگان دارد و gb=10 خواسته شود، ۳ مصرف و عدد ۳ برگردانده می‌شود.
    مقدار کسری هم دقیق مصرف می‌شود (۰٫۹ گیگ کامل کسر می‌شود و باقی نمی‌ماند تا
    در هر خرید دوباره تخفیف بدهد). کسر با UPDATE شرطی (free_gb >= used) انجام
    می‌شود تا دو خرید هم‌زمان یک موجودی را دوبار خرج نکنند.
    """
    if not is_valid_positive_amount(gb):
        return 0.0
    gb = _round_gb(gb)
    if gb <= 0:
        return 0.0
    from sqlalchemy import func, update

    for _attempt in range(5):
        with get_session() as s:
            u = s.query(User).filter_by(tg_id=tg_id).first()
            if not u:
                return 0.0
            avail = _round_gb(u.free_gb or 0.0)
            used = _round_gb(min(avail, gb))
            if used <= 0:
                return 0.0
            bal = func.coalesce(User.free_gb, 0.0)
            res = s.execute(
                update(User)
                .where(User.id == u.id, bal >= used)
                .values(free_gb=bal - used)
            )
            if (res.rowcount or 0) == 0:
                continue  # موجودی هم‌زمان عوض شده؛ با مقدار تازه دوباره تلاش کن
            s.add(Transaction(user_id=u.id, amount=0, kind="free_gb",
                              status="approved", description=f"-{used}GB مصرف در خرید"))
            return used
    return 0.0


def add_balance(tg_id: int, amount: float, kind: str = "wallet",
                description: str = "", status: str = "approved",
                receipt_file_id: str = "", ton_amount: float = 0.0,
                pay_code: str = "") -> int:
    """افزودن موجودی و ثبت تراکنش.

    مبلغ باید مثبت و متناهی باشد؛ تنها استثنا تنظیم دستی ادمین (kind="admin")
    است که کسر با عدد منفی هم مجاز است (فیچر موجود پنل مدیریت). مبلغ صفر،
    NaN و بی‌نهایت همیشه رد می‌شود (ValueError) تا تراکنش بی‌معنا/مخرب ثبت نشود.
    """
    try:
        amount = float(amount)
        ton_amount = float(ton_amount or 0.0)
    except (TypeError, ValueError):
        raise ValueError("مبلغ نامعتبر است")
    if not math.isfinite(amount) or amount == 0:
        raise ValueError("مبلغ نامعتبر است")
    if amount < 0 and kind != "admin":
        raise ValueError("مبلغ نامعتبر است")
    if not math.isfinite(ton_amount) or ton_amount < 0:
        raise ValueError("مبلغ نامعتبر است")
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        if not u:
            raise ValueError("کاربر یافت نشد")
        if status == "approved":
            u.balance = (u.balance or 0) + amount
        tx = Transaction(
            user_id=u.id, amount=amount, kind=kind,
            status=status, description=description,
            receipt_file_id=receipt_file_id,
            ton_amount=ton_amount, pay_code=pay_code,
        )
        s.add(tx)
        s.flush()
        return tx.id


def deduct(tg_id: int, amount: float, description: str = "purchase") -> bool:
    """کسر از کیف پول؛ اگر موجودی کافی نباشد False.

    کسر با یک UPDATE شرطی اتمیک (WHERE balance >= amount) انجام می‌شود تا در
    برابر race condition مقاوم باشد (سازگار با SQLite و Postgres).
    مبلغ صفر/منفی/NaN/بی‌نهایت رد می‌شود (False)؛ خرید رایگان (مثلاً کد
    تخفیف ۱۰۰٪) باید اصلاً deduct صدا نزند.
    """
    if not is_valid_positive_amount(amount):
        return False
    amount = float(amount)
    from sqlalchemy import func, update

    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        if not u:
            return False
        bal = func.coalesce(User.balance, 0)
        res = s.execute(
            update(User)
            .where(User.id == u.id, bal >= amount)
            .values(balance=bal - amount)
        )
        if (res.rowcount or 0) == 0:
            return False
        s.add(Transaction(user_id=u.id, amount=-amount,
                          kind="purchase", status="approved",
                          description=description))
        return True


def transfer_balance(from_tg_id: int, to_tg_id: int, amount: float,
                     note: str = "") -> tuple[bool, str]:
    """انتقال اتمیک موجودی بین دو کاربر (هدیه به دوست).

    برمی‌گرداند (موفق؟, پیام‌خطا_در_صورت_شکست). کسر از فرستنده با UPDATE
    شرطی (WHERE balance >= amount) انجام می‌شود تا race condition رخ ندهد.
    """
    from sqlalchemy import func, update

    if not is_valid_positive_amount(amount):
        return False, "مبلغ نامعتبر است"
    amount = float(amount)
    if from_tg_id == to_tg_id:
        return False, "نمی‌توانید به خودتان هدیه بدهید"

    with get_session() as s:
        sender = s.query(User).filter_by(tg_id=from_tg_id).first()
        receiver = s.query(User).filter_by(tg_id=to_tg_id).first()
        if not sender:
            return False, "کاربر فرستنده یافت نشد"
        if not receiver:
            return False, "گیرنده یافت نشد؛ باید حداقل یک‌بار /start را در ربات زده باشد"
        if receiver.is_banned:
            return False, "گیرنده مسدود است"

        bal = func.coalesce(User.balance, 0)
        res = s.execute(
            update(User)
            .where(User.id == sender.id, bal >= amount)
            .values(balance=bal - amount)
        )
        if (res.rowcount or 0) == 0:
            return False, "موجودی کافی نیست"

        s.execute(
            update(User)
            .where(User.id == receiver.id)
            .values(balance=func.coalesce(User.balance, 0) + amount)
        )
        s.add(Transaction(user_id=sender.id, amount=-amount, kind="gift_out",
                          status="approved",
                          description=f"هدیه به {to_tg_id} {note}".strip()))
        s.add(Transaction(user_id=receiver.id, amount=amount, kind="gift_in",
                          status="approved",
                          description=f"هدیه از {from_tg_id} {note}".strip()))
        return True, ""


def referral_percent() -> int:
    try:
        value = float(get_setting("referral_percent", str(DEFAULT_REFERRAL_PERCENT)))
    except Exception:
        return DEFAULT_REFERRAL_PERCENT
    if not math.isfinite(value):
        return DEFAULT_REFERRAL_PERCENT
    return max(0, min(100, int(value)))


def referral_signup_bonus() -> float:
    """مبلغ ثابت پاداش ثبت‌نام هر زیرمجموعه (تومان)."""
    try:
        value = float(get_setting("referral_signup_bonus",
                                  str(DEFAULT_REFERRAL_SIGNUP_BONUS)))
    except Exception:
        return DEFAULT_REFERRAL_SIGNUP_BONUS
    return value if math.isfinite(value) and value > 0 else 0.0


def pay_referral_signup_bonus(new_user_tg_id: int) -> Optional[int]:
    """واریز خودکار پاداش ثابت به معرّف هنگام ثبت‌نام یک زیرمجموعه جدید.

    این پاداش مستقل از کمیسیون درصدی خرید است و فقط یک‌بار، هنگام ثبت‌نام
    کاربر جدید با لینک دعوت، پرداخت می‌شود. خروجی: tg_id معرّف یا None.
    """
    bonus = referral_signup_bonus()
    if bonus <= 0:
        return None
    description = f"پاداش ثبت‌نام زیرمجموعه {new_user_tg_id}"
    with get_session() as s:
        new_user = s.query(User).filter_by(tg_id=new_user_tg_id).first()
        if not new_user or not new_user.referrer_id:
            return None
        if new_user.referrer_id == new_user_tg_id:
            return None  # خودرفرالی پاداش ندارد
        ref = s.query(User).filter_by(tg_id=new_user.referrer_id).first()
        if not ref:
            return None
        # فقط یک‌بار به‌ازای هر زیرمجموعه: اگر قبلاً برای همین کاربر پرداخت
        # شده، دوباره پرداخت نکن (صدا زدن تکراری/هم‌زمان نباید پول بسازد).
        already = (s.query(Transaction)
                   .filter_by(user_id=ref.id, kind="referral",
                              description=description)
                   .first())
        if already:
            return None
        ref.balance = (ref.balance or 0) + bonus
        ref.referral_earnings = (ref.referral_earnings or 0) + bonus
        s.add(Transaction(user_id=ref.id, amount=bonus,
                          kind="referral", status="approved",
                          description=description))
        return ref.tg_id


def pay_referral_commission(buyer_tg_id: int, purchase_amount: float) -> Optional[int]:
    """پرداخت کمیسیون به معرّف هنگام خرید زیرمجموعه"""
    pct = referral_percent()
    if pct <= 0 or not is_valid_positive_amount(purchase_amount):
        return None
    with get_session() as s:
        buyer = s.query(User).filter_by(tg_id=buyer_tg_id).first()
        if not buyer or not buyer.referrer_id:
            return None
        if buyer.referrer_id == buyer_tg_id:
            return None  # خودرفرالی کمیسیون ندارد
        ref = s.query(User).filter_by(tg_id=buyer.referrer_id).first()
        if not ref:
            return None
        commission = math.floor(float(purchase_amount) * pct / 100)
        if commission <= 0:
            return None
        ref.balance = (ref.balance or 0) + commission
        ref.referral_earnings = (ref.referral_earnings or 0) + commission
        s.add(Transaction(user_id=ref.id, amount=commission,
                          kind="referral", status="approved",
                          description=f"کمیسیون رفرال از {buyer_tg_id}"))
        return ref.tg_id


def approve_transaction(tx_id: int) -> Optional[dict]:
    """تایید فیش دستی و اعمال موجودی.

    ابتدا وضعیت تراکنش با یک UPDATE شرطی اتمیک (WHERE status='pending') به
    approved تغییر می‌کند؛ فقط در صورت موفقیت (rowcount>0) موجودی اعمال می‌شود
    تا از تأیید/واریز دوباره در شرایط هم‌زمانی جلوگیری شود.
    """
    from sqlalchemy import func, update

    with get_session() as s:
        tx = s.query(Transaction).filter_by(id=tx_id).first()
        # تراکنش با مبلغ نامعتبر (صفر/منفی/NaN) هرگز تأیید و شارژ نمی‌شود.
        if not tx or tx.status != "pending" or not is_valid_positive_amount(tx.amount):
            return None
        res = s.execute(
            update(Transaction)
            .where(Transaction.id == tx_id, Transaction.status == "pending")
            .values(status="approved")
        )
        if (res.rowcount or 0) == 0:
            return None
        u = s.query(User).filter_by(id=tx.user_id).first()
        if not u:
            return None
        s.execute(
            update(User)
            .where(User.id == u.id)
            .values(balance=func.coalesce(User.balance, 0) + float(tx.amount))
        )
        return {"tg_id": u.tg_id, "amount": tx.amount}


def reject_transaction(tx_id: int) -> Optional[dict]:
    with get_session() as s:
        tx = s.query(Transaction).filter_by(id=tx_id).first()
        if not tx or tx.status != "pending":
            return None
        tx.status = "rejected"
        u = s.query(User).filter_by(id=tx.user_id).first()
        return {"tg_id": u.tg_id, "amount": tx.amount}
