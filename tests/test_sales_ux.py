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


def test_display_name_is_user_name_only():
    # برند و اسم پنل در اسم کانفیگ تکرار نمی‌شوند؛ فقط <name> می‌ماند
    assert provisioning.display_name_for("parham", "NightNote") == "parham"
    assert provisioning.display_name_for("Unlimited-90d", "DE-1") == "Unlimited-90d"


def test_plan_display_name_english_fallback():
    assert provisioning.plan_display_name(0, 90) == "Unlimited-90d"
    assert provisioning.plan_display_name(50, 30) == "50GB-30d"
    assert provisioning.plan_display_name(0, 0) == "Unlimited"


def test_display_name_drops_persian_remark():
    # remark فارسی سرویس‌های قدیمی نباید وارد اسم کانفیگ شود
    assert provisioning.display_name_for("نامحدود سه‌ماهه", "NightNote") == ""
    assert provisioning.display_name_for("gift 60GB", "NightNote") == "gift-60GB"


def test_config_names_note_style():
    from urllib.parse import unquote

    from app.panel.xui import apply_display_name

    reality = "vless://u@static.example.cv:443?security=reality&type=tcp#old"
    cdn1 = "vless://u@a.example.ir:2087?security=tls&type=xhttp#old"
    cdn2 = "vless://u@b.example.ir:2087?security=tls&type=xhttp#old"
    cdn3 = "vless://u@c.example.ir:2087?security=tls&type=xhttp#old"
    names = [unquote(c.split("#", 1)[1]) for c in
             apply_display_name([reality, cdn1, cdn2, cdn3], "Unlimited-90d")]
    assert names == ["Note01-Unlimited-90d", "Note02-CDN-Unlimited-90d",
                     "Note03-CDN-Unlimited-90d", "Note04-CDN-Unlimited-90d"]
    # اسم دلخواه کاربر و حالت بدون اسم
    named = apply_display_name([reality, cdn1], "parham")
    assert [unquote(c.split("#", 1)[1]) for c in named] == ["Note01-parham", "Note02-CDN-parham"]
    unnamed = apply_display_name([reality, cdn1], "")
    assert [unquote(c.split("#", 1)[1]) for c in unnamed] == ["Note01", "Note02-CDN"]


def test_tariffs_button_and_text():
    from app.handlers.misc import tariffs_text
    from app.keyboards.menus import main_menu_kb
    cbs = [b.callback_data for row in main_menu_kb("fa").inline_keyboard
           for b in row]
    assert "menu:tariffs" in cbs
    text = tariffs_text("fa")
    assert "تعرفه‌های NightNote" in text
    assert "۲ دستگاه" in text
