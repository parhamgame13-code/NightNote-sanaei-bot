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
from typing import Optional

from app.database.db import get_session
from app.database.models import DiscountCode


def validate(code: str) -> Optional[dict]:
    """اگر کد معتبر و قابل‌استفاده باشد، {id, code, percent} برمی‌گرداند؛ وگرنه None."""
    code = (code or "").strip()
    if not code:
        return None
    now = dt.datetime.now(dt.timezone.utc)
    with get_session() as s:
        dc = s.query(DiscountCode).filter(DiscountCode.code.ilike(code)).first()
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
        return {"id": dc.id, "code": dc.code, "percent": int(dc.percent or 0)}


def apply_price(price: float, percent: int) -> int:
    """قیمت پس از اعمال درصد تخفیف (گرد شده)."""
    percent = max(0, min(100, int(percent or 0)))
    return int(round(price * (100 - percent) / 100))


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
        if dc.max_uses:
            stmt = (
                update(DiscountCode)
                .where(DiscountCode.id == code_id, used_expr < dc.max_uses)
                .values(used=used_expr + 1)
            )
        else:
            # بدون سقف مصرف: همیشه قابل افزایش
            stmt = (
                update(DiscountCode)
                .where(DiscountCode.id == code_id)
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
