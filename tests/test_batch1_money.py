# -*- coding: utf-8 -*-
"""Batch 1 — user-exploitable money holes (discount wildcard, 0-toman upgrade,
fractional free GB, Stars/TON ceil, negative/NaN guards, referral atomicity).

Self-contained: dummy env + a throwaway SQLite DB are set up before any app
module is imported. Run: /tmp/sanaei-venv/bin/python -m pytest tests/test_batch1_money.py
"""
import asyncio
import math
import os
import tempfile

os.environ.setdefault("BOT_TOKEN", "123456:dummy-token-for-tests")
os.environ.setdefault("ADMIN_IDS", "1")
if "DATABASE_URL" not in os.environ:
    _tmpdir = tempfile.mkdtemp(prefix="batch1-money-")
    os.environ["DATABASE_URL"] = f"sqlite:///{_tmpdir}/test.db"

import pytest  # noqa: E402

from app.database.db import engine, get_session  # noqa: E402
from app.database.models import Base, DiscountCode, User  # noqa: E402
from app.handlers import buy as buy_handler  # noqa: E402
from app.handlers import services as services_handler  # noqa: E402
from app.services import discount, pricing, referral, wallet  # noqa: E402

Base.metadata.create_all(engine)

_next_tg = [910_000_000]


def make_user(balance=0.0, free_gb=0.0, referrer_id=None, **kw) -> int:
    _next_tg[0] += 1
    tg_id = _next_tg[0]
    with get_session() as s:
        s.add(User(tg_id=tg_id, balance=balance, free_gb=free_gb,
                   referrer_id=referrer_id, **kw))
    return tg_id


def make_code(code, percent=50, is_active=True, max_uses=0, used=0) -> int:
    with get_session() as s:
        dc = DiscountCode(code=code, percent=percent, is_active=is_active,
                          max_uses=max_uses, used=used)
        s.add(dc)
        s.flush()
        return dc.id


# ---------------------------------------------------------------- discount
def test_discount_wildcard_does_not_match():
    make_code("PRIVATE50-B1", percent=50)
    # The old ilike() lookup returned the first/private code for "%".
    assert discount.validate("%") is None
    assert discount.validate("_") is None
    assert discount.validate("PRIVATE50-B_") is None
    assert discount.validate("PRIVATE%") is None
    assert discount.validate("") is None
    # Exact match still works, case-insensitively.
    assert discount.validate("PRIVATE50-B1")["percent"] == 50
    assert discount.validate("private50-b1")["percent"] == 50


def test_discount_percent_capped_and_fresh_reread():
    code_id = make_code("TOOMUCH-B1", percent=150)
    assert discount.validate("TOOMUCH-B1")["percent"] == 100
    assert discount.get_valid_by_id(code_id)["percent"] == 100
    with get_session() as s:
        s.query(DiscountCode).filter_by(id=code_id).first().is_active = False
    assert discount.get_valid_by_id(code_id) is None
    assert discount.validate("TOOMUCH-B1") is None


def test_apply_price_ceils_and_guards():
    assert discount.apply_price(10000, 50) == 5000
    assert discount.apply_price(985, 50) == 493  # 492.5 -> ceil, not banker's round
    assert discount.apply_price(10000, 150) == 0  # percent capped at 100
    assert discount.apply_price(10000, -20) == 10000
    with pytest.raises(ValueError):
        discount.apply_price(-100, 10)
    with pytest.raises(ValueError):
        discount.apply_price(float("nan"), 10)
    with pytest.raises(ValueError):
        discount.apply_price(float("inf"), 10)


# ---------------------------------------------------------------- upgrade/renew
def test_upgrade_validation():
    v = services_handler.validate_upgrade
    base = dict(cur_price=100_000, new_exists=True, new_is_active=True,
                new_price=200_000, panel_is_active=True, mode="plan")
    diff, err = v(**base)
    assert err is None and diff == 100_000
    # Same / cheaper plan: the 0-toman free-renewal hole.
    assert v(**{**base, "new_price": 100_000})[0] is None
    assert v(**{**base, "new_price": 50_000})[0] is None
    assert v(**{**base, "new_price": 0})[0] is None
    # Inactive / missing target, inactive panel, wrong sale mode, bad prices.
    assert v(**{**base, "new_is_active": False})[0] is None
    assert v(**{**base, "new_exists": False})[0] is None
    assert v(**{**base, "panel_is_active": False})[0] is None
    assert v(**{**base, "mode": "volume"})[0] is None
    assert v(**{**base, "new_price": float("nan")})[0] is None
    assert v(**{**base, "cur_price": -1})[0] is None
    assert v(**{**base, "mode": "both"})[1] is None


