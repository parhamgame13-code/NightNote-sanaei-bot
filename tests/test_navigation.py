"""ناوبری: هیچ پیام پایانی/مرحله‌ای بن‌بست نیست و کاربر /start نمی‌زند."""
import asyncio
import os

os.environ.setdefault("BOT_TOKEN", "123456:dummy")
os.environ.setdefault("ADMIN_IDS", "1")
if not os.environ.get("ENCRYPTION_KEY"):
    from cryptography.fernet import Fernet
    os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()

# کیبوردها برای ایموجی پریمیوم تنظیمات را از DB می‌خوانند؛ جدول‌ها باید باشند
# (در اجرای کامل سوئیت، فایل‌های قبلی ساخته‌اند؛ اینجا هم بی‌ضرر تکرار می‌شود).
from app.database.db import init_db  # noqa: E402

init_db()


def _callbacks(kb):
    return [b.callback_data for row in kb.inline_keyboard for b in row]


def test_nav_keyboards_have_home():
    from app.keyboards.menus import (
        admin_cancel_nav_kb,
        admin_nav_kb,
        cancel_home_kb,
        charge_methods_kb,
        config_picker_kb,
        lang_kb,
        referral_back_kb,
    )
    assert _callbacks(admin_nav_kb()) == ["adm:back", "menu:home"]
    assert _callbacks(admin_nav_kb("adm:settings", "🔙 تنظیمات")) == [
        "adm:settings", "menu:home"]
    assert "state:cancel" in _callbacks(admin_cancel_nav_kb())
    assert "menu:home" in _callbacks(admin_cancel_nav_kb())
    assert _callbacks(cancel_home_kb("fa")) == ["state:cancel", "menu:home"]
    assert "menu:home" in _callbacks(charge_methods_kb("fa"))
    assert "menu:home" in _callbacks(lang_kb())
    assert "menu:home" in _callbacks(referral_back_kb("fa"))
    picker = _callbacks(config_picker_kb(7, "fa", [("Note01", 0)]))
    assert "svc_detail:7" in picker and "menu:home" in picker


def test_settings_group_content_shows_notice_and_back():
    """بعد از ویرایش تنظیم (مثل شماره کارت)، صفحه‌ی همان گروه با تأیید و
    دکمه‌ی برگشت نشان داده می‌شود، نه پیام خشکِ بدون دکمه."""
    from app.handlers.admin import _group_of_key, _settings_group_content
    assert _group_of_key("card_number") == "payment"
    text, kb = _settings_group_content(
        "payment", "✅ «💳 شماره کارت» به‌روزرسانی شد.")
    assert "به‌روزرسانی شد" in text
    assert "شماره کارت" in text
    callbacks = _callbacks(kb)
    assert "setbiz:card_number" in callbacks
    assert "adm:settings" in callbacks
    assert "menu:home" in callbacks


def _run_middleware(method):
    from app.middlewares.navigation import NavigationRequestMiddleware

    async def make_request(bot, m):
        return m

    return asyncio.run(NavigationRequestMiddleware()(make_request, None, method))


def test_middleware_adds_home_to_private_message_without_keyboard(monkeypatch):
    from aiogram.methods import SendMessage

    from app.services import repo
    monkeypatch.setattr(repo, "get_lang", lambda uid: "fa")
    monkeypatch.setattr(repo, "is_admin", lambda uid: False)
    method = SendMessage(chat_id=555, text="✅ انجام شد.")
    out = _run_middleware(method)
    assert _callbacks(out.reply_markup) == ["menu:home"]


def test_middleware_adds_admin_nav_for_admin(monkeypatch):
    from aiogram.methods import EditMessageText

    from app.services import repo
    monkeypatch.setattr(repo, "get_lang", lambda uid: "fa")
    monkeypatch.setattr(repo, "is_admin", lambda uid: True)
    method = EditMessageText(chat_id=555, message_id=1, text="✅ ارسال شد.")
    out = _run_middleware(method)
    assert _callbacks(out.reply_markup) == ["adm:back", "menu:home"]


def test_middleware_leaves_keyboard_channel_and_loading_alone(monkeypatch):
    from aiogram.methods import SendMessage

    from app.keyboards.menus import back_to_menu_kb
    from app.services import repo
    monkeypatch.setattr(repo, "get_lang", lambda uid: "fa")
    monkeypatch.setattr(repo, "is_admin", lambda uid: False)

    kb = back_to_menu_kb("fa")
    out = _run_middleware(SendMessage(chat_id=555, text="سلام",
                                      reply_markup=kb))
    assert out.reply_markup is kb

    out = _run_middleware(SendMessage(chat_id=-100123, text="پیام کانال"))
    assert out.reply_markup is None

    out = _run_middleware(SendMessage(chat_id=555, text="⏳ در حال ساخت..."))
    assert out.reply_markup is None
