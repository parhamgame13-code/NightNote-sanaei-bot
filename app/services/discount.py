# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""اعتبارسنجی و اعمال کد تخفیف در مسیر خرید/تمدید/ارتقا."""
from __future__ import annotations

import datetime as dt
import math
from typing import Optional

from sqlalchemy import func

from app.database.db import get_session
from app.database.models import DiscountCode


def clamp_percent(percent) -> int:
    """درصد تخفیف را به بازه‌ی امن ۰ تا ۱۰۰ محدود می‌کند (مقادیر خراب/NaN = ۰)."""
    try:
        value = float(percent or 0)
    except (TypeError, ValueError):
        return 0
    if not math.isfinite(value):
        return 0
    return max(0, min(100, int(value)))


def _usable_dict(dc, now: dt.datetime) -> Optional[dict]:
    if not dc or not dc.is_active:
        return None
    if dc.max_uses and (dc.used or 0) >= dc.max_uses:
        return None
    if dc.expire_at:
        exp = dc.expire_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=dt.timezone.utc)
        if exp < now:
            return None
    return {"id": dc.id, "code": dc.code, "percent": clamp_percent(dc.percent)}


def validate(code: str) -> Optional[dict]:
    """اگر کد معتبر و قابل‌استفاده باشد، {id, code, percent} برمی‌گرداند؛ وگرنه None.

    تطابق دقیق و بدون حساسیت به بزرگی/کوچکی حروف است؛ کاراکترهای wildcard
    مثل «%» و «_» هرگز به‌عنوان الگو تفسیر نمی‌شوند (قبلاً ilike بود و
    فرستادن «%» اولین کد موجود، حتی کد خصوصی، را برمی‌گرداند).
    """
    code = (code or "").strip()
    if not code:
        return None
    now = dt.datetime.now(dt.timezone.utc)
    with get_session() as s:
        dc = (s.query(DiscountCode)
              .filter(func.lower(DiscountCode.code) == code.lower())
              .first())
        return _usable_dict(dc, now)


def get_valid_by_id(code_id: int) -> Optional[dict]:
    """بازخوانی تازه‌ی کد با آی‌دی در لحظه‌ی نهایی‌سازی خرید.

    درصد ذخیره‌شده در FSM ممکن است قدیمی باشد (ادمین درصد را عوض کرده یا کد
    غیرفعال/منقضی شده)؛ همیشه مقدار فعلی دیتابیس ملاک است.
    """
    try:
        code_id = int(code_id)
    except (TypeError, ValueError):
        return None
    now = dt.datetime.now(dt.timezone.utc)
    with get_session() as s:
        dc = s.query(DiscountCode).filter_by(id=code_id).first()
        return _usable_dict(dc, now)


def apply_price(price: float, percent: int) -> int:
    """قیمت پس از اعمال درصد تخفیف (به بالا گرد می‌شود تا کمتر از حق پرداخت نشود)."""
    try:
        price = float(price)
    except (TypeError, ValueError):
        raise ValueError("قیمت نامعتبر است")
    if not math.isfinite(price) or price < 0:
        raise ValueError("قیمت نامعتبر است")
    percent = clamp_percent(percent)
    return int(math.ceil(price * (100 - percent) / 100))


def try_consume(code_id: int) -> bool:
    """رزرو اتمیک یک واحد مصرف از کد تخفیف.

    داخل یک تراکنش DB دوباره is_active، expire_at و used<max_uses را بررسی
    می‌کند و اگر هنوز مجاز بود used را به‌صورت اتمیک (+1) افزایش می‌دهد و True
    برمی‌گرداند؛ در غیر این صورت بدون تغییر False برمی‌گرداند.

    افزایش با یک UPDATE شرطی (used < max_uses) انجام می‌شود تا حتی با چند
    درخواست هم‌زمان، از مصرف بیش از سقف جلوگیری شود (race-condition-safe).
    """
    from sqlalchemy import func, update

    now = dt.datetime.now(dt.timezone.utc)
    with get_session() as s:
        dc = s.query(DiscountCode).filter_by(id=code_id).first()
        if not dc or not dc.is_active:
            return False
        if dc.expire_at:
            exp = dc.expire_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=dt.timezone.utc)
            if exp < now:
                return False

        used_expr = func.coalesce(DiscountCode.used, 0)
        # is_active هم داخل خود UPDATE شرطی است تا غیرفعال‌شدن هم‌زمان کد
        # بین خواندن بالا و این UPDATE، مصرف را ممکن نکند.
        if dc.max_uses:
            stmt = (
                update(DiscountCode)
                .where(DiscountCode.id == code_id,
                       DiscountCode.is_active.is_(True),
                       used_expr < dc.max_uses)
                .values(used=used_expr + 1)
            )
        else:
            # بدون سقف مصرف: همیشه قابل افزایش
            stmt = (
                update(DiscountCode)
                .where(DiscountCode.id == code_id,
                       DiscountCode.is_active.is_(True))
                .values(used=used_expr + 1)
            )
        res = s.execute(stmt)
        return (res.rowcount or 0) > 0


def release(code_id: int) -> None:
    """آزادسازی یک واحد مصرف (used را -1 می‌کند).

    زمانی استفاده می‌شود که کد تخفیف رزرو/مصرف شده اما خرید بعداً شکست خورده
    و وجه برگشت داده می‌شود؛ تا ظرفیت کد هدر نرود.
    """
    from sqlalchemy import func, update

    with get_session() as s:
        s.execute(
            update(DiscountCode)
            .where(DiscountCode.id == code_id, func.coalesce(DiscountCode.used, 0) > 0)
            .values(used=func.coalesce(DiscountCode.used, 0) - 1)
        )
