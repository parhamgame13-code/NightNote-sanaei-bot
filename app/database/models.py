# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""مدل‌های دیتابیس (SQLAlchemy)"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


def now() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    tg_id = Column(BigInteger, unique=True, index=True, nullable=False)
    username = Column(String(64))
    full_name = Column(String(128))
    lang = Column(String(5), default="fa")
    balance = Column(Float, default=0.0)            # کیف پول (تومان)
    is_admin = Column(Boolean, default=False)
    is_banned = Column(Boolean, default=False)
    # نقش ادمین: "" = کاربر عادی | "full" = ادمین کامل | "support" = ادمین پشتیبانی
    # مالک از env شناخته می‌شود، نه این فیلد
    admin_role = Column(String(16), default="")
    # زیرمجموعه‌گیری
    referrer_id = Column(BigInteger, index=True, nullable=True)
    referral_earnings = Column(Float, default=0.0)   # (منسوخ: سیستم رفرال غیرپولی شد)
    # موجودی گیگ رایگان (دیتایی) — کاملاً جدا از کیف پول ریالی؛ هرگز نقد نمی‌شود.
    free_gb = Column(Float, default=0.0)
    welcome_gb_granted = Column(Boolean, default=False)
    referral_signup_gb_granted = Column(Boolean, default=False)
    total_purchased = Column(Float, default=0.0)
    referral_qualified = Column(Boolean, default=False)
    referral_rewards_issued = Column(Integer, default=0)
    free_trials_used = Column(Integer, default=0)
    created_at = Column(DateTime, default=now)

    services = relationship("Service", back_populates="user")
    transactions = relationship("Transaction", back_populates="user")


class Panel(Base):
    """پنل سنایی (3x-ui)"""
    __tablename__ = "panels"

    id = Column(Integer, primary_key=True)
    name = Column(String(64), nullable=False)
    base_url = Column(String(255), nullable=False)
    username = Column(String(64), default="")
    # نسخه‌ی قدیمیِ plain-text (فقط برای مهاجرتِ یک‌بارهِ داده‌های قبلی نگه داشته شده)
    _password_legacy = Column("password", String(128), default="")
    _token_legacy = Column("token", String(255), default="")
    # نسخه‌ی رمزشده (Fernet) — این‌ها واقعاً در دیتابیس ذخیره می‌شوند
    _password_enc = Column("password_enc", Text, default="")
    _token_enc = Column("token_enc", Text, default="")
    inbound_id = Column(Integer, default=1)
    # inbound_id های اضافیِ همین پنل که «قابل‌فروش» شده‌اند (یعنی کلاینت هر
    # مشتری روی همه‌ی این اینباندها هم‌زمان ساخته می‌شود؛ کاربردش وقتی‌ست که
    # یک نود از یک کشور/سرور دیگر به‌عنوان یک inbound اضافه به همین پنل وصل
    # شده — مثلاً یک inbound آلمان که به پنل هلند اضافه شده). ذخیره‌شده به‌صورت
    # رشته‌ی جدا‌شده با کاما (مثلاً "2,3")؛ خودِ inbound_id اصلی داخلش تکرار
    # نمی‌شود. اگر خالی باشد یعنی این پنل فقط همان inbound_id اصلی را دارد
    # (رفتار قدیمی، بدون تغییر).
    extra_inbound_ids = Column(Text, default="")
    # حداکثر تعداد IP هم‌زمان مجاز برای هر کلاینت این پنل (0 = نامحدود)
    limit_ip = Column(Integer, default=0)
    capacity = Column(Integer, default=1000)
    active_clients = Column(Integer, default=0)
    sni = Column(String(255), default="")
    # پیش‌فرض امن: تأیید گواهی TLS روشن؛ فقط پنل self-signed آگاهانه خاموشش می‌کند
    verify_ssl = Column(Boolean, default=True)
    is_active = Column(Boolean, default=True)
    # قیمت هر گیگ (تومان) و حداقل گیگ قابل خرید — برای حالت فروش حجمی
    price_per_gb = Column(Float, default=0.0)
    min_gb = Column(Integer, default=1)
    # آیا اینباند انتخابی این پنل پشت کلادفلر (یا هر پروکسی/CDN مشابه) است؟
    # اگر بله باشد، هنگام ساخت کانفیگ کلاینت، بخش address با یکی از clean_ips
    # جایگزین می‌شود تا اتصال مستقیم و بدون واسطه‌ی کلادفلر برقرار شود.
    is_cf = Column(Boolean, default=False)
    # لیست آی‌پی‌های تمیز این پنل، هرکدام در یک خط (فقط وقتی is_cf فعال است استفاده می‌شود)
    clean_ips = Column(Text, default="")
    created_at = Column(DateTime, default=now)

    # ---- دسترسی شفاف با رمزنگاری خودکار (بقیه‌ی کد بدون تغییر panel.password/panel.token را می‌خواند/می‌نویسد) ----
    @property
    def password(self) -> str:
        from app.utils.crypto import decrypt_str
        if self._password_enc:
            return decrypt_str(self._password_enc)
        return self._password_legacy or ""

    @password.setter
    def password(self, value: str) -> None:
        from app.utils.crypto import encrypt_str
        self._password_enc = encrypt_str(value or "")
        self._password_legacy = ""

    @property
    def token(self) -> str:
        from app.utils.crypto import decrypt_str
        if self._token_enc:
            return decrypt_str(self._token_enc)
        return self._token_legacy or ""

    @token.setter
    def token(self, value: str) -> None:
        from app.utils.crypto import encrypt_str
        self._token_enc = encrypt_str(value or "")
        self._token_legacy = ""

    @property
    def active_inbound_ids(self) -> list:
        """همه‌ی inbound_id هایی که این پنل روی آن‌ها «قابل‌فروش» است — شامل
        inbound_id اصلی به‌علاوه‌ی extra_inbound_ids (بدون تکرار، با حفظ
        ترتیب). برای پنل‌های قدیمی/عادی که چند inbound ندارند، همان یک لیست
        تک‌عضوی [inbound_id] برمی‌گردد — رفتار قبلی بدون تغییر."""
        primary = int(self.inbound_id or 1)
        ids = [primary]
        raw = self.extra_inbound_ids or ""
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                val = int(part)
            except ValueError:
                continue
            if val not in ids:
                ids.append(val)
        return ids


