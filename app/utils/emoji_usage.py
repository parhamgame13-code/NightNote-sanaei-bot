# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""ایندکس محل استفاده هر ایموجی در متن‌ها و دکمه‌های ربات.

برای منوی «مدیریت ایموجی‌های پریمیوم» در پنل ادمین: ادمین باید ببیند هر
ایموجی ثبت‌شده دقیقاً کجای ربات به کار رفته (کدام بخش/متن/دکمه) تا بداند
حذف یا نگه‌داشتنش چه اثری دارد. سه منبع اسکن می‌شود:

  • متن‌های i18n (app/locales/fa.json و en.json) با برچسب فارسی خوانای
    هر کلید (KEY_LABELS_FA) — مثل «پیام خوش‌آمدگویی (شروع)»
  • متن‌های ویرایش‌شده در دیتابیس (BotText) که روی locale سوار می‌شوند
  • رشته‌های داخل کد هندلرها/کیبوردها/سرویس‌ها (برچسب دکمه‌ها و متن‌های
    هاردکد) با نام فارسی بخش بر اساس فایل — مثل «خرید اشتراک»

خروجی برای هر کاراکتر ایموجی، لیست (بخش، نمونه کوتاه متن) است؛ تکراری‌ها
حذف می‌شوند. اسکن کد کش می‌شود (کد در زمان اجرا عوض نمی‌شود) ولی متن‌های
دیتابیس هر بار تازه خوانده می‌شوند.
"""
from __future__ import annotations

import ast
import json
import os
import re
from functools import lru_cache
from typing import NamedTuple

_APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class EmojiUsage(NamedTuple):
    section: str  # نام خوانای فارسی بخش، مثل «خرید اشتراک»
    sample: str   # نمونه کوتاه متن/دکمه‌ای که ایموجی در آن آمده


# نام فارسی بخش بر اساس فایل منبع رشته‌ها.
_FILE_SECTIONS: dict[str, str] = {
    "handlers/start.py": "منوی اصلی و شروع",
    "handlers/buy.py": "خرید اشتراک",
    "handlers/wallet.py": "کیف پول",
    "handlers/payments.py": "پرداخت",
    "handlers/services.py": "سرویس‌های من",
    "handlers/referral.py": "دعوت دوستان",
    "handlers/misc.py": "پشتیبانی و آموزش",
    "handlers/admin.py": "پنل مدیریت",
    "keyboards/menus.py": "دکمه‌های منو",
    "services/settings_store.py": "تنظیمات پنل مدیریت",
    "services/provisioning.py": "تحویل سرویس",
    "scheduler.py": "اعلان‌های خودکار",
    "webserver/server.py": "صفحه اشتراک",
    "utils/helpers.py": "متن‌های کمکی",
}

# پوشه‌هایی که رشته‌هایشان اسکن می‌شود (هندلرها، کیبوردها، سرویس‌ها).
_SCAN_DIRS = ("handlers", "keyboards", "services")
_SCAN_FILES = ("scheduler.py", "webserver/server.py", "utils/helpers.py")
# فایل‌هایی که ایموجی‌های داخلشان «استفاده در متن ربات» حساب نمی‌شود:
# خودِ سیستم ایموجی پریمیوم و همین ایندکس.
_SKIP_FILES = {"utils/premium_emoji.py", "utils/emoji_usage.py"}

_TAG_RE = re.compile(r"<[^>]+>")
_PLACEHOLDER_RE = re.compile(r"\{[^{}]*\}")
_WS_RE = re.compile(r"\s+")


def _clean_sample(text: str, char: str, width: int = 64) -> str:
    """نمونه کوتاه و خوانا از متن، حول خودِ ایموجی: تگ HTML و placeholder
    حذف، فاصله‌ها جمع، و اگر بلند بود با «…» بریده می‌شود."""
    plain = _TAG_RE.sub("", text or "")
    plain = _PLACEHOLDER_RE.sub("…", plain)
    plain = _WS_RE.sub(" ", plain).strip().replace("«", '"').replace("»", '"')
    if len(plain) <= width:
        return plain
    idx = plain.find(char)
    if idx < 0:
        return plain[:width].rstrip() + "…"
    start = max(0, idx - width // 3)
    end = min(len(plain), start + width)
    start = max(0, end - width)
    snippet = plain[start:end].strip()
    if start > 0:
        snippet = "…" + snippet
    if end < len(plain):
        snippet += "…"
    return snippet


def _locale_texts() -> list[tuple[str, str, str, str]]:
    """(کلید، زبان، بخش، متن) برای همه متن‌های locale."""
    from app.utils.i18n import key_label

    out: list[tuple[str, str, str, str]] = []
    for lang in ("fa", "en"):
        path = os.path.join(_APP_DIR, "locales", f"{lang}.json")
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        if not isinstance(data, dict):
            continue
        for key, value in data.items():
            if isinstance(value, str) and value:
                section = key_label(key)
                if lang == "en":
                    section += " (English)"
                out.append((key, lang, section, value))
    return out


def _db_texts() -> tuple[list[tuple[str, str, str, str]], set[tuple[str, str]]]:
    """متن‌های ویرایش‌شده در DB + مجموعه (کلید، زبان)های overrideشده تا
    نسخه locale همان متن دوباره شمرده نشود."""
    from app.utils.i18n import key_label

    out: list[tuple[str, str, str, str]] = []
    overridden: set[tuple[str, str]] = set()
    try:
        from app.database.db import get_session
        from app.database.models import BotText
        with get_session() as s:
            rows = s.query(BotText).all()
            for row in rows:
                if row.value:
                    overridden.add((row.key, row.lang))
                    out.append((row.key, row.lang,
                                key_label(row.key) + " (متن ویرایش‌شده)",
                                row.value))
    except Exception:
        pass
    return out, overridden


def _docstring_nodes(tree: ast.AST) -> set[int]:
    """آیدی گره‌های docstring تا توضیحات کد «استفاده» حساب نشوند."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                ids.add(id(body[0].value))
    return ids


