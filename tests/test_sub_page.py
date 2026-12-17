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
    assert "data:image/png;base64," in html  # QR با qrcode موجود پروژه
    assert "copyLink()" in html and "copyConfig(0)" in html and "copyConfig(1)" in html
    assert "Note02-CDN" in html and "Note01" in html
    assert "روزهای باقی‌مانده" in html and "تاریخ انقضا" in html
    assert 'dir="rtl"' in html


def test_inactive_page_has_no_configs_or_qr():
    html = _page(status="expired")
    assert 'class="config-row"' not in html
    assert "data:image/png" not in html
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