class Plan(Base):
    __tablename__ = "plans"

    id = Column(Integer, primary_key=True)
    title = Column(String(128), nullable=False)
    category = Column(String(64), default="عمومی")
    plan_type = Column(String(16), default="volume")
    gb = Column(Integer, default=0)
    days = Column(Integer, default=30)
    price = Column(Float, default=0.0)
    description = Column(Text, default="")
    post_purchase_text = Column(Text, default="")
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=now)

    panels = relationship("PlanPanel", back_populates="plan", cascade="all, delete-orphan")


class PlanPanel(Base):
    __tablename__ = "plan_panels"
    __table_args__ = (UniqueConstraint("plan_id", "panel_id"),)

    id = Column(Integer, primary_key=True)
    plan_id = Column(Integer, ForeignKey("plans.id", ondelete="CASCADE"))
    panel_id = Column(Integer, ForeignKey("panels.id", ondelete="CASCADE"))

    plan = relationship("Plan", back_populates="panels")
    panel = relationship("Panel")


class Service(Base):
    __tablename__ = "services"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    panel_id = Column(Integer, ForeignKey("panels.id"))
    plan_id = Column(Integer, ForeignKey("plans.id"))

    remark = Column(String(128))
    client_uuid = Column(String(64), index=True)
    client_email = Column(String(128), index=True)
    sub_link = Column(Text, default="")
    # توکن یکتا و غیرقابل‌حدس برای لینک ساب زیبای خودِ ربات (وب‌سرور داخلی): /sub/{sub_token}
    sub_token = Column(String(64), unique=True, index=True, nullable=True)

    total_gb = Column(Integer, default=0)
    expire_at = Column(DateTime, nullable=True)
    # لحظه‌ای که سرویس واقعاً منقضی/تمام‌حجم شد — مبنای مهلت ۷روزه‌ی حذف از پنل
    # (برای اتمام حجم با expire_at آینده هم کار می‌کند)
    expired_at = Column(DateTime, nullable=True)
    status = Column(String(16), default="active")

    is_trial = Column(Boolean, default=False)
    auto_renew = Column(Boolean, default=False)
    notified_traffic = Column(Boolean, default=False)
    notified_expiry = Column(Boolean, default=False)
    created_at = Column(DateTime, default=now)
    # بک‌آپ‌های شخصیِ ساب که ادمین برای این سرویسِ خاص فعال کرده (آیدی‌های
    # SubBackup، جدا با کاما). کانفیگ‌های این بک‌آپ‌ها هم به ساب هوشمند این
    # مشتری اضافه می‌شوند — برای وقتی پنل اصلی از کار افتاد یا صرفاً می‌خواهی
    # به این مشتریِ خاص کانفیگ اضافه بدهی.
    backup_ids = Column(Text, default="")

    user = relationship("User", back_populates="services")
    panel = relationship("Panel")
    plan = relationship("Plan")

    @property
    def active_backup_ids(self) -> list:
        ids = []
        for part in (self.backup_ids or "").split(","):
            part = part.strip()
            if part.isdigit():
                v = int(part)
                if v not in ids:
                    ids.append(v)
        return ids


