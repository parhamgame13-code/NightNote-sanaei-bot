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
    _add_column_if_missing("panels", "verify_ssl", "verify_ssl BOOLEAN DEFAULT 1")
    _add_column_if_missing("services", "expired_at", "expired_at DATETIME NULL")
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
    # idempotency پرداخت‌ها: شناسه‌ی خارجی یکتا (charge_id استارز، هش TON،
    # هش فیش کارت) + پهن‌تر شدن pay_code برای charge_id های بلند.
    _add_column_if_missing("transactions", "external_ref",
                           "external_ref VARCHAR(191) NULL")
    _widen_pay_code_column()
    _backfill_external_refs()
    _create_unique_index_if_missing(
        "transactions", "uq_transactions_kind_external_ref",
        ("kind", "external_ref"))


def _widen_pay_code_column() -> None:
    """pay_code از VARCHAR(32) به VARCHAR(128) — فقط MySQL نیاز دارد؛
    SQLite طول رشته را enforce نمی‌کند و Postgres هم با همین دستور سازگار است."""
    if engine.dialect.name not in ("mysql", "postgresql"):
        return
    from sqlalchemy import inspect, text
    inspector = inspect(engine)
    if "transactions" not in inspector.get_table_names():
        return
    for col in inspector.get_columns("transactions"):
        if col["name"] == "pay_code":
            length = getattr(col["type"], "length", None)
            if length is not None and length >= 128:
                return
            break
    else:
        return
    ddl = ("ALTER TABLE transactions MODIFY pay_code VARCHAR(128) DEFAULT ''"
           if engine.dialect.name == "mysql" else
           "ALTER TABLE transactions ALTER COLUMN pay_code TYPE VARCHAR(128)")
    with engine.connect() as conn:
        conn.execute(text(ddl))
        conn.commit()


def _backfill_external_refs() -> None:
    """پر کردن external_ref برای تراکنش‌های قدیمی از روی داده‌ی موجود، تا
    ایندکس یکتا روی دیتابیس قدیمی هم بدون از دست رفتن داده ساخته شود:
      • Stars: charge_id داخل pay_code است.
      • TON: هش داخل description با قالب «| TON tx: <hash>» ذخیره شده.
      • فیش کارت: receipt_file_id (بهترین شناسه‌ی موجود در داده‌ی قدیمی).
    اگر شناسه‌ای تکراری بود (پرداخت دوباره‌ی قدیمی)، فقط اولین ردیف آن را
    نگه می‌دارد و بقیه NULL می‌مانند — هیچ ردیفی حذف یا تغییر مبلغ نمی‌دهد.
    """
    import re

    from app.database.models import Transaction

    with get_session() as s:
        rows = (s.query(Transaction)
                .filter(Transaction.external_ref.is_(None))
                .order_by(Transaction.id.asc()).all())
        seen: set[tuple[str, str]] = {
            (kind, ref) for kind, ref in
            s.query(Transaction.kind, Transaction.external_ref)
            .filter(Transaction.external_ref.isnot(None)).all()
        }
        for tx in rows:
            ref = None
            if tx.kind == "stars" and (tx.pay_code or "").strip():
                ref = f"stars:{tx.pay_code.strip()}"
            elif tx.kind == "ton":
                m = re.search(r"TON tx:\s*(\S+)", tx.description or "")
                if m:
                    ref = f"ton:{m.group(1)}"
            elif tx.kind in ("card", "crypto") and (tx.receipt_file_id or "").strip():
                ref = f"rcpt-legacy:{tx.receipt_file_id.strip()}"
            if ref and (tx.kind, ref) not in seen:
                tx.external_ref = ref[:191]
                seen.add((tx.kind, ref))


def _create_unique_index_if_missing(table: str, name: str,
                                    columns: tuple[str, ...]) -> None:
    """ساخت ایندکس یکتا اگر وجود ندارد (idempotent؛ داده‌ی تکراری قبلش با
    _backfill_external_refs خنثی شده است)."""
    from sqlalchemy import inspect, text
    inspector = inspect(engine)
    if table not in inspector.get_table_names():
        return
    existing = {ix["name"] for ix in inspector.get_indexes(table)}
    # ایندکس یکتای هم‌ستون با نام دیگر هم کافی است (مثلاً ساخت create_all)
    for ix in inspector.get_indexes(table):
        if ix.get("unique") and tuple(ix.get("column_names") or ()) == columns:
            return
    if name in existing:
        return
    cols = ", ".join(columns)
    with engine.connect() as conn:
        conn.execute(text(
            f"CREATE UNIQUE INDEX {name} ON {table} ({cols})"))
        conn.commit()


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
