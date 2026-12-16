"""Batch 3+4 tests: payments hardening + admin/access.

Self-contained: dummy env + a throwaway SQLite DB are set up before any
app import. No network, no real secrets.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import os
import sqlite3
import subprocess
import sys
import tempfile
import time

# ── dummy env BEFORE importing app modules ──
_TMP = tempfile.mkdtemp(prefix="b34-tests-")
os.environ.setdefault("BOT_TOKEN", "123456:dummy-test-token")
os.environ.setdefault("ADMIN_IDS", "111")
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP}/test.db"
if not os.environ.get("ENCRYPTION_KEY"):
    from cryptography.fernet import Fernet
    os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()

import pytest  # noqa: E402

from app.database.db import get_session, init_db  # noqa: E402
from app.database.models import Transaction, User  # noqa: E402
from app.handlers import admin as admin_handlers  # noqa: E402
from app.handlers import payments  # noqa: E402
from app.keyboards.menus import (categories_kb, category_callback_data,  # noqa: E402
                                 resolve_category_callback)
from app.middlewares.guard import (ForceJoinMiddleware,  # noqa: E402
                                   member_status_joined,
                                   not_joined_channels,
                                   valid_force_channels)
from app.services import ton  # noqa: E402
from app.utils import premium_emoji  # noqa: E402
from app.utils.crypto import (DecryptionError, EncryptionKeyError,  # noqa: E402
                              decrypt_str, encrypt_str, load_fernet)
from app.utils.helpers import parse_amount, parse_int_in_range  # noqa: E402
from app.utils.i18n import _safe_format, normalize_lang  # noqa: E402

init_db()

# Derive the owner from settings so the file also passes when the whole
# suite shares one process/env (another test module may import first).
from app.config import settings as _settings  # noqa: E402

OWNER_ID = _settings.ADMIN_IDS[0]
SUPPORT_ID = 987_222_001
USER_ID = 987_333_001
FULL_ID = 987_444_001


@pytest.fixture(scope="module", autouse=True)
def seed_users():
    with get_session() as s:
        for tg_id, role, is_admin in (
                (OWNER_ID, "", True), (SUPPORT_ID, "support", True),
                (USER_ID, "", False), (FULL_ID, "full", True)):
            u = s.query(User).filter_by(tg_id=tg_id).first()
            if not u:
                s.add(User(tg_id=tg_id, admin_role=role, is_admin=is_admin,
                           balance=0))
            elif tg_id != OWNER_ID:
                u.admin_role = role
                u.is_admin = is_admin
                u.is_banned = False
    yield


def _balance(tg_id: int) -> float:
    with get_session() as s:
        return s.query(User).filter_by(tg_id=tg_id).first().balance or 0


# ─────────────────── Stars payload / validation ───────────────────

def test_stars_payload_roundtrip_and_validation():
    payload = payments._stars_payload(50_000, 25, issued_at=1_000_000)
    ok, reason, parsed = payments.validate_stars_invoice(
        payload, "XTR", 25, now=1_000_100)
    assert ok and reason == ""
    assert parsed == {"toman": 50_000, "stars": 25, "issued_at": 1_000_000}


def test_stars_legacy_payload_rejected():
    for legacy in ("topup:50000", "topup:50000:25", "topup:0:25:1000",
                   "topup:50000:0:1000", "other:1:2:3", "", "topup:a:b:c"):
        ok, reason, _ = payments.validate_stars_invoice(
            legacy, "XTR", 25, now=1_000_100)
        assert not ok, legacy


def test_stars_amount_and_currency_must_match_exactly():
    payload = payments._stars_payload(50_000, 25, issued_at=1_000_000)
    assert not payments.validate_stars_invoice(
        payload, "XTR", 24, now=1_000_100)[0]      # underpay
    assert not payments.validate_stars_invoice(
        payload, "XTR", 26, now=1_000_100)[0]      # overpay/mismatch
    assert not payments.validate_stars_invoice(
        payload, "USD", 25, now=1_000_100)[0]      # wrong currency


def test_stars_invoice_expires():
    issued = 1_000_000
    payload = payments._stars_payload(50_000, 25, issued_at=issued)
    fresh = issued + payments.STARS_INVOICE_TTL_SEC - 1
    stale = issued + payments.STARS_INVOICE_TTL_SEC + 1
    assert payments.validate_stars_invoice(payload, "XTR", 25, now=fresh)[0]
    ok, reason, _ = payments.validate_stars_invoice(
        payload, "XTR", 25, now=stale)
    assert not ok and reason == "invoice_expired"
    # future-dated payload (clock tampering) also rejected
    assert not payments.validate_stars_invoice(
        payload, "XTR", 25, now=issued - 10_000)[0]


def test_stars_credit_is_idempotent_per_charge_id():
    before = _balance(USER_ID)
    tx1 = payments._credit_stars_once(USER_ID, 10_000, "charge-aaa", 5)
    tx2 = payments._credit_stars_once(USER_ID, 10_000, "charge-aaa", 5)
    assert tx1 is not None and tx2 is None
    assert _balance(USER_ID) == before + 10_000
    # a different charge credits again
    tx3 = payments._credit_stars_once(USER_ID, 10_000, "charge-bbb", 5)
    assert tx3 is not None and tx3 != tx1
    assert _balance(USER_ID) == before + 20_000


def test_stars_refund_decision_blocks_spent_balance():
    ok, _ = payments.stars_refund_decision("stars", "approved", 5_000, 10_000)
    assert not ok  # spent: never floor-at-0 and keep the service
    ok, _ = payments.stars_refund_decision("stars", "approved", 10_000, 10_000)
    assert ok
    assert not payments.stars_refund_decision("card", "approved", 99_999, 1)[0]
    assert not payments.stars_refund_decision("stars", "refunded", 99_999, 1)[0]
    assert not payments.stars_refund_decision("stars", "pending", 99_999, 1)[0]


# ─────────────────── Card receipts ───────────────────

def test_receipt_external_ref_stable_and_unique():
    a = payments.receipt_external_ref("file-unique-1")
    assert a == payments.receipt_external_ref("file-unique-1")
    assert a != payments.receipt_external_ref("file-unique-2")
    assert "file-unique-1" not in a  # hashed, raw id not stored


def test_receipt_decision_kind_and_file_checks():
    with get_session() as s:
        u = s.query(User).filter_by(tg_id=USER_ID).first()
        ton_tx = Transaction(user_id=u.id, amount=1000, kind="ton",
                             status="pending", receipt_file_id="x")
        card_no_file = Transaction(user_id=u.id, amount=1000, kind="card",
                                   status="pending", receipt_file_id="")
        s.add_all([ton_tx, card_no_file])
        s.flush()
        ton_id, card_id = ton_tx.id, card_no_file.id
    res, reason = payments._receipt_decision(ton_id, approve=True)
    assert res is None and reason  # auto-method tx cannot be hand-approved
    res, reason = payments._receipt_decision(card_id, approve=True)
    assert res is None and reason  # no receipt attached


# ─────────────────── TON ───────────────────

def test_ton_pay_code_entropy_and_format():
    codes = {ton._random_code() for _ in range(500)}
    assert len(codes) == 500
    for code in codes:
        assert code.startswith("TON") and len(code) >= 13
        assert code[3:].isalnum() and code == code.upper()
    code = ton.gen_pay_code()
    assert len(code) >= 13


def test_ton_strict_match():
    inc = {"comment": "TONABC123", "nano": 1_500_000_000,
           "hash": "h1", "utime": 2000}
    assert ton.is_strict_match(inc, "TONABC123", 1_500_000_000, 1000)
    assert ton.is_strict_match(inc, "TONABC123", 1_400_000_000, 1000)
    # underpayment by 1 nano is rejected (no tolerance)
    assert not ton.is_strict_match(inc, "TONABC123", 1_500_000_001, 1000)
    # comment must match exactly
    assert not ton.is_strict_match(inc, "TONABC124", 1_000_000_000, 1000)
    assert not ton.is_strict_match(
        {**inc, "comment": "TONABC123 extra"}, "TONABC123", 1, 0)
    # payment before the order existed is rejected
    assert not ton.is_strict_match(inc, "TONABC123", 1_000_000_000, 3000)
    # no hash -> not usable for idempotency
    assert not ton.is_strict_match({**inc, "hash": ""}, "TONABC123", 1, 0)


def test_ton_parse_incoming_page():
    data = {"ok": True, "result": [
        {"in_msg": {"value": "2000000000", "message": " TONCODE "},
         "transaction_id": {"hash": "aa", "lt": "10"}, "utime": 123},
        {"in_msg": {"value": "0", "message": ""},
         "transaction_id": {"hash": "bb", "lt": "9"}, "utime": 122},
        {"in_msg": {"value": "bad"}, "transaction_id": {}, "utime": 1},
    ]}
    page = ton.parse_incoming_page(data)
    assert len(page) == 1
    assert page[0]["nano"] == 2_000_000_000 and page[0]["comment"] == "TONCODE"
    assert ton.parse_incoming_page({"ok": False}) == []
    assert ton.parse_incoming_page(None) == []


def test_ton_pagination_follows_cursor(monkeypatch):
    """get_incoming must page past the first `limit` txs via lt/hash."""
    def make_tx(i):
        return {"in_msg": {"value": "1000000000", "message": f"C{i}"},
                "transaction_id": {"hash": f"hash{i}", "lt": str(1000 - i)},
                "utime": 5000 - i}
    all_txs = [make_tx(i) for i in range(95)]  # newest first

    class FakeResp:
        def __init__(self, payload):
            self._payload = payload

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def json(self, content_type=None):
            return self._payload

    class FakeSession:
        def __init__(self, timeout=None):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        def get(self, url, params=None, headers=None):
            limit = int(params["limit"])
            start = 0
            if params.get("hash"):
                idx = next(i for i, t in enumerate(all_txs)
                           if t["transaction_id"]["hash"] == params["hash"])
                start = idx  # inclusive cursor, like toncenter
            page = all_txs[start:start + limit]
            return FakeResp({"ok": True, "result": page})

    monkeypatch.setattr(ton.aiohttp, "ClientSession", FakeSession)
    incoming = asyncio.run(ton.get_incoming("addr", limit=40, max_pages=10))
    hashes = [t["hash"] for t in incoming]
    assert len(hashes) == 95 and len(set(hashes)) == 95
    assert "hash94" in hashes  # reached well past the first 40


# ─────────────────── Force-join ───────────────────

def test_force_join_channel_validation():
    assert valid_force_channels(["@good_channel", "bad channel!", "../x",
                                 "-1001234567890", ""]) == \
        ["good_channel", "-1001234567890"]
    assert member_status_joined("member")
    assert member_status_joined("administrator")
    assert member_status_joined("restricted", is_member=True)
    assert not member_status_joined("restricted", is_member=False)
    assert not member_status_joined("left")
    assert not member_status_joined("kicked")


class _FakeBot:
    def __init__(self, statuses=None, fail=False):
        self.statuses = statuses or {}
        self.fail = fail

    async def get_chat_member(self, chat_id, user_id):
        if self.fail:
            raise RuntimeError("api down")
        from types import SimpleNamespace
        return SimpleNamespace(status=self.statuses.get(chat_id, "left"),
                               is_member=None)


def test_not_joined_channels_fail_closed():
    bot = _FakeBot({"@chan_a": "member", "@chan_b": "left"})
    pending = asyncio.run(not_joined_channels(bot, 5, ["chan_a", "chan_b"]))
    assert pending == ["chan_b"]
    with pytest.raises(RuntimeError):
        asyncio.run(not_joined_channels(_FakeBot(fail=True), 5, ["chan_a"]))


def _make_message(text="hello", user_id=USER_ID):
    from aiogram.types import Chat, Message
    from aiogram.types import User as TgUser
    return Message(
        message_id=1, date=dt.datetime.now(dt.timezone.utc),
        chat=Chat(id=user_id, type="private"),
        from_user=TgUser(id=user_id, is_bot=False, first_name="x"),
        text=text)


def test_force_join_middleware_blocks_and_fails_closed(monkeypatch):
    import app.services.settings_store as store
    monkeypatch.setattr(store, "get_force_channels", lambda: ["chan_a"])
    mw = ForceJoinMiddleware()
    called = []

    async def handler(event, data):
        called.append(event)
        return "handled"

    def run(bot, user_id=USER_ID, text="hello"):
        from types import SimpleNamespace
        event = _make_message(text=text, user_id=user_id)
        data = {"event_from_user": SimpleNamespace(id=user_id), "bot": bot}
        return asyncio.run(mw(handler, event, data))

    # not a member -> blocked (old keyboards cannot bypass)
    assert run(_FakeBot({"@chan_a": "left"})) is None and not called
    # API error -> blocked with retry, NOT let through
    assert run(_FakeBot(fail=True)) is None and not called
    # member -> passes
    assert run(_FakeBot({"@chan_a": "member"})) == "handled"
    # /start is exempt so the user can see the join prompt
    assert run(_FakeBot({"@chan_a": "left"}), text="/start") == "handled"
    # admins are exempt
    assert run(_FakeBot({"@chan_a": "left"}), user_id=SUPPORT_ID) == "handled"


# ─────────────────── Admin access ───────────────────

def _fake_event(user_id):
    from types import SimpleNamespace
    answers = []

    async def answer(*a, **kw):
        answers.append((a, kw))
    return SimpleNamespace(from_user=SimpleNamespace(id=user_id),
                           answer=answer, _answers=answers)


def test_support_role_is_tickets_and_view_only():
    calls = []

    async def handler(event):
        calls.append(event.from_user.id)
        return "ok"

    manage = admin_handlers._manage_only(handler)
    admin_only = admin_handlers._admin_only(handler)
    owner_only = admin_handlers._owner_only(handler)

    # support: view/tickets yes, manage/owner no
    assert asyncio.run(admin_only(_fake_event(SUPPORT_ID))) == "ok"
    assert asyncio.run(manage(_fake_event(SUPPORT_ID))) is None
    assert asyncio.run(owner_only(_fake_event(SUPPORT_ID))) is None
    # owner: everything
    assert asyncio.run(manage(_fake_event(OWNER_ID))) == "ok"
    assert asyncio.run(owner_only(_fake_event(OWNER_ID))) == "ok"
    # regular user: nothing
    assert asyncio.run(admin_only(_fake_event(USER_ID))) is None
    assert calls == [SUPPORT_ID, OWNER_ID, OWNER_ID]


def test_ban_guard_protects_owner_and_admins():
    assert admin_handlers._ban_guard(OWNER_ID, OWNER_ID) != ""
    assert admin_handlers._ban_guard(SUPPORT_ID, OWNER_ID) != ""
    # a full manager cannot ban another admin; only the owner can
    assert admin_handlers._ban_guard(FULL_ID, SUPPORT_ID) != ""
    assert admin_handlers._ban_guard(OWNER_ID, SUPPORT_ID) == ""
    assert admin_handlers._ban_guard(FULL_ID, USER_ID) == ""


def test_setrate_allowlist_and_ranges():
    v = admin_handlers.validate_rate_setting
    assert v("usd_toman", "70000")[0]
    assert v("star_usd", "0.015")[0]
    for key in ("bot_active", "premium_emoji_map", "card_number", "",
                "USD_TOMAN", "usd_toman; DROP"):
        assert not v(key, "1")[0], key
    for bad in ("0", "-5", "nan", "inf", "abc", "", "999999999999"):
        assert not v("usd_toman", bad)[0], bad
    assert not v("star_usd", "100")[0]  # out of sane range


# ─────────────────── Crypto fail-closed ───────────────────

def test_crypto_fail_closed_and_roundtrip():
    with pytest.raises(EncryptionKeyError):
        load_fernet("")
    with pytest.raises(EncryptionKeyError):
        load_fernet("   ")
    token = encrypt_str("panel-secret")
    assert decrypt_str(token) == "panel-secret"
    assert decrypt_str("") == ""
    with pytest.raises(DecryptionError):
        decrypt_str("not-a-fernet-token")
    with pytest.raises(DecryptionError):
        decrypt_str(token[:-4] + "AAAA")


def test_crypto_missing_key_refuses_import():
    env = dict(os.environ)
    env.pop("ENCRYPTION_KEY", None)
    env["DATABASE_URL"] = f"sqlite:///{_TMP}/no-key.db"
    proc = subprocess.run(
        [sys.executable, "-c", "import app.utils.crypto"],
        capture_output=True, text=True, env=env,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        timeout=60)
    assert proc.returncode != 0
    assert "ENCRYPTION_KEY" in proc.stderr


# ─────────────────── Callback data / i18n / helpers ───────────────────

def test_category_callback_data_within_64_bytes():
    long_fa = "دسته‌بندی بسیار طولانی سرویس‌های ویژه‌ی کاربران حرفه‌ای و سازمانی"
    data = category_callback_data(long_fa)
    assert len(data.encode("utf-8")) <= 64
    assert resolve_category_callback(data, ["عمومی", long_fa]) == long_fa
    kb = categories_kb([long_fa, "عمومی"], "fa")
    for row in kb.inline_keyboard:
        for btn in row:
            if btn.callback_data:
                assert len(btn.callback_data.encode("utf-8")) <= 64
    # short names keep the legacy readable form
    assert category_callback_data("عمومی") == "cat:عمومی"
    assert resolve_category_callback("cat:عمومی", ["عمومی"]) == "عمومی"
    assert resolve_category_callback("cat:#deadbeef", ["عمومی"]) is None
    assert resolve_category_callback("plan:1", ["عمومی"]) is None


def test_i18n_lang_traversal_and_format_guard():
    assert normalize_lang("fa") == "fa"
    assert normalize_lang("en") == "en"
    for bad in ("../../.env", "../fa", "fa.json", "", None, "de"):
        assert normalize_lang(bad) in ("fa", "en")
    assert _safe_format("سلام {name}", {"name": "x"}) == "سلام x"
    assert _safe_format("سلام {missing}", {"name": "x"}) == "سلام {missing}"
    assert _safe_format("قیمت {0} تومان", {"name": "x"}) == "قیمت {0} تومان"
    assert _safe_format("آکولاد { تنها", {"name": "x"}) == "آکولاد { تنها"


def test_numeric_input_validation():
    assert parse_amount("50,000", min_value=0) == 50_000
    for bad in ("nan", "inf", "-inf", "-1", "abc", "", None):
        assert parse_amount(bad, min_value=0) is None, bad
    assert parse_int_in_range("100", min_value=1, max_value=100) == 100
    assert parse_int_in_range("101", min_value=1, max_value=100) is None
    assert parse_int_in_range("1.5", min_value=1, max_value=100) is None


# ─────────────────── Premium emoji guards ───────────────────

def test_premium_emoji_validation_and_rendering(monkeypatch):
    assert premium_emoji.valid_emoji_id("5368324170671202286")
    for bad in ("", "abc", "-1", "1.5", '1"><script>', None, 123):
        assert not premium_emoji.valid_emoji_id(bad), bad
    assert premium_emoji.valid_emoji_char("✅")
    assert not premium_emoji.valid_emoji_char("a")
    assert not premium_emoji.valid_emoji_char("")

    monkeypatch.setattr(premium_emoji, "is_premium_active", lambda: True)
    monkeypatch.setattr(premium_emoji, "_load_map",
                        lambda: {"✅": "123456789"})
    out = premium_emoji.render_message_emoji("ok ✅ done")
    assert out == 'ok <tg-emoji emoji-id="123456789">✅</tg-emoji> done'
    # already-wrapped emoji is not nested again
    wrapped = '<tg-emoji emoji-id="123456789">✅</tg-emoji>'
    assert premium_emoji.render_message_emoji(wrapped) == wrapped
    # code blocks and tag attributes are untouched
    assert premium_emoji.render_message_emoji("<code>✅</code>") == "<code>✅</code>"
    link = '<a href="https://x.test/✅">✅</a>'
    out = premium_emoji.render_message_emoji(link)
    assert 'href="https://x.test/✅"' in out
    assert out.count("<tg-emoji") == 1


# ─────────────────── Migration on an old DB ───────────────────

def test_migration_backfills_external_ref_and_unique_index():
    old_db = os.path.join(_TMP, "old.db")
    conn = sqlite3.connect(old_db)
    conn.executescript("""
        CREATE TABLE transactions (
            id INTEGER PRIMARY KEY, user_id INTEGER, amount FLOAT,
            kind VARCHAR(16), status VARCHAR(16), description TEXT,
            receipt_file_id VARCHAR(255), ton_amount FLOAT,
            pay_code VARCHAR(32), created_at DATETIME);
        INSERT INTO transactions VALUES
          (1, 1, 10000, 'stars', 'approved', '', '', 0, 'charge-dup', NULL),
          (2, 1, 10000, 'stars', 'approved', '', '', 0, 'charge-dup', NULL),
          (3, 1, 20000, 'ton', 'approved', 'x | TON tx: HASHABC', '', 1.0,
           'TONOLDCODE', NULL),
          (4, 1, 30000, 'card', 'approved', '', 'receipt-file-1', 0, '', NULL),
          (5, 1, 30000, 'card', 'approved', '', 'receipt-file-1', 0, '', NULL);
    """)
    conn.commit()
    conn.close()

    script = (
        "from app.database.db import init_db; init_db();"
        "from app.database.db import get_session;"
        "from app.database.models import Transaction;"
        "s=get_session().__enter__();"
        "rows=s.query(Transaction).order_by(Transaction.id).all();"
        "print([r.external_ref for r in rows])"
    )
    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite:///{old_db}"
    proc = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True,
        env=env, timeout=120,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    assert proc.returncode == 0, proc.stderr
    # first of each duplicate keeps the ref; duplicates stay NULL (no data loss)
    assert "stars:charge-dup" in proc.stdout
    assert "ton:HASHABC" in proc.stdout
    assert proc.stdout.count("rcpt-legacy:receipt-file-1") == 1
    assert proc.stdout.count("None") == 2

    conn = sqlite3.connect(old_db)
    indexes = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type='index' "
        "AND tbl_name='transactions'").fetchall()
    assert any("UNIQUE" in (sql or "").upper() and "external_ref" in (sql or "")
               for _name, sql in indexes), indexes
    # the unique index actually bites
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO transactions (user_id, amount, kind, status, "
            "external_ref) VALUES (1, 1, 'stars', 'approved', "
            "'stars:charge-dup')")
        conn.commit()
    conn.close()
    # idempotent: running init again is fine
    proc2 = subprocess.run(
        [sys.executable, "-c", "from app.database.db import init_db; init_db()"],
        capture_output=True, text=True, env=env, timeout=120,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    assert proc2.returncode == 0, proc2.stderr


def test_setup_sh_secret_handling():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    script = open(os.path.join(root, "setup.sh"), encoding="utf-8").read()
    assert "read -r -s" in script            # token read silently
    assert "chmod 600 .env" in script
    assert "Fernet.generate_key" in script   # ENCRYPTION_KEY generated
    assert 'echo "$v_bot_token"' not in script
    assert 'echo "$v_encryption_key"' not in script
