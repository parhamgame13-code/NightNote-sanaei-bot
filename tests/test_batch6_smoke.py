"""Smoke tests: نسخه‌ها، ایمپورت ماژول‌های کلیدی، سقف callback_data."""
import os

os.environ.setdefault("BOT_TOKEN", "123456:dummy")
os.environ.setdefault("ADMIN_IDS", "1")
if not os.environ.get("ENCRYPTION_KEY"):
    from cryptography.fernet import Fernet
    os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()


def test_aiogram_version_supports_bot_api_105():
    import aiogram
    major, minor, *_ = (int(x) for x in aiogram.__version__.split(".")[:2])
    assert (major, minor) >= (3, 34)


def test_core_modules_import():
    import app.handlers.buy  # noqa: F401
    import app.handlers.payments  # noqa: F401
    import app.panel.sub_formats  # noqa: F401
    import app.panel.xui  # noqa: F401
    import app.scheduler  # noqa: F401
    import app.services.provisioning  # noqa: F401
    import app.webserver.server  # noqa: F401


def test_category_callback_data_within_64_bytes():
    from app.keyboards.menus import category_callback_data, resolve_category_callback
    long_fa = "دسته‌بندی بسیار طولانی فارسی برای تست سقف شصت‌وچهار بایتی تلگرام"
    data = category_callback_data(long_fa)
    assert len(data.encode("utf-8")) <= 64
    assert resolve_category_callback(data, [long_fa]) == long_fa
    assert resolve_category_callback("cat:کوتاه", ["کوتاه"]) == "کوتاه"