def test_renew_validation():
    v = services_handler.validate_renew
    base = dict(plan_exists=True, plan_is_active=True, price=80_000,
                panel_is_active=True, mode="plan")
    assert v(**base) == (80_000.0, None)
    assert v(**{**base, "plan_is_active": False})[0] is None
    assert v(**{**base, "panel_is_active": False})[0] is None
    assert v(**{**base, "mode": "volume"})[0] is None
    assert v(**{**base, "price": -80_000})[0] is None
    assert v(**{**base, "price": float("inf")})[0] is None
    assert v(**{**base, "plan_exists": False})[0] is None


def test_plan_and_volume_sale_validation():
    p = buy_handler.plan_sale_error
    assert p(exists=True, is_active=True, price=1000, mode="both",
             has_active_panel=True) is None
    assert p(exists=True, is_active=False, price=1000, mode="plan",
             has_active_panel=True) is not None
    assert p(exists=True, is_active=True, price=-1000, mode="plan",
             has_active_panel=True) is not None
    assert p(exists=True, is_active=True, price=1000, mode="volume",
             has_active_panel=True) is not None
    assert p(exists=True, is_active=True, price=1000, mode="plan",
             has_active_panel=False) is not None

    vol = buy_handler.volume_sale_error
    assert vol(exists=True, is_active=True, price_per_gb=5000, mode="volume",
               total_gb=10, min_gb=1) is None
    # price_per_gb=0 => free volumetric service: rejected.
    assert vol(exists=True, is_active=True, price_per_gb=0, mode="volume",
               total_gb=10) is not None
    assert vol(exists=True, is_active=True, price_per_gb=-5, mode="both",
               total_gb=10) is not None
    assert vol(exists=True, is_active=True, price_per_gb=float("nan"),
               mode="both", total_gb=10) is not None
    assert vol(exists=True, is_active=False, price_per_gb=5000, mode="both",
               total_gb=10) is not None
    assert vol(exists=True, is_active=True, price_per_gb=5000, mode="plan",
               total_gb=10) is not None
    assert vol(exists=True, is_active=True, price_per_gb=5000, mode="both",
               total_gb=buy_handler.MAX_VOLUME_GB + 1) is not None
    assert vol(exists=True, is_active=True, price_per_gb=5000, mode="both",
               total_gb=0) is not None


# ---------------------------------------------------------------- free GB
def test_fractional_free_gb_discount_math():
    usable, disc, payable = buy_handler.free_gb_plan_discount(10_000, 10, 0.9)
    assert usable == 0.9
    assert disc == pytest.approx(900)
    assert payable == pytest.approx(9_100)
    # Capped at plan size; nothing for unlimited plans / empty balance.
    assert buy_handler.free_gb_plan_discount(10_000, 10, 25)[0] == 10
    assert buy_handler.free_gb_plan_discount(10_000, 0, 5)[0] == 0.0
    assert buy_handler.free_gb_plan_discount(10_000, 10, 0)[0] == 0.0


def test_fractional_free_gb_actually_consumed():
    tg_id = make_user(free_gb=0.9)
    assert wallet.consume_free_gb(tg_id, 0.9) == pytest.approx(0.9)
    assert wallet.get_free_gb(tg_id) == 0.0
    # The old int() deduction left 0.9 reusable forever; now it is gone.
    assert wallet.consume_free_gb(tg_id, 0.9) == 0.0

    tg2 = make_user(free_gb=1.25)
    assert wallet.consume_free_gb(tg2, 10) == pytest.approx(1.25)
    assert wallet.get_free_gb(tg2) == 0.0
    assert wallet.consume_free_gb(tg2, -1) == 0.0
    assert wallet.consume_free_gb(tg2, float("nan")) == 0.0
    assert wallet.add_free_gb(tg2, float("inf")) is False
    assert wallet.add_free_gb(tg2, 0.3333) is True
    assert wallet.get_free_gb(tg2) == pytest.approx(0.333)


