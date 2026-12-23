# تست قالب مدرن صفحه وب ساب هوشمند (تیره، نوار پیشرفت، کپی کانفیگ، QR)
import datetime as dt
import os
import tempfile

os.environ.setdefault("BOT_TOKEN", "dummy-test-token")
os.environ.setdefault("ADMIN_IDS", "1")
os.environ.setdefault(
    "DATABASE_URL",
    "sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="subpage-"), "test.db"))

from app.webserver.template import render_sub_page

GB = 1024 ** 3


def _page(**kw):
    base = dict(
        brand="NightNote 🌙",
        sub_url="https://media.example/sub/tok",
        status="active",
        total_gb=50,
        expire_at=dt.datetime.now(dt.UTC) + dt.timedelta(days=20),
        traffic={"used": 10 * GB, "up": 2 * GB, "down": 8 * GB, "total": 50 * GB},
        configs_count=2,
        configs=[
            "vless://uuid@issnoor.ir:2087?type=xhttp#Note02-CDN",
            "vless://uuid@static.example:443#Note01",
        ],
        history=[{"date": "2026-12-16", "gb": 1.2}, {"date": "2026-12-17", "gb": 2.1}],
    )
    base.update(kw)
    return render_sub_page(**base)


def test_modern_dark_page_has_progress_qr_and_copy():
    html = _page()
    assert "--bg1: #05060f" in html  # تیره شبانه
    assert "progress-fill" in html and "width:20%" in html
    assert "data:image/svg+xml;base64," in html  # QR با qrcode موجود پروژه
    assert "copyLink()" in html and "copyConfig(0)" in html and "copyConfig(1)" in html
    assert "Note02-CDN" in html and "Note01" in html
    assert "روزهای باقی‌مانده" in html and "تاریخ انقضا" in html
    assert 'dir="rtl"' in html


def test_inactive_page_has_no_configs_or_qr():
    html = _page(status="expired")
    assert 'class="config-row"' not in html
    assert "data:image/svg+xml" not in html
    assert "فعال نیست" in html


def test_xss_escaped():
    html = _page(
        brand="<script>alert(1)</script>",
        configs=["vless://u@h:443#<img src=x onerror=alert(1)>"],
        configs_count=1,
    )
    assert "<script>alert(1)</script>" not in html
    assert "<img src=x" not in html
    assert "&lt;script&gt;" in html


def test_theme_switcher_with_five_themes():
    html = _page()
    # پیش‌فرض «شب» و هر پنج تم در CSS تعریف شده‌اند
    assert 'data-theme="night"' in html
    for theme in ("glass", "violet", "light", "neon"):
        assert f'html[data-theme="{theme}"]' in html
        assert f"data-theme-choice=\"{theme}\"" in html
        assert f"setTheme('{theme}')" in html
    assert 'data-theme-choice="night"' in html
    # اسم فارسی تم‌ها روی سوئیچر
    for name in ("شب", "شیشه‌ای", "بنفش", "روشن", "نئون"):
        assert name in html
    # انتخاب در localStorage ذخیره و قبل از رندر (قبل از <style>) اعمال می‌شود
    assert "nightnote-sub-theme" in html
    assert html.index("nightnote-sub-theme") < html.index("<style>")
    assert "localStorage.setItem('nightnote-sub-theme'" in html
    # ویژگی‌های شاخص هر تم
    assert "--card-blur: blur(22px)" in html  # شیشه‌ای لیکوئید
    assert "--accent: #a78bfa" in html            # بنفش شبانه
    assert "--glass-bg: #ffffff" in html          # روشن
    assert "--accent: #2bff88" in html            # نئون


def test_brand_color_only_applies_to_night_theme():
    html = _page(brand_color_hex="#ff8800")
    assert "--accent: #ff8800" in html  # تم شب از رنگ برند ادمین می‌گیرد
    # بقیه تم‌ها پالت خودشان را دارند و رنگ برند را override می‌کنند
    glass = html.split('html[data-theme="glass"]', 1)[1]
    assert "--accent: #38bdf8" in glass