def _strings_in_file(path: str) -> list[str]:
    """همه رشته‌های ثابت یک فایل پایتون؛ تکه‌های ثابت f-string با «…»
    به هم چسبانده می‌شوند تا نمونه خوانا بماند."""
    try:
        with open(path, encoding="utf-8") as f:
            tree = ast.parse(f.read())
    except Exception:
        return []
    docstrings = _docstring_nodes(tree)
    strings: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            parts = [v.value if isinstance(v, ast.Constant)
                     and isinstance(v.value, str) else "…"
                     for v in node.values]
            joined = "".join(parts)
            if joined.strip("… "):
                strings.append(joined)
        elif (isinstance(node, ast.Constant) and isinstance(node.value, str)
              and id(node) not in docstrings):
            strings.append(node.value)
    return strings


@lru_cache(maxsize=1)
def _code_texts() -> tuple[tuple[str, str], ...]:
    """(بخش، متن) برای رشته‌های کد — کش‌شده، چون کد در زمان اجرا ثابت است."""
    out: list[tuple[str, str]] = []
    rel_paths: list[str] = []
    for folder in _SCAN_DIRS:
        folder_path = os.path.join(_APP_DIR, folder)
        try:
            names = sorted(os.listdir(folder_path))
        except OSError:
            continue
        rel_paths += [f"{folder}/{name}" for name in names
                      if name.endswith(".py")]
    rel_paths += list(_SCAN_FILES)
    for rel in rel_paths:
        if rel in _SKIP_FILES:
            continue
        section = _FILE_SECTIONS.get(rel, rel)
        for text in _strings_in_file(os.path.join(_APP_DIR, rel)):
            if text:
                out.append((section, text))
    return tuple(out)


def build_usage_index(chars) -> dict[str, list[EmojiUsage]]:
    """برای هر کاراکتر ایموجی، محل‌های استفاده‌اش در متن‌ها/دکمه‌های ربات.

    ترتیب: اول متن‌های i18n و ویرایش‌شده (دقیق‌ترین بخش)، بعد رشته‌های کد.
    ایموجی‌ای که هیچ‌جا نباشد لیست خالی می‌گیرد.
    """
    wanted = [c for c in dict.fromkeys(chars) if c]
    index: dict[str, list[EmojiUsage]] = {c: [] for c in wanted}
    if not wanted:
        return index
    seen: dict[str, set[tuple[str, str]]] = {c: set() for c in wanted}

    def add(section: str, text: str) -> None:
        for char in wanted:
            if char not in text:
                continue
            usage = EmojiUsage(section, _clean_sample(text, char))
            key = (usage.section, usage.sample)
            if key not in seen[char]:
                seen[char].add(key)
                index[char].append(usage)

    db_texts, overridden = _db_texts()
    for _key, _lang, section, text in db_texts:
        add(section, text)
    # متن انگلیسی فقط وقتی شمرده می‌شود که همان کلید در فارسی آن ایموجی را
    # نداشته باشد، وگرنه یک محل دوبار (fa/en) گزارش می‌شود.
    fa_keys_with: dict[str, set[str]] = {c: set() for c in wanted}
    locale_texts = _locale_texts()
    for key, lang, section, text in locale_texts:
        if (key, lang) in overridden:
            continue
        if lang == "fa":
            for char in wanted:
                if char in text:
                    fa_keys_with[char].add(key)
            add(section, text)
    for key, lang, section, text in locale_texts:
        if lang != "en" or (key, lang) in overridden:
            continue
        for char in wanted:
            if char in text and key not in fa_keys_with[char]:
                usage = EmojiUsage(section, _clean_sample(text, char))
                dedupe = (usage.section, usage.sample)
                if dedupe not in seen[char]:
                    seen[char].add(dedupe)
                    index[char].append(usage)
    for section, text in _code_texts():
        add(section, text)
    return index