# ---------------------------------------------------------------- pricing ceil
def test_stars_ceil_never_underpays():
    # 1000 Toman at 700 Toman/star: round() gave 1 star (30% underpay).
    assert pricing.ceil_stars(1000, 700) == 2
    assert pricing.ceil_stars(1400, 700) == 2
    assert pricing.ceil_stars(1, 700) == 1
    for amount, rate in [(1000, 1050), (50_000, 999), (123_456, 701)]:
        stars = pricing.ceil_stars(amount, rate)
        assert stars * rate >= amount
        assert (stars - 1) * rate < amount
    assert pricing.ceil_stars(0, 700) == 0
    assert pricing.ceil_stars(-1000, 700) == 0
    assert pricing.ceil_stars(float("nan"), 700) == 0
    assert pricing.ceil_stars(1000, 0) == 0


def test_ton_ceil_never_underpays():
    raw = (100_000 / 70_000) / 5.0  # 0.285714...
    quoted = pricing.ceil_ton(100_000, 70_000, 5.0)
    assert quoted == pytest.approx(0.2858)
    assert quoted >= raw
    assert quoted - raw < 0.0001
    assert pricing.ceil_ton(0, 70_000, 5.0) == 0.0
    assert pricing.ceil_ton(-1, 70_000, 5.0) == 0.0
    assert pricing.ceil_ton(1000, 0, 5.0) == 0.0
    assert pricing.ceil_ton(1000, 70_000, float("inf")) == 0.0


def test_toman_to_stars_and_back(monkeypatch):
    monkeypatch.setattr(pricing, "get_star_usd", lambda: 0.01)
    monkeypatch.setattr(pricing, "get_usd_toman", lambda: 70_000)
    # 1 star = 700 Toman here.
    assert pricing.toman_to_stars(1000) == 2
    assert pricing.toman_to_stars(0) == 0
    assert pricing.toman_to_stars(-5) == 0
    # Crediting side floors: never credit more than the stars are worth.
    monkeypatch.setattr(pricing, "get_star_usd", lambda: 0.013)
    monkeypatch.setattr(pricing, "get_usd_toman", lambda: 70_123)
    assert pricing.stars_to_toman(1) == math.floor(0.013 * 70_123)
    assert pricing.stars_to_toman(0) == 0
    assert pricing.stars_to_toman(float("nan")) == 0


# ---------------------------------------------------------------- wallet guards
def test_deduct_rejects_non_positive_and_non_finite():
    tg_id = make_user(balance=5_000)
    for bad in (0, -1, -100_000, float("nan"), float("inf"), None, "x"):
        assert wallet.deduct(tg_id, bad) is False
    assert wallet.get_balance(tg_id) == 5_000  # deduct(negative) printed no money
    assert wallet.deduct(tg_id, 6_000) is False
    assert wallet.deduct(tg_id, 2_000) is True
    assert wallet.get_balance(tg_id) == 3_000


