# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""لینک‌های Import مستقیم (deep link) برای بازکردن لینک ساب داخل اپ‌های
محبوب کلاینت VPN، بدون نیاز به کپی/پیست دستی توسط کاربر.

هر تابع، URL نهایی sub_url (همان لینک عمومی /sub/{token}) را به فرمت
deep-link مخصوص همان اپ تبدیل می‌کند. اگر sub_url خالی باشد، خروجی خالی
برمی‌گردد (fail-soft — دکمه‌ی مربوطه در قالب صفحه اصلاً نمایش داده نمی‌شود)."""
from __future__ import annotations

import base64
from typing import Dict
from urllib.parse import quote


def build_import_links(sub_url: str, name: str) -> Dict[str, str]:
    """دیکشنری {app_key: deep_link_url} برای همه‌ی اپ‌های پشتیبانی‌شده."""
    if not sub_url:
        return {}
    enc_url = quote(sub_url, safe="")
    enc_name = quote(name or "NightNote", safe="")
    links: Dict[str, str] = {
        "v2rayng": f"v2rayng://install-sub?url={enc_url}",
        "hiddify": f"hiddify://import/{enc_url}",
        "clash": f"clash://install-config?url={enc_url}&name={enc_name}",
        "singbox": f"sing-box://import-remote-profile?url={enc_url}&name={enc_name}",
    }
    try:
        b64_sub = base64.urlsafe_b64encode(sub_url.encode()).decode().rstrip("=")
        links["shadowrocket"] = f"shadowrocket://add/sub://{b64_sub}?remark={enc_name}"
    except Exception:
        pass
    return links


# متادیتای نمایشی هر دکمه (اسم/دسته‌ی سیستم‌عامل غالب) — برای مرتب‌سازی UI
# سمت کلاینت (اندروید اول v2rayNG، iOS اول Shadowrocket) استفاده می‌شود.
APP_META = {
    "v2rayng":     {"label": "v2rayNG",      "platform": "android"},
    "hiddify":     {"label": "Hiddify",      "platform": "both"},
    "clash":       {"label": "Clash Meta",   "platform": "both"},
    "singbox":     {"label": "sing-box",     "platform": "both"},
    "shadowrocket": {"label": "Shadowrocket", "platform": "ios"},
}
