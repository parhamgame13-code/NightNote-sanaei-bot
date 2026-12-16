# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""بازیابی دیتابیس از فایل بکاپ.

دو حالت پشتیبانی می‌شود:
  • فایل SQLite (.db/.sqlite)  → کپی جدولی همه‌ی داده‌ها به دیتابیس فعلی (مستقل از نوع دیتابیس مقصد).
    یعنی حتی اگر الان روی MySQL باشید هم می‌توانید از یک بکاپ SQLite بازیابی کنید.
  • فایل دامپ MySQL (.sql)     → اجرا با کلاینت mysql (فقط وقتی دیتابیس فعلی MySQL است).

بازیابی همه‌ی داده‌ها (کیف‌پول کاربران، پلن‌ها، پنل‌ها، سرویس‌ها، تراکنش‌ها، تیکت‌ها، تنظیمات و...)
را به حالت زمان بکاپ برمی‌گرداند. این عملیات داده‌های فعلی را با داده‌های بکاپ جایگزین می‌کند.
"""
from __future__ import annotations

import os
import shlex
import tempfile
from typing import Dict, List
from urllib.parse import unquote, urlparse

from sqlalchemy import MetaData, create_engine

from app.config import settings
from app.database.db import engine, init_db
from app.database.models import Base

# جدول‌های اصلی برای نمایش خلاصه‌ی بکاپ به ادمین
_SUMMARY_TABLES = ["users", "panels", "plans", "services", "transactions",
                   "discount_codes", "tickets", "settings"]


def is_sqlite_file(path: str) -> bool:
    """تشخیص فایل SQLite از روی هدر (۱۶ بایت اول)."""
    try:
        with open(path, "rb") as f:
            return f.read(16).startswith(b"SQLite format 3")
    except Exception:
        return False


def inspect_sqlite(path: str) -> Dict[str, int]:
    """تعداد ردیف جدول‌های اصلی داخل یک فایل بکاپ SQLite (برای نمایش خلاصه)."""
    src = create_engine(f"sqlite:///{path}")
    counts: Dict[str, int] = {}
    try:
        meta = MetaData()
        meta.reflect(bind=src)
        with src.connect() as conn:
            for name in _SUMMARY_TABLES:
                tbl = meta.tables.get(name)
                if tbl is None:
                    continue
                try:
                    counts[name] = conn.execute(tbl.count()).scalar() or 0
                except Exception:
                    # نسخه‌های جدید SQLAlchemy: count() حذف شده
                    from sqlalchemy import func, select
                    counts[name] = conn.execute(select(func.count()).select_from(tbl)).scalar() or 0
    finally:
        src.dispose()
    return counts


def restore_from_sqlite_file(path: str) -> Dict[str, int]:
    """کپی همه‌ی داده‌ها از یک فایل بکاپ SQLite به دیتابیس فعلی.

    داده‌های فعلی هر جدول پاک و با داده‌های بکاپ جایگزین می‌شوند. فقط ستون‌های مشترک
    بین اسکیمای بکاپ و اسکیمای فعلی کپی می‌شوند (سازگاری با بکاپ‌های قدیمی‌تر).
    خروجی: تعداد ردیف بازیابی‌شده برای هر جدول.
    """
    # مطمئن شو جدول‌های مقصد ساخته شده‌اند
    init_db()

    src_engine = create_engine(f"sqlite:///{path}")
    src_meta = MetaData()
    src_meta.reflect(bind=src_engine)

    restored: Dict[str, int] = {}
    try:
        with engine.begin() as dst, src_engine.connect() as sc:
            # برای SQLite مقصد، اجبار کلید خارجی را موقتاً خاموش کن
            if settings.DATABASE_URL.startswith("sqlite"):
                dst.exec_driver_sql("PRAGMA foreign_keys=OFF")
            # ابتدا پاک‌سازی (فرزندها اول، با ترتیب معکوس وابستگی)
            for table in reversed(Base.metadata.sorted_tables):
                dst.execute(table.delete())
            # سپس درج از بکاپ (به ترتیب وابستگی)
            for table in Base.metadata.sorted_tables:
                src_table = src_meta.tables.get(table.name)
                if src_table is None:
                    restored[table.name] = 0
                    continue
                common = [c.name for c in table.columns if c.name in src_table.c]
                if not common:
                    restored[table.name] = 0
                    continue
                rows: List[dict] = []
                for r in sc.execute(src_table.select()).mappings():
                    rows.append({k: r[k] for k in common})
                if rows:
                    dst.execute(table.insert(), rows)
                restored[table.name] = len(rows)
    finally:
        src_engine.dispose()
    return restored


def restore_from_sql_dump(path: str) -> None:
    """بازیابی دامپ MySQL (.sql) با کلاینت mysql. فقط وقتی دیتابیس فعلی MySQL است."""
    if settings.DATABASE_URL.startswith("sqlite"):
        raise RuntimeError("دیتابیس فعلی SQLite است؛ برای بازیابی، فایل بکاپ .db بفرستید نه دامپ .sql.")

    u = urlparse(settings.DATABASE_URL)
    host = u.hostname or "localhost"
    port = u.port or 3306
    user = unquote(u.username or "")
    pwd = unquote(u.password or "")
    db_name = (u.path or "").lstrip("/")
    if not db_name:
        raise RuntimeError("نام دیتابیس در DATABASE_URL یافت نشد.")

    cnf_fd, cnf_path = tempfile.mkstemp(prefix="mysqlcnf_", suffix=".cnf")
    try:
        with os.fdopen(cnf_fd, "w") as f:
            f.write("[client]\n")
            f.write(f"host={host}\n")
            f.write(f"port={port}\n")
            f.write(f"user={user}\n")
            f.write(f'password="{pwd}"\n')
        os.chmod(cnf_path, 0o600)
        rc = os.system(
            f"mysql --defaults-extra-file={shlex.quote(cnf_path)} "
            f"{shlex.quote(db_name)} < {shlex.quote(path)}"
        )
        if rc != 0:
            raise RuntimeError(f"اجرای mysql ناموفق بود (کد {rc}). آیا کلاینت mysql نصب است؟")
    finally:
        try:
            os.remove(cnf_path)
        except OSError:
            pass
