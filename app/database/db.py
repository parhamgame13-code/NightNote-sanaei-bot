# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""اتصال دیتابیس و توابع کمکی session"""
from __future__ import annotations

import os
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.database.models import Base, BotText, Setting

if settings.DATABASE_URL.startswith("sqlite"):
    os.makedirs("data", exist_ok=True)

engine = create_engine(
    settings.DATABASE_URL,
    echo=False,
    future=True,
    connect_args={"check_same_thread": False}
    if settings.DATABASE_URL.startswith("sqlite")
    else {},
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)


@contextmanager
def get_session():
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db() -> None:
    Base.metadata.create_all(engine)
    _run_migrations()
    _encrypt_legacy_panel_secrets()
    _seed_admins()


def _add_column_if_missing(table: str, column: str, ddl: str) -> None:
    """افزودن یک ستون به جدول در صورت نبود آن (سازگاری با دیتابیس‌های قدیمی)."""
    from sqlalchemy import inspect, text
    inspector = inspect(engine)
    if table not in inspector.get_table_names():
        return
    cols = {c["name"] for c in inspector.get_columns(table)}
    if column in cols:
        return
    with engine.connect() as conn:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {ddl}"))
        conn.commit()


def _run_migrations() -> None:
    """مهاجرت‌های سبک برای دیتابیس‌های ساخته‌شده با نسخه‌های قبلی."""
    _add_column_if_missing("panels", "token", "token VARCHAR(255) DEFAULT ''")
    _add_column_if_missing("users", "free_trials_used", "free_trials_used INTEGER DEFAULT 0")
    _add_column_if_missing("users", "total_purchased", "total_purchased FLOAT DEFAULT 0")
    _add_column_if_missing("users", "referral_qualified", "referral_qualified BOOLEAN DEFAULT 0")
    _add_column_if_missing("users", "referral_rewards_issued", "referral_rewards_issued INTEGER DEFAULT 0")
    _add_column_if_missing("users", "free_gb", "free_gb FLOAT DEFAULT 0")
    _add_column_if_missing("users", "welcome_gb_granted", "welcome_gb_granted BOOLEAN DEFAULT 0")
    _add_column_if_missing("users", "referral_signup_gb_granted", "referral_signup_gb_granted BOOLEAN DEFAULT 0")
    _add_column_if_missing("services", "is_trial", "is_trial BOOLEAN DEFAULT 0")
    _add_column_if_missing("panels", "verify_ssl", "verify_ssl BOOLEAN DEFAULT 0")
    _add_column_if_missing("transactions", "ton_amount", "ton_amount FLOAT DEFAULT 0")
    _add_column_if_missing("transactions", "pay_code", "pay_code VARCHAR(32) DEFAULT ''")
    # بخش C+D — فروش حجمی
    _add_column_if_missing("panels", "price_per_gb", "price_per_gb FLOAT DEFAULT 0")
    _add_column_if_missing("panels", "min_gb", "min_gb INTEGER DEFAULT 1")
    # بخش F — سطوح دسترسی ادمین
    _add_column_if_missing("users", "admin_role", "admin_role VARCHAR(16) DEFAULT ''")
    # تمدید خودکار سرویس
    _add_column_if_missing("services", "auto_renew", "auto_renew BOOLEAN DEFAULT 0")
    # محدودیت تعداد IP هم‌زمان هر کلاینت (0 = نامحدود)
    _add_column_if_missing("panels", "limit_ip", "limit_ip INTEGER DEFAULT 0")
    # رمزنگاریِ اطلاعاتِ حساسِ پنل: ستون‌های جدید رمزشده در کنار ستون‌های قدیمی plain-text
    # (پس از مهاجرت یک‌بارهٔ داده‌های قدیمی توسط _encrypt_legacy_panel_secrets پاک می‌شوند)
    _add_column_if_missing("panels", "password_enc", "password_enc TEXT DEFAULT ''")
    _add_column_if_missing("panels", "token_enc", "token_enc TEXT DEFAULT ''")

    _add_column_if_missing("panels", "is_cf", "is_cf BOOLEAN DEFAULT 0")
    _add_column_if_missing("panels", "clean_ips", "clean_ips TEXT DEFAULT ''")
    # پشتیبانی از چند inbound قابل‌فروش روی یک پنل (مثلاً نودی از کشور دیگر
    # که به‌عنوان inbound اضافه به همین پنل وصل شده)
    _add_column_if_missing("panels", "extra_inbound_ids", "extra_inbound_ids TEXT DEFAULT ''")
    _add_column_if_missing("services", "backup_ids", "backup_ids TEXT DEFAULT ''")
    # لینک ساب زیبای وب‌سرور داخلی
    _add_column_if_missing("services", "sub_token", "sub_token VARCHAR(64)")
    _backfill_sub_tokens()


def _backfill_sub_tokens() -> None:
    """به سرویس‌های قدیمی که sub_token ندارند، یک توکن یکتا و تصادفی می‌دهد."""
    import secrets
    from app.database.models import Service
    with get_session() as s:
        rows = s.query(Service).filter(
            (Service.sub_token.is_(None)) | (Service.sub_token == "")
        ).all()
        for row in rows:
            row.sub_token = secrets.token_urlsafe(16)


def _encrypt_legacy_panel_secrets() -> None:
    """مهاجرتِ یک‌بارهِ password/token قدیمیِ plain-text پنل‌ها به فرمت رمزشده (Fernet).
    پس از اجرای موفق، ستون‌های legacy پاک می‌شوند تا اثری از متن ساده باقی نماند."""
    from app.database.models import Panel
    with get_session() as s:
        panels = s.query(Panel).all()
        for p in panels:
            changed = False
            if p._password_legacy and not p._password_enc:
                p.password = p._password_legacy  # از طریق setter رمزنگاری می‌شود
                changed = True
            if p._token_legacy and not p._token_enc:
                p.token = p._token_legacy
                changed = True
            if changed:
                s.add(p)


def _seed_admins() -> None:
    from app.database.models import User
    with get_session() as s:
        for admin_id in settings.ADMIN_IDS:
            u = s.query(User).filter_by(tg_id=admin_id).first()
            if not u:
                u = User(tg_id=admin_id, is_admin=True, lang=settings.DEFAULT_LANG)
                s.add(u)
            else:
                u.is_admin = True


def get_setting(key: str, default: str = "") -> str:
    with get_session() as s:
        row = s.query(Setting).filter_by(key=key).first()
        return row.value if row else default


def set_setting(key: str, value: str) -> None:
    with get_session() as s:
        row = s.query(Setting).filter_by(key=key).first()
        if row:
            row.value = value
        else:
            s.add(Setting(key=key, value=value))
