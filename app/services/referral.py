# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""منطق زیرمجموعه‌گیری (نسخه v3).

سه منبع پاداش:

  ۱) هدیه‌ی خوش‌آمد: مقداری گیگ رایگان (در User.free_gb) به محض اولین /start هر کاربر.
  ۲) پاداش هر رفرال: مقداری گیگ رایگان به معرّف، به‌ازای هر زیرمجموعه‌ای که عضویتش در
     کانال تأیید شود (بدون نیاز به خرید) — تکرارپذیر و نامحدود، یک‌بار به‌ازای هر زیرمجموعه.
  ۳) پاداش پلکانی: یک سرویس واقعی «نامحدود» به مدت milestone_days() روز، به‌صورت خودکار
     روی پنل برای معرّف ساخته می‌شود، به‌ازای هر milestone_size() زیرمجموعه‌ای که حداقل
     یک خرید (هر مبلغی) انجام داده باشند — تکرارپذیر، غیرقابل‌برگشت.

پاداش‌های (۲) و (۳) مستقل از هم محاسبه می‌شوند.
"""
from __future__ import annotations

import logging
import math
from typing import List, Optional, Tuple

from app.database.db import get_session, get_setting
from app.database.models import User
from app.services import wallet
from app.services.settings_store import get_force_channels

log = logging.getLogger(__name__)

# مقادیر پیش‌فرض (قابل تنظیم از جدول settings / پنل مدیریت)
DEFAULT_WELCOME_GB = 1
DEFAULT_PER_REFERRAL_GB = 2
DEFAULT_MILESTONE_SIZE = 5
DEFAULT_MILESTONE_DAYS = 30  # مدت سرویس نامحدود پاداش پلکانی (روز)


def _int_setting(key: str, default: int) -> int:
    try:
        value = float(get_setting(key, str(default)))
    except Exception:
        return default
    return int(value) if math.isfinite(value) else default


def welcome_gb() -> int:
    return max(0, _int_setting("referral_welcome_gb", DEFAULT_WELCOME_GB))


def per_referral_gb() -> int:
    return max(0, _int_setting("referral_per_referral_gb", DEFAULT_PER_REFERRAL_GB))


def milestone_size() -> int:
    return max(1, _int_setting("referral_milestone_size", DEFAULT_MILESTONE_SIZE))


def milestone_days() -> int:
    """مدت (روز) سرویس نامحدود رایگانی که به‌عنوان پاداش پلکانی صادر می‌شود."""
    return min(3650, max(1, _int_setting("referral_milestone_days", DEFAULT_MILESTONE_DAYS)))


async def _is_member_all(bot, user_id: int) -> bool:
    """آیا کاربر عضو همه‌ی کانال‌های جوین اجباری هست؟

    اگر هیچ کانالی تنظیم نشده باشد، شرط عضویت برقرار تلقی می‌شود. برای پاداش، در صورت خطا
    محتاطانه False برمی‌گردانیم تا پاداش فقط با عضویت قطعی صادر شود.
    """
    channels = get_force_channels()
    if not channels:
        return True
    for ch in channels:
        try:
            m = await bot.get_chat_member(f"@{ch}", user_id)
            if m.status not in ("member", "administrator", "creator"):
                return False
        except Exception:
            return False
    return True


def _claim_flag(tg_id: int, column) -> bool:
    """پرچم «پاداش داده شد» را اتمیک از False/NULL به True می‌برد.

    فقط یک فراخوانی هم‌زمان rowcount=1 می‌گیرد و حق پرداخت پیدا می‌کند؛
    بقیه False می‌گیرند. این جلوی پرداخت دوباره در race (مثلاً دو /start
    هم‌زمان یا دابل‌کلیک) را می‌گیرد.
    """
    from sqlalchemy import or_, update

    with get_session() as s:
        res = s.execute(
            update(User)
            .where(User.tg_id == tg_id,
                   or_(column.is_(False), column.is_(None)))
            .values({column.key: True})
        )
        return (res.rowcount or 0) > 0


def _release_flag(tg_id: int, column) -> None:
    """برگرداندن پرچم claim وقتی پرداخت بعد از claim شکست خورد."""
    from sqlalchemy import update

    with get_session() as s:
        s.execute(
            update(User)
            .where(User.tg_id == tg_id, column.is_(True))
            .values({column.key: False})
        )


# ============ ۱) هدیه‌ی خوش‌آمد ============
def grant_welcome_gb(tg_id: int) -> int:
    """افزودن هدیه‌ی خوش‌آمد (۱ گیگ) به کاربر تازه‌ساخته‌شده، فقط یک‌بار.

    خروجی: مقدار گیگ اعطاشده (۰ اگر قبلاً داده شده یا غیرفعال).
    """
    gb = welcome_gb()
    if gb <= 0:
        return 0
    if not _claim_flag(tg_id, User.welcome_gb_granted):
        return 0
    if not wallet.add_free_gb(tg_id, gb, description="هدیه‌ی خوش‌آمد"):
        _release_flag(tg_id, User.welcome_gb_granted)
        return 0
    return gb


# ============ ۲) پاداش هر رفرال (با تأیید عضویت کانال) ============
async def grant_referral_signup_gb(bot, new_user_tg_id: int) -> Optional[Tuple[int, int]]:
    """وقتی عضویت یک زیرمجموعه‌ی جدید در کانال تأیید شد، ۲ گیگ به معرّفش بده (یک‌بار).

    خروجی: (referrer_tg_id, gb) اگر پاداش داده شد، وگرنه None.
    """
    gb = per_referral_gb()
    if gb <= 0:
        return None
    with get_session() as s:
        nu = s.query(User).filter_by(tg_id=new_user_tg_id).first()
        if not nu or not nu.referrer_id or nu.referral_signup_gb_granted:
            return None
        if nu.referrer_id == new_user_tg_id:
            return None  # خودرفرالی پاداش ندارد
        referrer_tg = nu.referrer_id
        ref = s.query(User).filter_by(tg_id=referrer_tg).first()
        if not ref:
            return None
    # تأیید عضویت کانالِ زیرمجموعه‌ی جدید (شرط لازم این پاداش)
    if not await _is_member_all(bot, new_user_tg_id):
        return None
    # claim اتمیک: فقط یک فراخوانی هم‌زمان حق پرداخت پیدا می‌کند
    if not _claim_flag(new_user_tg_id, User.referral_signup_gb_granted):
        return None
    if not wallet.add_free_gb(referrer_tg, gb,
                              description=f"پاداش رفرال (زیرمجموعه {new_user_tg_id})"):
        _release_flag(new_user_tg_id, User.referral_signup_gb_granted)
        return None
    return (referrer_tg, gb)


# ============ ۳) پاداش پلکانی (سرویس نامحدود رایگان هر ۵ نفر واجد شرط) ============
def record_purchase_total(tg_id: int, amount: float) -> None:
    """افزودن مبلغ خرید به مجموع خرید کاربر (برای ارزیابی آستانه‌ی واجد شرط پلکانی)."""
    if not wallet.is_valid_positive_amount(amount):
        return
    from sqlalchemy import func, update

    with get_session() as s:
        s.execute(
            update(User)
            .where(User.tg_id == tg_id)
            .values(total_purchased=func.coalesce(User.total_purchased, 0)
                    + float(amount))
        )


async def evaluate_milestone_after_purchase(bot, buyer_tg_id: int,
                                            purchase_amount: float) -> List[dict]:
    """پس از هر خرید موفق فراخوانی شود.

    ۱) مجموع خرید خریدار را به‌روز می‌کند.
    ۲) اگر خریدار معرّف دارد و به آستانه رسیده و عضو کانال است، او را «واجد شرط» می‌کند.
    ۳) برای معرّف، پاداش‌های سررسیدشده را به‌صورت سرویس نامحدود واقعی روی پنل می‌سازد.

    خروجی: لیست دیکشنری‌های نتیجه‌ی سرویس‌های تازه‌ساخته‌شده برای معرّف. خالی اگر
    چیزی صادر نشد.
    """
    record_purchase_total(buyer_tg_id, purchase_amount)

    with get_session() as s:
        buyer = s.query(User).filter_by(tg_id=buyer_tg_id).first()
        if not buyer or not buyer.referrer_id:
            return []
        if buyer.referrer_id == buyer_tg_id:
            return []  # خودرفرالی واجد شرط پلکانی نمی‌شود
        already_qualified = bool(buyer.referral_qualified)
        total_purchased = buyer.total_purchased or 0
        referrer_tg = buyer.referrer_id

    # واجدشرط‌شدن فقط با داشتن حداقل یک خرید (بدون حداقل مبلغ، بدون شرط عضویت کانال)
    if not already_qualified and total_purchased > 0:
        # claim اتمیک واجدشرط‌شدن (فقط یک‌بار به‌ازای هر زیرمجموعه)
        _claim_flag(buyer_tg_id, User.referral_qualified)
        already_qualified = True

    if not already_qualified:
        return []

    return await _issue_due_milestone_rewards(bot, referrer_tg)


async def _issue_due_milestone_rewards(bot, referrer_tg: int) -> List[dict]:
    """صدور پاداش‌های پلکانیِ سررسیدشده برای یک معرّف: به‌ازای هر milestone_size()
    زیرمجموعه‌ی واجد شرط، یک سرویس واقعی «نامحدود» به مدت milestone_days() روز
    روی پنل ساخته می‌شود (نه گیگ رایگان).

    خروجی: لیست دیکشنری‌های نتیجه‌ی create_reward_service (شامل sub_link و ...)
    برای هر سرویسِ تازه‌صادرشده.
    """
    size = milestone_size()
    days = milestone_days()
    granted: List[dict] = []
    # ایمپورت تأخیری برای جلوگیری از هرگونه وابستگی حلقوی احتمالی
    from app.services.provisioning import create_reward_service
    from sqlalchemy import func, update

    while True:
        with get_session() as s:
            ref = s.query(User).filter_by(tg_id=referrer_tg).first()
            if not ref:
                return granted
            qualified = (s.query(User)
                         .filter(User.referrer_id == referrer_tg,
                                 User.referral_qualified.is_(True))
                         .count())
            issued = ref.referral_rewards_issued or 0
        if qualified // size <= issued:
            return granted

        # claim اتمیک قبل از ساخت سرویس: شمارنده فقط اگر هنوز همان مقدار
        # خوانده‌شده باشد +1 می‌شود (CAS). دو ارزیابی هم‌زمان نمی‌توانند
        # یک پاداش را دوبار صادر کنند؛ بازنده rowcount=0 می‌گیرد و حلقه
        # را با مقدار تازه ادامه می‌دهد.
        with get_session() as s:
            res = s.execute(
                update(User)
                .where(User.tg_id == referrer_tg,
                       func.coalesce(User.referral_rewards_issued, 0) == issued)
                .values(referral_rewards_issued=issued + 1)
            )
            claimed = (res.rowcount or 0) > 0
        if not claimed:
            continue

        try:
            result = await create_reward_service(referrer_tg, gb=0, days=days,
                                                 label="referral-milestone")
        except Exception:
            log.exception("Failed to issue milestone reward service for %s", referrer_tg)
            # آزادسازی claim تا در خرید بعدی دوباره تلاش شود
            with get_session() as s:
                s.execute(
                    update(User)
                    .where(User.tg_id == referrer_tg,
                           User.referral_rewards_issued == issued + 1)
                    .values(referral_rewards_issued=issued)
                )
            break
        granted.append(result)
    return granted


# ============ آمار برای UI ============
def referral_stats(tg_id: int) -> dict:
    """آمار زیرمجموعه‌گیری یک کاربر برای نمایش در UI."""
    with get_session() as s:
        me = s.query(User).filter_by(tg_id=tg_id).first()
        total = s.query(User).filter_by(referrer_id=tg_id).count()
        members = (s.query(User)
                   .filter(User.referrer_id == tg_id,
                           User.referral_signup_gb_granted.is_(True))
                   .count())
        qualified = (s.query(User)
                     .filter(User.referrer_id == tg_id,
                             User.referral_qualified.is_(True))
                     .count())
        free_gb_balance = (me.free_gb or 0.0) if me else 0.0
        rewards_issued = (me.referral_rewards_issued or 0) if me else 0
        welcome_granted = bool(me and me.welcome_gb_granted)

    size = milestone_size()
    progress = qualified % size
    remaining = (size - progress) if progress else (0 if qualified else size)

    # مجموع گیگ رایگان «کسب‌شده» (پیش از مصرف) — پاداش پلکانی دیگر گیگ نیست، سرویس واقعیه
    earned_welcome = welcome_gb() if welcome_granted else 0
    earned_referrals = members * per_referral_gb()
    earned_total = earned_welcome + earned_referrals

    return {
        "total": total,
        "members": members,
        "qualified": qualified,
        "rewards_issued": rewards_issued,
        "free_gb_balance": free_gb_balance,
        "earned_welcome": earned_welcome,
        "earned_referrals": earned_referrals,
        "earned_total": earned_total,
        "size": size,
        "reward_days": milestone_days(),
        "per_referral_gb": per_referral_gb(),
        "progress": progress,
        "remaining": remaining,
    }


def progress_bar(progress: int, size: int, filled: str = "▓", empty: str = "░") -> str:
    """نوار پیشرفت متنی، مثل ▓▓▓░░ برای ۳ از ۵."""
    size = max(1, size)
    progress = max(0, min(size, progress))
    return filled * progress + empty * (size - progress)
