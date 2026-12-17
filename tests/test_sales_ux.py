from types import SimpleNamespace

from app.handlers.misc import WHY_TEXT
from app.keyboards.menus import best_value_plan_id, delivery_kb, main_menu_kb, plans_kb
from app.services import provisioning


def _plan(pid, gb, days, price):
    return SimpleNamespace(id=pid, title=f"P{pid}", gb=gb, days=days, price=price)


def test_best_value_is_cheapest_per_gb():
    plans = [_plan(1, 10, 30, 100000), _plan(2, 50, 30, 300000), _plan(3, 5, 30, 60000)]
    assert best_value_plan_id(plans) == 2
    assert best_value_plan_id(plans[:1]) is None


def test_plans_kb_badge_and_per_gb():
    plans = [_plan(1, 10, 30, 100000), _plan(2, 50, 30, 300000)]
    kb = plans_kb(plans, "fa")
    labels = [r[0].text for r in kb.inline_keyboard]
    assert any("پیشنهاد ما" in x and "گیگی 6,000ت" in x for x in labels)
    assert not any("پیشنهاد ما" in x for x in labels if x.startswith("P1"))


def test_why_page_and_menu_button():
    assert "ریالیتی" in WHY_TEXT["fa"] and "CDN" in WHY_TEXT["fa"]
    kb = main_menu_kb("fa")
    cbs = [b.callback_data for r in kb.inline_keyboard for b in r]
    assert "menu:why" in cbs and "menu:buy" in cbs


def test_delivery_kb_invite_button():
    kb = delivery_kb(7, "fa")
    cbs = [b.callback_data for r in kb.inline_keyboard for b in r]
    assert "menu:referral" in cbs and "svc_cfg:7" in cbs


def test_display_name_dedupes_brand_and_panel(monkeypatch):
    monkeypatch.setattr(provisioning.settings, "SUB_BRAND_NAME", "NightNote")
    assert provisioning.display_name_for("parham", "NightNote") == "NightNote-parham"
    # بدون حساسیت به بزرگی حروف و با فاصله‌های اضافه هم تکراری حساب می‌شود
    assert provisioning.display_name_for("parham", " nightnote ") == "NightNote-parham"
    # اسم پنل متفاوت حفظ می‌شود
    assert provisioning.display_name_for("parham", "DE-1") == "NightNote-DE-1-parham"
