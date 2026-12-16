# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""تأیید خودکار پرداخت TON روی بلاکچین.

روش کار:
  1. هنگام انتخاب TON، یک تراکنش pending با کد یکتا و غیرقابل‌حدس (pay_code)
     و مبلغ TON موردانتظار ساخته می‌شود.
  2. کاربر باید دقیقاً همان مبلغ (یا بیشتر) را به آدرس کیف‌پول، همراه با
     «کامنت/memo = pay_code» ارسال کند — تطبیق کامنت و مبلغ سخت‌گیرانه است
     (کم‌پرداختی با تلورانس قبول نمی‌شود).
  3. این ماژول تراکنش‌های ورودی آدرس را از toncenter می‌خواند و با صفحه‌بندی
     (cursor از lt/hash) تا چند صد تراکنش عقب می‌رود، نه فقط ۴۰ تای آخر.
  4. هش تراکنش بلاکچین در external_ref ثبت و یکتاست؛ یک واریز هرگز دو بار
     یا برای دو سفارش اعتبار نمی‌دهد.

toncenter عمومی است؛ TONCENTER_API_KEY فقط برای سقف نرخ بالاتر لازم است.
"""
from __future__ import annotations

import datetime as dt
import secrets
import string
from typing import List, Optional

import aiohttp
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError

from app.config import settings
from app.database.db import get_session
from app.database.models import Transaction, User
from app.services.settings_store import get_biz

_CODE_ALPHABET = string.ascii_uppercase + string.digits
_CODE_BODY_LEN = 12  # + پیشوند TON = ۱۵ کاراکتر، با secrets (نه random)


def _random_code() -> str:
    return "TON" + "".join(secrets.choice(_CODE_ALPHABET)
                           for _ in range(_CODE_BODY_LEN))


def gen_pay_code() -> str:
    """کد یکتا و غیرقابل‌حدس برای کامنت تراکنش Gram (شبکه‌ی TON).

    با ماژول secrets ساخته می‌شود (۱۲ کاراکتر از الفبای ۳۶تایی ≈ ۶۲ بیت
    آنتروپی) و یکتایی‌اش در دیتابیس هم بررسی می‌شود تا دو تراکنش هرگز کد
    مشترک نگیرند و پرداخت یک کاربر به تراکنش دیگری تطبیق داده نشود.
    """
    for _ in range(20):
        code = _random_code()
        with get_session() as s:
            exists = s.query(Transaction).filter_by(pay_code=code).first()
        if not exists:
            return code
    # عملاً غیرممکن؛ کد بلندتر با همان منبع امن
    return _random_code() + "".join(secrets.choice(string.digits)
                                    for _ in range(6))


def _headers() -> dict:
    h = {"Accept": "application/json"}
    if settings.TONCENTER_API_KEY:
        h["X-API-Key"] = settings.TONCENTER_API_KEY
    return h


def parse_incoming_page(data) -> List[dict]:
    """parse پاسخ getTransactions toncenter به لیست واریزهای ورودی.

    هر آیتم: {ton, nano, comment, hash, lt, utime}. مبلغ با عدد صحیح
    نانوTON نگه داشته می‌شود تا مقایسه‌ی مبلغ دقیق و بدون خطای float باشد.
    """
    out: List[dict] = []
    if not isinstance(data, dict) or not data.get("ok"):
        return out
    for tx in data.get("result") or []:
        if not isinstance(tx, dict):
            continue
        in_msg = tx.get("in_msg") or {}
        val = in_msg.get("value")
        if not val:
            continue
        try:
            nano = int(val)
        except (ValueError, TypeError):
            continue
        if nano <= 0:
            continue  # تراکنش خروجی/صفر را نادیده بگیر
        tid = tx.get("transaction_id") or {}
        out.append({
            "ton": nano / 1e9,
            "nano": nano,
            "comment": (in_msg.get("message") or "").strip(),
            "hash": tid.get("hash", "") or "",
            "lt": tid.get("lt", "") or "",
            "utime": tx.get("utime", 0) or 0,
        })
    return out


def ton_to_nano(ton_amount: float) -> int:
    """مبلغ TON موردانتظار به نانوTON (گرد به نزدیک‌ترین نانو)."""
    return int(round(float(ton_amount) * 1e9))


def is_strict_match(inc: dict, code: str, expected_nano: int,
                    min_utime: int = 0) -> bool:
    """تطبیق سخت‌گیرانه‌ی یک واریز با سفارش: کامنت دقیقاً برابر کد، مبلغ
    حداقل مبلغ موردانتظار (کم‌پرداختی قبول نیست)، و واریز بعد از ساخت
    سفارش (با کمی حاشیه‌ی ساعت) انجام شده باشد."""
    if not code or expected_nano <= 0:
        return False
    if inc.get("comment") != code:
        return False
    if int(inc.get("nano") or 0) < expected_nano:
        return False
    if min_utime and int(inc.get("utime") or 0) < min_utime:
        return False
    return bool(inc.get("hash"))


async def get_incoming(address: str, limit: int = 40,
                       max_pages: int = 25,
                       min_utime: int = 0) -> List[dict]:
    """تراکنش‌های ورودی یک آدرس TON با صفحه‌بندی cursor (lt/hash).

    toncenter در هر درخواست حداکثر `limit` تراکنش می‌دهد؛ برای رسیدن به
    واریزهای قدیمی‌تر از صفحه‌ی اول، با lt/hash آخرین تراکنش صفحه‌ی قبل
    صفحه‌ی بعد گرفته می‌شود (تکراری‌ها با هش حذف می‌شوند). اگر min_utime
    داده شود، وقتی صفحه‌ای کاملاً قدیمی‌تر از آن شد صفحه‌بندی متوقف
    می‌شود. سقف max_pages جلوی حلقه‌ی بی‌نهایت/فشار به API را می‌گیرد.
    """
    base = settings.TON_API_BASE.rstrip("/")
    url = f"{base}/getTransactions"
    timeout = aiohttp.ClientTimeout(total=15)
    out: List[dict] = []
    seen_hashes: set[str] = set()
    cursor_lt = ""
    cursor_hash = ""
    async with aiohttp.ClientSession(timeout=timeout) as s:
        for _page in range(max(1, max_pages)):
            params = {"address": address, "limit": str(limit),
                      "archival": "true"}
            if cursor_lt and cursor_hash:
                params["lt"] = str(cursor_lt)
                params["hash"] = cursor_hash
            async with s.get(url, params=params, headers=_headers()) as resp:
                data = await resp.json(content_type=None)
            page = parse_incoming_page(data)
            if not page:
                break
            new_items = [tx for tx in page
                         if tx["hash"] and tx["hash"] not in seen_hashes]
            for tx in new_items:
                seen_hashes.add(tx["hash"])
                out.append(tx)
            last = page[-1]
            # صفحه‌ی ناقص یعنی به انتهای تاریخچه رسیدیم؛ نبود آیتم جدید یا
            # ثابت ماندن cursor یعنی API جلوتر نمی‌رود.
            if len(page) < limit or not new_items:
                break
            if last["lt"] == cursor_lt and last["hash"] == cursor_hash:
                break
            if min_utime and all(int(tx["utime"] or 0) < min_utime
                                 for tx in page):
                break
            cursor_lt, cursor_hash = last["lt"], last["hash"]
            if not cursor_lt or not cursor_hash:
                break
    return out


async def verify_payment(tx_id: int) -> Optional[dict]:
    """بررسی یک تراکنش TON در انتظار و در صورت تطابق روی بلاکچین، تأیید و شارژ کیف‌پول."""
    with get_session() as s:
        tx = s.query(Transaction).filter_by(id=tx_id).first()
        if not tx or tx.status != "pending" or tx.kind != "ton":
            return None
        expected = tx.ton_amount or 0.0
        code = tx.pay_code or ""
        created = tx.created_at
    addr = get_biz("ton_wallet")
    if not addr or expected <= 0 or not code:
        return None

    # واریز باید بعد از ساخت سفارش باشد (۵ دقیقه حاشیه برای اختلاف ساعت).
    min_utime = 0
    if created is not None:
        c = created if created.tzinfo else created.replace(
            tzinfo=dt.timezone.utc)
        min_utime = int(c.timestamp()) - 300

    expected_nano = ton_to_nano(expected)
    try:
        incoming = await get_incoming(addr, min_utime=min_utime)
    except Exception:
        return None

    match = None
    for inc in incoming:
        if is_strict_match(inc, code, expected_nano, min_utime):
            match = inc
            break
    if not match:
        return None

    # اول هش بلاکچین را روی همین تراکنش «رزرو» کن: ایندکس یکتای
    # (kind, external_ref) تضمین می‌کند همین واریز برای سفارش دیگری هم
    # اعتبار ندهد. اگر هش قبلاً مصرف شده باشد، هیچ اعتباری داده نمی‌شود.
    ref = f"ton:{match['hash']}"[:191]
    try:
        with get_session() as s:
            res = s.execute(
                update(Transaction)
                .where(Transaction.id == tx_id,
                       Transaction.status == "pending",
                       Transaction.external_ref.is_(None))
                .values(external_ref=ref)
            )
            if (res.rowcount or 0) == 0:
                return None  # هم‌زمان پردازش شده یا دیگر pending نیست
    except IntegrityError:
        return None  # این هش قبلاً برای تراکنش دیگری ثبت شده

    # تأیید و اعتباردهی (اتمیک، از همان منطق تأیید فیش)
    from app.services import wallet
    res = wallet.approve_transaction(tx_id)
    if res:
        with get_session() as s:
            t = s.query(Transaction).filter_by(id=tx_id).first()
            if t and match["hash"] not in (t.description or ""):
                t.description = (t.description or "") + \
                    f" | TON tx: {match['hash']}"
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
