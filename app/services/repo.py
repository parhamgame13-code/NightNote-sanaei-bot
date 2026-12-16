# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""دسترسی به کاربران، توابع پایه و لایه‌ی مجوز ادمین"""
from __future__ import annotations

from typing import Optional

from app.config import settings
from app.database.db import get_session
from app.database.models import User


def get_or_create_user(tg_id: int, username: str = "", full_name: str = "",
                       referrer_id: Optional[int] = None) -> dict:
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        created = False
        if not u:
            u = User(
                tg_id=tg_id,
                username=username,
                full_name=full_name,
                lang=settings.DEFAULT_LANG,
                is_admin=tg_id in settings.ADMIN_IDS,
            )
            if referrer_id and referrer_id != tg_id:
                u.referrer_id = referrer_id
            s.add(u)
            s.flush()
            created = True
        else:
            if username:
                u.username = username
            if full_name:
                u.full_name = full_name
            # اگر کاربر قبلاً ثبت شده ولی بدون رفرال بوده و الان از لینک رفرال آمده
            if referrer_id and referrer_id != tg_id and not u.referrer_id:
                u.referrer_id = referrer_id
        return {
            "id": u.id, "tg_id": u.tg_id, "lang": u.lang,
            "is_admin": u.is_admin, "is_banned": u.is_banned,
            "balance": u.balance, "created": created,
            "referrer_id": u.referrer_id,
        }


def find_user_by_identifier(identifier: str) -> Optional[dict]:
    """کاربر را با یوزرنیم (با/بدون @) یا آیدی عددی تلگرام پیدا می‌کند.
    خروجی dict ساده (تا از detach شدن session مشکلی پیش نیاید) یا None."""
    identifier = (identifier or "").strip().lstrip("@")
    with get_session() as s:
        u = None
        if identifier.isdigit():
            u = s.query(User).filter_by(tg_id=int(identifier)).first()
        if not u and identifier:
            u = s.query(User).filter(User.username.ilike(identifier)).first()
        if not u:
            return None
        return {"tg_id": u.tg_id, "username": u.username, "full_name": u.full_name}


def get_or_create_user_minimal(tg_id: int) -> User:
    """ایجاد رکورد کاربر با آیدی عددی (بدون اطلاعات تلگرام) — برای افزودن ادمین."""
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        if not u:
            u = User(tg_id=tg_id, lang=settings.DEFAULT_LANG)
            s.add(u)
            s.flush()
        return u


def get_referrer_id(tg_id: int) -> Optional[int]:
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        return u.referrer_id if u else None


def get_lang(tg_id: int) -> str:
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        return u.lang if u else settings.DEFAULT_LANG


def set_lang(tg_id: int, lang: str) -> None:
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        if u:
            u.lang = lang


# ============ لایه‌ی مجوز ============

def is_owner(tg_id: int) -> bool:
    """مالک: عضو ADMIN_IDS در .env — دسترسی کامل، غیرقابل‌تغییر."""
    return tg_id in settings.ADMIN_IDS


def admin_role_for(tg_id: int) -> str:
    """نقش ادمین یک کاربر: 'owner' | 'full' | 'support' | ''."""
    if is_owner(tg_id):
        return "owner"
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        return (u.admin_role or "") if u else ""


def is_admin(tg_id: int) -> bool:
    """مالک یا هر ادمین سطح ۲ (full/support)."""
    if tg_id in settings.ADMIN_IDS:
        return True
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        return bool(u and (u.is_admin or (u.admin_role and u.admin_role in ("full", "support"))))


def can_manage(tg_id: int) -> bool:
    """دسترسی به قیمت/تنظیمات/مدیریت: مالک یا full."""
    role = admin_role_for(tg_id)
    return role in ("owner", "full")


def can_support(tg_id: int) -> bool:
    """دسترسی به تیکت/مشاهده‌ی کاربر: مالک، full یا support."""
    role = admin_role_for(tg_id)
    return role in ("owner", "full", "support")


def is_banned(tg_id: int) -> bool:
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        return bool(u and u.is_banned)


def set_admin_role(tg_id: int, role: str) -> None:
    """تنظیم نقش ادمین سطح ۲ (role: 'full' | 'support' | '')."""
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=tg_id).first()
        if not u:
            u = User(tg_id=tg_id, lang=settings.DEFAULT_LANG)
            s.add(u)
        u.admin_role = role
        if role:
            u.is_admin = True
        else:
            u.is_admin = tg_id in settings.ADMIN_IDS


def list_admins() -> list[tuple[int, str]]:
    """لیست همه‌ی ادمین‌های سطح ۲ (نه مالک) به صورت (tg_id, admin_role)."""
    with get_session() as s:
        users = s.query(User).filter(
            User.admin_role.in_(["full", "support"])
        ).all()
        return [(u.tg_id, u.admin_role or "") for u in users]
