"""بازطراحی UX: منوی مشتری‌محور، متن برنددار، گروه‌بندی تنظیمات ادمین."""
import json
import os

os.environ.setdefault("BOT_TOKEN", "123456:dummy")
os.environ.setdefault("ADMIN_IDS", "1")
if not os.environ.get("ENCRYPTION_KEY"):
    from cryptography.fernet import Fernet
    os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()


def _callbacks(kb):
    return [[b.callback_data for b in row] for row in kb.inline_keyboard]


def test_main_menu_buy_is_full_width_first():
    from app.keyboards.menus import main_menu_kb
    rows = _callbacks(main_menu_kb("fa"))
    assert rows[0] == ["menu:buy"]
    flat = [c for row in rows for c in row]
    for expected in ("menu:services", "menu:wallet", "menu:referral",
                     "menu:support", "menu:tutorial", "menu:lang"):
        assert expected in flat
    assert "menu:trial" not in flat
    rows_trial = _callbacks(main_menu_kb("fa", trial_enabled=True))
    assert ["menu:trial"] in rows_trial


def test_start_text_is_branded():
    for lang in ("fa", "en"):
        text = json.load(open(f"app/locales/{lang}.json"))["start"]
        assert "NightNote" in text and "{name}" in text


def test_settings_groups_cover_all_editable_keys():
    from app.services.settings_store import EDITABLE_KEYS, SETTINGS_GROUPS
    grouped = [k for _t, keys in SETTINGS_GROUPS.values() for k in keys]
    assert sorted(grouped) == sorted(EDITABLE_KEYS)
    assert len(grouped) == len(set(grouped))


def test_display_value_humanizes_bool_and_placeholder(monkeypatch):
    from app.services import settings_store as ss
    monkeypatch.setattr(ss, "get_biz", lambda k: "6037-9911-xxxx-xxxx")
    assert ss.display_value("card_number") == "⚠️ تنظیم نشده"
    monkeypatch.setattr(ss, "free_trial_enabled", lambda: True)
    assert ss.display_value("free_trial_enabled") == "✅ بله"
    monkeypatch.setattr(ss, "free_trial_enabled", lambda: False)
    assert ss.display_value("free_trial_enabled") == "❌ خیر"


def test_read_capped_reads_all_chunks():
    """رگرسیون: پاسخ بزرگ پنل در چند chunk می‌آید؛ read(n) فقط اولی را
    می‌داد و JSON ناقص می‌شد (خطای زنده‌ی inbounds/list)."""
    import asyncio
    import json as _json

    from app.panel.xui import XUIError, _read_capped

    payload = _json.dumps({"success": True, "obj": [{"id": i} for i in range(5000)]})

    class _Content:
        async def iter_chunked(self, n):
            raw = payload.encode()
            for i in range(0, len(raw), 1024):
                yield raw[i:i + 1024]

    class _Resp:
        content = _Content()

    out = asyncio.run(_read_capped(_Resp(), 5 * 1024 * 1024))
    assert _json.loads(out)["obj"][-1]["id"] == 4999

    class _BigContent:
        async def iter_chunked(self, n):
            for _ in range(10):
                yield b"x" * 1024

    class _BigResp:
        content = _BigContent()

    try:
        asyncio.run(_read_capped(_BigResp(), 4096))
        raise AssertionError("باید برای پاسخ بزرگ‌تر از سقف خطا بدهد")
    except XUIError:
        pass