class SubBackup(Base):
    """یک منبع بک‌آپ شخصیِ کانفیگ که ادمین می‌سازد و بعد می‌تواند آن را (به
    دلخواه) به سرویس‌های مشخصی وصل کند — کانفیگ‌های آن هنگام ساخت ساب هوشمند
    به کانفیگ‌های همان سرویس اضافه می‌شوند. دو نوع منبع دارد: یک لینک ساب
    زنده («url») که هر بار خوانده و دیکد می‌شود، یا متن خام کانفیگ‌ها
    («raw») که مستقیماً در دیتابیس ذخیره شده است."""
    __tablename__ = "sub_backups"

    id = Column(Integer, primary_key=True)
    name = Column(String(64), default="")
    source_type = Column(String(16), default="url")  # "url" | "raw"
    source_url = Column(Text, default="")
    raw_configs = Column(Text, default="")
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=now)


class TrafficSnapshot(Base):
    """عکس‌لحظه‌ی دوره‌ای مصرف هر سرویس — برای رسم نمودار روند روزانه در
    صفحه‌ی وب ساب هوشمند. با یک جاب زمان‌بندی‌شده (app/scheduler.py) پر
    می‌شود؛ جدول کاملاً جدید است و به هیچ داده‌ی قدیمی دست نمی‌زند."""
    __tablename__ = "traffic_snapshots"

    id = Column(Integer, primary_key=True)
    service_id = Column(Integer, ForeignKey("services.id"), index=True)
    taken_at = Column(DateTime, default=now, index=True)
    up = Column(BigInteger, default=0)
    down = Column(BigInteger, default=0)


class Transaction(Base):
    __tablename__ = "transactions"
    # شناسه‌ی خارجیِ یکتای پرداخت (charge_id استارز / هش TON / هش فیش) به‌ازای
    # هر kind فقط یک بار ثبت می‌شود — ستون idempotency پرداخت‌ها. NULL یعنی
    # «شناسه‌ی خارجی ندارد» و در ایندکس یکتا با بقیه برخورد نمی‌کند.
    __table_args__ = (
        Index("uq_transactions_kind_external_ref", "kind", "external_ref",
              unique=True),
    )

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    amount = Column(Float, default=0.0)
    kind = Column(String(16), default="wallet")
    status = Column(String(16), default="approved")
    description = Column(Text, default="")
    receipt_file_id = Column(String(512), default="")
    ton_amount = Column(Float, default=0.0)
    # charge_id تلگرام می‌تواند از ۳۲ کاراکتر بلندتر باشد؛ ستون پهن‌تر شد تا
    # روی MySQL بریده نشود (refund به مقدار کامل نیاز دارد).
    pay_code = Column(String(128), default="", index=True)
    external_ref = Column(String(191), nullable=True, default=None, index=True)
    created_at = Column(DateTime, default=now)

    user = relationship("User", back_populates="transactions")


class DiscountCode(Base):
    __tablename__ = "discount_codes"

    id = Column(Integer, primary_key=True)
    code = Column(String(64), unique=True, index=True)
    percent = Column(Integer, default=0)
    max_uses = Column(Integer, default=0)
    used = Column(Integer, default=0)
    expire_at = Column(DateTime, nullable=True)
    is_active = Column(Boolean, default=True)


class Ticket(Base):
    __tablename__ = "tickets"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    subject = Column(String(255), default="")
    status = Column(String(16), default="open")
    created_at = Column(DateTime, default=now)

    messages = relationship("TicketMessage", back_populates="ticket", cascade="all, delete-orphan")


class TicketMessage(Base):
    __tablename__ = "ticket_messages"

    id = Column(Integer, primary_key=True)
    ticket_id = Column(Integer, ForeignKey("tickets.id", ondelete="CASCADE"))
    sender = Column(String(8), default="user")
    text = Column(Text, default="")
    created_at = Column(DateTime, default=now)

    ticket = relationship("Ticket", back_populates="messages")


class BotText(Base):
    __tablename__ = "bot_texts"

    id = Column(Integer, primary_key=True)
    key = Column(String(64), index=True)
    lang = Column(String(5), default="fa")
    value = Column(Text, default="")
    __table_args__ = (UniqueConstraint("key", "lang"),)


class Setting(Base):
    __tablename__ = "settings"

    id = Column(Integer, primary_key=True)
    key = Column(String(64), unique=True, index=True)
    value = Column(Text, default="")


class Log(Base):
    __tablename__ = "logs"

    id = Column(Integer, primary_key=True)
    actor_id = Column(BigInteger, index=True)
    action = Column(String(64))
    detail = Column(Text, default="")
    created_at = Column(DateTime, default=now)
