# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""بازیابی دیتابیس از فایل بکاپ + ابزار امن ساخت بکاپ.

دو حالت بازیابی پشتیبانی می‌شود:
  • فایل SQLite (.db/.sqlite)  → کپی جدولی همه‌ی داده‌ها به دیتابیس فعلی.
  • فایل دامپ MySQL (.sql)     → اجرا با کلاینت mysql (فقط وقتی دیتابیس
    فعلی MySQL است) — با subprocess و آرگومان لیستی، بدون shell.

⚠️ ریسک ارسال بکاپ به تلگرام (قابلیت فعلی حفظ شده): فایل بکاپ شامل کل
دیتابیس است — کیف‌پول، هش/توکن‌ها و اعتبارنامه‌ی پنل‌ها. هرکس به آن
چت/اکانت تلگرام دسترسی پیدا کند عملاً کل سیستم را دارد و فایل روی
سرورهای تلگرام می‌ماند. مقصد بکاپ باید چت خصوصیِ مالک باشد، نه گروه.

فایل‌های بکاپ هرگز در /tmp عمومی ساخته نمی‌شوند؛ در دایرکتوری داده‌ی
خصوصی (0700) با مجوز 0600 ساخته می‌شوند (secure_backup_dir /
make_backup_path / create_sqlite_backup — scheduler باید از همین‌ها
استفاده کند).
"""
from __future__ import annotations

import datetime as dt
import os
import re
import secrets
import sqlite3
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import unquote, urlparse
from urllib.request import pathname2url

from sqlalchemy import MetaData, create_engine

from app.config import settings
from app.database.db import engine, init_db
from app.database.models import Base

# جدول‌های اصلی برای نمایش خلاصه‌ی بکاپ به ادمین
_SUMMARY_TABLES = ["users", "panels", "plans", "services", "transactions",
                   "discount_codes", "tickets", "settings"]

_MAX_RESTORE_BYTES = 512 * 1024 * 1024
_MAX_ARCHIVE_BYTES = 512 * 1024 * 1024
_MAX_ARCHIVE_MEMBERS = 10000


# ── دایرکتوری امن بکاپ ─────────────────────────────────────────────────

def secure_backup_dir() -> Path:
    """دایرکتوری خصوصی بکاپ‌ها (0700). مسیر از BACKUP_DIR یا
    <cwd>/data/backups. اگر مسیر موجود symlink باشد رد می‌شود."""
    raw = os.getenv("BACKUP_DIR", "").strip()
    path = Path(raw) if raw else Path.cwd() / "data" / "backups"
    if path.is_symlink():
        raise RuntimeError("مسیر بکاپ symlink است و امن نیست.")
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
    return path


def make_backup_path(suffix: str = ".db", prefix: str = "backup") -> Path:
    """مسیر یکتای فایل بکاپ جدید داخل دایرکتوری امن؛ فایل با مجوز
    0600 و O_EXCL ساخته می‌شود (بدون race و بدون world-readable)."""
    if not re.fullmatch(r"\.[A-Za-z0-9]{1,8}", suffix or ""):
        raise ValueError("پسوند فایل بکاپ نامعتبر است.")
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    for _ in range(10):
        candidate = secure_backup_dir() / f"{prefix}_{ts}_{secrets.token_hex(4)}{suffix}"
        try:
            fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            continue
        os.close(fd)
        return candidate
    raise RuntimeError("ساخت فایل بکاپ یکتا ممکن نشد.")


def create_sqlite_backup(src_path: str) -> Path:
    """اسنپ‌شات سازگار SQLite (API رسمی backup) در دایرکتوری امن با
    مجوز 0600. مسیر فایل ساخته‌شده برمی‌گردد؛ حذفش بعد از ارسال با
    صدا‌زننده است."""
    if not os.path.isfile(src_path):
        raise RuntimeError("فایل دیتابیس SQLite پیدا نشد.")
    dst = make_backup_path(".db")
    src_conn = sqlite3.connect(f"file:{pathname2url(src_path)}?mode=ro", uri=True)
    try:
        dst_conn = sqlite3.connect(str(dst))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()
    os.chmod(dst, 0o600)
    return dst


# ── اعتبارسنجی فایل بازیابی / آرشیو ─────────────────────────────────────

def validate_restore_file(path: str) -> Path:
    """فایل بازیابی باید فایل معمولیِ واقعی (نه symlink/دایرکتوری) و
    زیر سقف حجم باشد."""
    p = Path(path or "")
    if p.is_symlink() or not p.is_file():
        raise RuntimeError("فایل بکاپ معتبر نیست.")
    if p.stat().st_size > _MAX_RESTORE_BYTES:
        raise RuntimeError("فایل بکاپ بیش از حد بزرگ است.")
    return p


def _safe_member_dest(dest_dir: Path, member_name: str) -> Path:
    """مقصد امن یک عضو آرشیو: مسیر مطلق، '..' و خروج از dest رد است
    (ضد zip-slip / path traversal)."""
    name = (member_name or "").replace("\\", "/")
    if not name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise RuntimeError(f"مسیر نامعتبر در آرشیو: {member_name!r}")
    dest = (dest_dir / name).resolve()
    root = dest_dir.resolve()
    if dest != root and root not in dest.parents:
        raise RuntimeError(f"مسیر خارج از مقصد در آرشیو: {member_name!r}")
    return dest


def safe_extract_archive(archive_path: str, dest_dir: str) -> List[Path]:
    """استخراج امن zip/tar: بدون symlink/hardlink، بدون path traversal،
    با سقف تعداد و حجم کل. لیست فایل‌های استخراج‌شده برمی‌گردد."""
    validate_restore_file(archive_path)
    dest_root = Path(dest_dir)
    dest_root.mkdir(parents=True, exist_ok=True)
    extracted: List[Path] = []
    total = 0

    def _write(dest: Path, data_stream, size: int) -> None:
        nonlocal total
        total += max(size, 0)
        if total > _MAX_ARCHIVE_BYTES:
            raise RuntimeError("حجم کل آرشیو بیش از حد مجاز است.")
        dest.parent.mkdir(parents=True, exist_ok=True)
        written = 0
        with open(dest, "wb") as out:
            while True:
                chunk = data_stream.read(65536)
                if not chunk:
                    break
                written += len(chunk)
                if total - max(size, 0) + written > _MAX_ARCHIVE_BYTES:
                    raise RuntimeError("حجم کل آرشیو بیش از حد مجاز است.")
                out.write(chunk)
        extracted.append(dest)

    if zipfile.is_zipfile(archive_path):
        with zipfile.ZipFile(archive_path) as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_ARCHIVE_MEMBERS:
                raise RuntimeError("تعداد فایل‌های آرشیو بیش از حد مجاز است.")
            for info in infos:
                if info.is_dir():
                    continue
                # symlink در zip: بیت‌های نوع فایل یونیکس
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise RuntimeError("آرشیو حاوی symlink است و رد شد.")
                dest = _safe_member_dest(dest_root, info.filename)
                with zf.open(info) as stream:
                    _write(dest, stream, info.file_size)
    elif tarfile.is_tarfile(archive_path):
        with tarfile.open(archive_path) as tf:
            members = tf.getmembers()
            if len(members) > _MAX_ARCHIVE_MEMBERS:
                raise RuntimeError("تعداد فایل‌های آرشیو بیش از حد مجاز است.")
            for member in members:
                if member.issym() or member.islnk():
                    raise RuntimeError("آرشیو حاوی لینک است و رد شد.")
                if not member.isfile():
                    continue
                dest = _safe_member_dest(dest_root, member.name)
                stream = tf.extractfile(member)
                if stream is None:
                    continue
                with stream:
                    _write(dest, stream, member.size)
    else:
        raise RuntimeError("فرمت آرشیو پشتیبانی نمی‌شود (فقط zip/tar).")
    return extracted


# ── بازیابی ────────────────────────────────────────────────────────────

def is_sqlite_file(path: str) -> bool:
    """تشخیص فایل SQLite از روی هدر (۱۶ بایت اول)."""
    try:
        with open(path, "rb") as f:
            return f.read(16).startswith(b"SQLite format 3")
    except Exception:
        return False


def _sqlite_ro_engine(path: str):
    return create_engine(f"sqlite:///file:{pathname2url(path)}?mode=ro&uri=true")


def inspect_sqlite(path: str) -> Dict[str, int]:
    """تعداد ردیف جدول‌های اصلی داخل یک فایل بکاپ SQLite (فقط‌خواندنی)."""
    validate_restore_file(path)
    src = _sqlite_ro_engine(path)
    counts: Dict[str, int] = {}
    try:
        meta = MetaData()
        meta.reflect(bind=src)
        with src.connect() as conn:
            for name in _SUMMARY_TABLES:
                tbl = meta.tables.get(name)
                if tbl is None:
                    continue
                from sqlalchemy import func, select
                counts[name] = conn.execute(
                    select(func.count()).select_from(tbl)).scalar() or 0
    finally:
        src.dispose()
    return counts


def restore_from_sqlite_file(path: str) -> Dict[str, int]:
    """کپی همه‌ی داده‌ها از یک فایل بکاپ SQLite به دیتابیس فعلی.

    داده‌های فعلی هر جدول پاک و با داده‌های بکاپ جایگزین می‌شوند. فقط
    ستون‌های مشترک بین اسکیمای بکاپ و اسکیمای فعلی کپی می‌شوند
    (سازگاری با بکاپ‌های قدیمی‌تر). خروجی: تعداد ردیف هر جدول."""
    validate_restore_file(path)
    if not is_sqlite_file(path):
        raise RuntimeError("فایل بکاپ SQLite معتبر نیست.")
    init_db()

    src_engine = _sqlite_ro_engine(path)
    src_meta = MetaData()
    src_meta.reflect(bind=src_engine)

    restored: Dict[str, int] = {}
    try:
        with engine.begin() as dst, src_engine.connect() as sc:
            if settings.DATABASE_URL.startswith("sqlite"):
                dst.exec_driver_sql("PRAGMA foreign_keys=OFF")
            for table in reversed(Base.metadata.sorted_tables):
                dst.execute(table.delete())
            for table in Base.metadata.sorted_tables:
                src_table = src_meta.tables.get(table.name)
                if src_table is None:
                    restored[table.name] = 0
                    continue
                common = [c.name for c in table.columns if c.name in src_table.c]
                if not common:
                    restored[table.name] = 0
                    continue
                count = 0
                batch: List[dict] = []
                for r in sc.execute(src_table.select()).mappings():
                    batch.append({k: r[k] for k in common})
                    if len(batch) >= 1000:
                        dst.execute(table.insert(), batch)
                        count += len(batch)
                        batch = []
                if batch:
                    dst.execute(table.insert(), batch)
                    count += len(batch)
                restored[table.name] = count
    finally:
        src_engine.dispose()
    return restored


def restore_from_sql_dump(path: str) -> None:
    """بازیابی دامپ MySQL (.sql) با کلاینت mysql — subprocess با
    آرگومان لیستی و stdin از فایل، بدون shell و بدون os.system."""
    validate_restore_file(path)
    if settings.DATABASE_URL.startswith("sqlite"):
        raise RuntimeError("دیتابیس فعلی SQLite است؛ برای بازیابی، فایل بکاپ .db بفرستید نه دامپ .sql.")

    u = urlparse(settings.DATABASE_URL)
    host = u.hostname or "localhost"
    port = u.port or 3306
    user = unquote(u.username or "")
    pwd = unquote(u.password or "")
    db_name = (u.path or "").lstrip("/")
    if not db_name or not re.fullmatch(r"[A-Za-z0-9_$-]+", db_name):
        raise RuntimeError("نام دیتابیس در DATABASE_URL معتبر نیست.")
    # جلوگیری از تزریق خط جدید در فایل اعتبارنامه‌ی mysql
    for label, value in (("host", host), ("user", user), ("password", pwd)):
        if any(c in value for c in "\r\n\x00"):
            raise RuntimeError(f"مقدار {label} در DATABASE_URL نامعتبر است.")

    # فایل اعتبارنامه داخل دایرکتوری امن (نه /tmp عمومی) با مجوز 0600
    cnf_fd, cnf_path = tempfile.mkstemp(prefix="mysqlcnf_", suffix=".cnf",
                                        dir=str(secure_backup_dir()))
    try:
        with os.fdopen(cnf_fd, "w") as f:
            f.write("[client]\n")
            f.write(f"host={host}\n")
            f.write(f"port={port}\n")
            f.write(f"user={user}\n")
            escaped_pwd = pwd.replace("\\", "\\\\").replace('"', '\\"')
            f.write(f'password="{escaped_pwd}"\n')
        os.chmod(cnf_path, 0o600)
        with open(path, "rb") as dump:
            proc = subprocess.run(
                ["mysql", f"--defaults-extra-file={cnf_path}", db_name],
                stdin=dump, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, timeout=600, check=False)
        if proc.returncode != 0:
            err = (proc.stderr or b"").decode("utf-8", "ignore")[:500]
            raise RuntimeError(
                f"اجرای mysql ناموفق بود (کد {proc.returncode}). {err}".strip())
    except FileNotFoundError:
        raise RuntimeError("کلاینت mysql نصب نیست.")
    except subprocess.TimeoutExpired:
        raise RuntimeError("بازیابی MySQL بیش از حد طول کشید و متوقف شد.")
    finally:
        try:
            os.remove(cnf_path)
        except OSError:
            pass
