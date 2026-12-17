"""ایندکس محل استفاده ایموجی‌ها برای منوی ایموجی پریمیوم ادمین."""
import json
import os

os.environ.setdefault("BOT_TOKEN", "123456:dummy")
os.environ.setdefault("ADMIN_IDS", "1")
if not os.environ.get("ENCRYPTION_KEY"):
    from cryptography.fernet import Fernet
    os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()

from app.database.db import init_db  # noqa: E402

init_db()


def test_usage_index_finds_locale_and_code_places():
    from app.utils.emoji_usage import build_usage_index

    index = build_usage_index(["🌙", "🛒", "🦄"])
    moon_sections = [u.section for u in index["🌙"]]
    assert "پیام خوش‌آمدگویی (شروع)" in moon_sections
    cart = index["🛒"]
    assert any(u.section == "منو: خرید سرویس" for u in cart)
    assert all(u.sample for u in cart)
    # نمونه‌ها تگ HTML و placeholder خام ندارند
    assert all("<" not in u.sample and "{" not in u.sample
               for u in index["🌙"] + cart)
    # ایموجی‌ای که هیچ‌جا نیست، لیست خالی می‌گیرد
    assert index["🦄"] == []


def test_usage_index_no_duplicate_fa_en_same_key():
    from app.utils.emoji_usage import build_usage_index

    index = build_usage_index(["🛒"])
    sections = [u.section for u in index["🛒"]]
    assert "منو: خرید سرویس (English)" not in sections


def test_premium_emoji_menu_shows_usage_places(monkeypatch):
    from app.handlers import admin

    fake = {"🌙": "5368000000000000001", "🦄": "5368000000000000002"}
    monkeypatch.setattr(admin, "get_registered_emojis", lambda: fake)
    monkeypatch.setattr(admin, "is_premium_active", lambda: True)
    text, markup = admin._premium_emoji_menu_content(0)
    assert len(text) < 4096
    assert "📍 پیام خوش‌آمدگویی (شروع)" in text
    assert "بدون استفاده در متن‌های فعلی" in text  # برای 🦄
    # حداکثر ۳ محل + «و N جای دیگر» برای ایموجی پرکاربرد
    assert text.count("📍") <= 3


def test_premium_emoji_menu_many_usages_capped(monkeypatch):
    from app.handlers import admin

    fake = {"✅": "5368000000000000003"}
    monkeypatch.setattr(admin, "get_registered_emojis", lambda: fake)
    monkeypatch.setattr(admin, "is_premium_active", lambda: True)
    text, _markup = admin._premium_emoji_menu_content(0)
    assert len(text) < 4096
    assert text.count("📍") == 3
    assert "جای دیگر" in text


def test_export_payload_includes_usages(monkeypatch):
    from app.handlers import admin

    fake = {"🌙": "5368000000000000001", "🦄": "5368000000000000002"}
    monkeypatch.setattr(admin, "get_registered_emojis", lambda: fake)
    data = json.loads(admin._premium_emoji_export_payload())
    assert data["🌙"]["id"] == "5368000000000000001"
    sections = [u["section"] for u in data["🌙"]["usages"]]
    assert "پیام خوش‌آمدگویی (شروع)" in sections
    assert all(u["sample"] for u in data["🌙"]["usages"])
    assert data["🦄"]["usages"] == []
