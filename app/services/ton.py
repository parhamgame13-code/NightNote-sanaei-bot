# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""تأیید خودکار پرداخت TON روی بلاکچین.

روش کار:
  1. هنگام انتخاب TON، یک تراکنش pending با کد یکتا (pay_code) و مبلغ TON موردانتظار ساخته می‌شود.
  2. کاربر باید همان مبلغ TON را به آدرس کیف‌پول، همراه با «کامنت/memo = pay_code» ارسال کند.
  3. این ماژول تراکنش‌های ورودی آدرس را از toncenter می‌خواند و در صورت یافتن
     تراکنشی با همان کامنت و مبلغ کافی (با تلورانس)، پرداخت را خودکار تأیید و کیف‌پول را شارژ می‌کند.

toncenter عمومی است؛ TONCENTER_API_KEY فقط برای سقف نرخ بالاتر لازم است.
"""
from __future__ import annotations

import datetime as dt
import random
import string
from typing import List, Optional

import aiohttp

from app.config import settings
from app.database.db import get_session
from app.database.models import Transaction, User
from app.services.settings_store import get_biz


def _random_code() -> str:
    return "TON" + "".join(random.choices(string.ascii_uppercase + string.digits, k=6))


def gen_pay_code() -> str:
    """کد یکتای کوتاه برای استفاده به‌عنوان کامنت تراکنش Gram (شبکه‌ی TON).

    یکتایی در سطح دیتابیس هم بررسی می‌شود (نه فقط شانسی) تا دو تراکنش هرگز
    کد مشترک نگیرند و پرداخت یک کاربر اشتباهی به تراکنش دیگری تطبیق داده نشود.
    """
    for _ in range(20):
        code = _random_code()
        with get_session() as s:
            exists = s.query(Transaction).filter_by(pay_code=code).first()
        if not exists:
            return code
    # اگر باز هم برخورد داشت (عملاً غیرممکن)، یک کد بلندتر بساز
    return _random_code() + "".join(random.choices(string.digits, k=4))


def _headers() -> dict:
    h = {"Accept": "application/json"}
    if settings.TONCENTER_API_KEY:
        h["X-API-Key"] = settings.TONCENTER_API_KEY
    return h


async def get_incoming(address: str, limit: int = 40) -> List[dict]:
    """لیست تراکنش‌های ورودی اخیر یک آدرس TON (مبلغ به TON، کامنت، هش)."""
    base = settings.TON_API_BASE.rstrip("/")
    url = f"{base}/getTransactions"
    params = {"address": address, "limit": str(limit), "archival": "true"}
    timeout = aiohttp.ClientTimeout(total=15)
    out: List[dict] = []
    async with aiohttp.ClientSession(timeout=timeout) as s:
        async with s.get(url, params=params, headers=_headers()) as resp:
            data = await resp.json(content_type=None)
    if not isinstance(data, dict) or not data.get("ok"):
        return out
    for tx in data.get("result", []):
        in_msg = tx.get("in_msg") or {}
        val = in_msg.get("value")
        if not val:
            continue
        try:
            ton = int(val) / 1e9
        except (ValueError, TypeError):
            continue
        if ton <= 0:
            continue  # تراکنش خروجی/صفر را نادیده بگیر
        comment = (in_msg.get("message") or "").strip()
        h = (tx.get("transaction_id") or {}).get("hash", "")
        out.append({"ton": ton, "comment": comment, "hash": h, "utime": tx.get("utime", 0)})
    return out


async def verify_payment(tx_id: int) -> Optional[dict]:
    """بررسی یک تراکنش TON در انتظار و در صورت تطابق روی بلاکچین، تأیید و شارژ کیف‌پول."""
    with get_session() as s:
        tx = s.query(Transaction).filter_by(id=tx_id).first()
        if not tx or tx.status != "pending" or tx.kind != "ton":
            return None
        expected = tx.ton_amount or 0.0
        code = tx.pay_code or ""
    addr = get_biz("ton_wallet")
    if not addr or expected <= 0 or not code:
        return None

    tol_factor = 1.0 - (settings.TON_TOLERANCE_PCT / 100.0)
    try:
        incoming = await get_incoming(addr)
    except Exception:
        return None

    match = None
    for inc in incoming:
        if inc["comment"] == code and inc["ton"] >= expected * tol_factor:
            match = inc
            break
    if not match:
        return None

    # تأیید و اعتباردهی (از همان منطق تأیید فیش استفاده می‌کنیم)
    from app.services import wallet
    res = wallet.approve_transaction(tx_id)
    if res:
        # ثبت هش تراکنش روی توضیحات برای ردگیری
        with get_session() as s:
            t = s.query(Transaction).filter_by(id=tx_id).first()
            if t:
                t.description = (t.description or "") + f" | TON tx: {match['hash']}"
        res["hash"] = match["hash"]
        res["ton"] = match["ton"]
    return res


async def poll_pending(bot=None) -> int:
    """بررسی دوره‌ای همه‌ی پرداخت‌های TON در انتظار (برای زمان‌بند). خروجی: تعداد تأییدشده."""
    with get_session() as s:
        pend = s.query(Transaction).filter_by(kind="ton", status="pending").all()
        rows = [(t.id, t.user_id, t.created_at) for t in pend]
        user_map = {u.id: u.tg_id for u in s.query(User).all()}

    now = dt.datetime.now(dt.timezone.utc)
    approved = 0
    for tid, uid, created in rows:
        c = created
        if c and c.tzinfo is None:
            c = c.replace(tzinfo=dt.timezone.utc)
        # انقضای پرداخت‌های خیلی قدیمی
        if c and (now - c).total_seconds() > settings.TON_PENDING_MAX_HOURS * 3600:
            with get_session() as s:
                t = s.query(Transaction).filter_by(id=tid).first()
                if t and t.status == "pending":
                    t.status = "rejected"
            continue
        try:
            res = await verify_payment(tid)
        except Exception:
            res = None
        if res:
            approved += 1
            tg = user_map.get(uid)
            if tg and bot:
                try:
                    await bot.send_message(
                        tg,
                        f"✅ پرداخت Gram شما به‌صورت خودکار تأیید شد.\n"
                        f"{int(res['amount']):,} تومان به کیف پول شما اضافه شد.",
                    )
                except Exception:
                    pass
    return approved