def test_add_balance_and_gift_guards():
    tg_id = make_user(balance=1_000)
    other = make_user(balance=0)
    for bad in (0, -500, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            wallet.add_balance(tg_id, bad, kind="wallet")
    assert wallet.get_balance(tg_id) == 1_000
    wallet.add_balance(tg_id, 500, kind="wallet")
    assert wallet.get_balance(tg_id) == 1_500
    # Admin manual adjust may still deduct with a negative amount (existing feature).
    wallet.add_balance(tg_id, -500, kind="admin")
    assert wallet.get_balance(tg_id) == 1_000

    for bad in (0, -100, float("nan"), float("inf")):
        ok, _err = wallet.transfer_balance(tg_id, other, bad)
        assert ok is False
    ok, _err = wallet.transfer_balance(tg_id, other, 400)
    assert ok is True
    assert wallet.get_balance(tg_id) == 600
    assert wallet.get_balance(other) == 400


def test_approve_transaction_rejects_bad_amount():
    from app.database.models import Transaction
    tg_id = make_user(balance=0)
    with get_session() as s:
        uid = s.query(User).filter_by(tg_id=tg_id).first().id
        tx = Transaction(user_id=uid, amount=-50_000, kind="card", status="pending")
        s.add(tx)
        s.flush()
        tx_id = tx.id
    assert wallet.approve_transaction(tx_id) is None
    assert wallet.get_balance(tg_id) == 0


# ---------------------------------------------------------------- referral
def test_welcome_gb_once_only():
    tg_id = make_user()
    first = referral.grant_welcome_gb(tg_id)
    assert first == referral.welcome_gb()
    assert referral.grant_welcome_gb(tg_id) == 0
    assert wallet.get_free_gb(tg_id) == pytest.approx(first)


def test_referral_signup_gb_once_and_no_self_referral():
    referrer = make_user()
    referred = make_user(referrer_id=referrer)
    res1 = asyncio.run(referral.grant_referral_signup_gb(None, referred))
    assert res1 == (referrer, referral.per_referral_gb())
    assert asyncio.run(referral.grant_referral_signup_gb(None, referred)) is None
    assert wallet.get_free_gb(referrer) == pytest.approx(referral.per_referral_gb())

    selfish = make_user()
    with get_session() as s:
        s.query(User).filter_by(tg_id=selfish).first().referrer_id = selfish
    assert asyncio.run(referral.grant_referral_signup_gb(None, selfish)) is None


def test_referral_signup_bonus_once_only():
    referrer = make_user(balance=0)
    referred = make_user(referrer_id=referrer)
    if wallet.referral_signup_bonus() <= 0:
        pytest.skip("signup bonus disabled in settings")
    assert wallet.pay_referral_signup_bonus(referred) == referrer
    balance_after_first = wallet.get_balance(referrer)
    assert balance_after_first > 0
    assert wallet.pay_referral_signup_bonus(referred) is None
    assert wallet.get_balance(referrer) == balance_after_first


def test_milestone_reward_issued_once_and_claim_released_on_failure(monkeypatch):
    referrer = make_user()
    size = referral.milestone_size()
    buyers = [make_user(referrer_id=referrer, referral_qualified=True,
                        total_purchased=10_000) for _ in range(size)]

    calls = {"n": 0}

    async def fake_create(tg_id, gb=0, days=30, label=""):
        calls["n"] += 1
        return {"service_id": calls["n"], "config": "cfg"}

    monkeypatch.setattr("app.services.provisioning.create_reward_service",
                        fake_create)
    rewards = asyncio.run(
        referral.evaluate_milestone_after_purchase(None, buyers[0], 10_000))
    assert len(rewards) == 1 and calls["n"] == 1
    # Re-evaluating (double-click / another purchase) must not re-issue.
    rewards2 = asyncio.run(
        referral.evaluate_milestone_after_purchase(None, buyers[1], 10_000))
    assert rewards2 == [] and calls["n"] == 1
    with get_session() as s:
        issued = s.query(User).filter_by(tg_id=referrer).first().referral_rewards_issued
    assert issued == 1

    # Failure while creating the service releases the claim for a later retry.
    referrer2 = make_user()
    buyers2 = [make_user(referrer_id=referrer2, referral_qualified=True,
                         total_purchased=10_000) for _ in range(size)]

    async def failing_create(tg_id, gb=0, days=30, label=""):
        raise RuntimeError("panel down")

    monkeypatch.setattr("app.services.provisioning.create_reward_service",
                        failing_create)
    assert asyncio.run(referral.evaluate_milestone_after_purchase(
        None, buyers2[0], 10_000)) == []
    with get_session() as s:
        issued2 = s.query(User).filter_by(tg_id=referrer2).first().referral_rewards_issued
    assert (issued2 or 0) == 0

    monkeypatch.setattr("app.services.provisioning.create_reward_service",
                        fake_create)
    rewards3 = asyncio.run(referral.evaluate_milestone_after_purchase(
        None, buyers2[0], 10_000))
    assert len(rewards3) == 1
