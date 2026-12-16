# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""کلاینت ارتباط با پنل سنایی (3x-ui) — نسخه‌ی هدف: v3.4.2 (پنل React جدید)

توجه مهم: 3x-ui برای این API عمومی (نسخه‌ی جدید React، از v3.0 به بعد) مستندات رسمی
و پایدار منتشر نکرده؛ مسیرهای زیر با بررسی رفتار واقعی پنل کشف و تست شده‌اند، نه از
روی یک Swagger رسمی. هر پنل v3.4.2 خودش این مستندات زنده را ارائه می‌دهد:
  GET  /panel/api-docs           رابط Swagger داخل پنل
  GET  /panel/api/openapi.json   اسپک OpenAPI کامل همان نسخه‌ی نصب‌شده
اگر بعد از آپدیت پنل خطای غیرمنتظره دیدید، این دو آدرس را روی سرور خودتان باز کنید
و مسیرهای پایین را با نسخه‌ی واقعی تطبیق دهید.

مسیرهای واقعی (طبق Swagger زنده‌ی خودِ پنل — این فورک کلاینت‌ها را Entity مستقل
زیر گروه /panel/api/clients مدیریت می‌کند، نه زیر /panel/api/inbounds):
  POST  /login                                     (نیازمند هدر X-CSRF-Token)
  GET   /panel/api/inbounds/list
  POST  /panel/api/clients/add                     body: {"client": {...}, "inboundIds": [id]}
  POST  /panel/api/clients/update/{email}          body: مثل add (کلید = email، نه uuid)
  POST  /panel/api/clients/del/{email}
  GET   /panel/api/clients/traffic/{email}         -> {up, down, total, enable}
  POST  /panel/api/clients/resetTraffic/{email}
  POST  /panel/api/setting/all                      -> برای ساخت لینک Subscription
(نکته‌ی تاریخی: نسخه‌ی خیلی قدیمی این فایل از /panel/api/clients/get/{email} برای
ترافیک استفاده می‌کرد که entity کلاینت را برمی‌گرداند نه لزوماً ترافیک را؛ مسیر درست
همان /panel/api/clients/traffic/{email} است.)

احراز هویت:
  • اگر token تنظیم شده باشد  -> هدر Authorization: Bearer {token}  (ساده، توصیه‌شده،
    و تنها روشی که با 2FA فعال روی اکانت پنل هم کار می‌کند — از Settings › API Tokens
    در پنل v3.4.2 بسازید)
  • در غیر این صورت           -> لاگین با username/password + کوکی + X-CSRF-Token
    (نکته: از v3.4.0 به بعد، اگر روی اکانت پنل 2FA فعال باشد، لاگین با
    یوزر/پس به‌تنهایی جواب نمی‌دهد و باید به‌جای آن از API Token استفاده کرد)
"""
from __future__ import annotations

import base64
import random
import re
import json
import time
import uuid as uuidlib
from typing import Any, Dict, List, Optional

import aiohttp

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


class XUIError(Exception):
    pass


class XUIClient:
    def __init__(self, base_url: str, username: str = "", password: str = "",
                 sni: str = "", token: str = "", verify_ssl: bool = False):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.sni = sni
        self.token = (token or "").strip()
        # اگر True باشد گواهی SSL پنل بررسی می‌شود (برای دامنه‌ی واقعی با گواهی معتبر).
        # برای گواهی self-signed مقدار False بماند (پیش‌فرض).
        self.verify_ssl = bool(verify_ssl)
        self._cookie: Optional[str] = None
        self._csrf: Optional[str] = None
        self._sub_base: Optional[str] = None
        # یک ClientSession برای کل عمر این کلاینت نگه‌داری و بازاستفاده می‌شود
        # (به‌جای ساخت session جدید در هر درخواست).
        self._session: Optional[aiohttp.ClientSession] = None

    # ---------- احراز هویت ----------
    async def _fetch_csrf(self, session: aiohttp.ClientSession):
        """صفحه‌ی پنل را می‌گیرد و (csrf, cookie) را برمی‌گرداند."""
        async with session.get(f"{self.base_url}/", headers={"User-Agent": UA}) as resp:
            html = await resp.text()
            cookies = resp.headers.getall("Set-Cookie", [])
            cookie = "; ".join(c.split(";")[0] for c in cookies) if cookies else None
        m = re.search(r'name="csrf-token" content="([^"]+)"', html)
        return (m.group(1) if m else None), cookie

    async def get_openapi_version(self) -> Optional[str]:
        """بررسی سریع در دسترس‌بودن پنل از روی اسپک رسمی OpenAPI (بدون نیاز به لاگین).

        این مسیر (GET /panel/api/openapi.json) توسط خود 3x-ui v3.3+ مستند و سرو می‌شود؛
        فقط برای «تست اتصال» استفاده می‌شود، نه برای عملیات واقعی روی کلاینت‌ها.
        خروجی: رشته‌ی نسخه (info.version) در صورت موفقیت، وگرنه None.
        """
        try:
            s = await self._get_session()
            async with s.get(f"{self.base_url}/panel/api/openapi.json",
                             headers={"Accept": "application/json", "User-Agent": UA}) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
            return ((data or {}).get("info") or {}).get("version")
        except Exception:
            return None

    async def _ensure_login(self, session: aiohttp.ClientSession) -> None:
        if self.token:
            return  # با توکن نیازی به لاگین نیست
        if self._cookie and self._csrf:
            return
        csrf, cookie = await self._fetch_csrf(session)
        headers = {"User-Agent": UA, "Accept": "application/json"}
        if csrf:
            headers["X-CSRF-Token"] = csrf
        if cookie:
            headers["Cookie"] = cookie
        async with session.post(
            f"{self.base_url}/login",
            json={"username": self.username, "password": self.password},
            headers=headers,
        ) as resp:
            data = await resp.json(content_type=None)
            new_cookies = resp.headers.getall("Set-Cookie", [])
            if new_cookies:
                cookie = "; ".join(c.split(";")[0] for c in new_cookies)
            if not data.get("success"):
                msg = data.get("msg") or ""
                hint = ""
                # از v3.4.0 به بعد، اگر 2FA روی اکانت پنل فعال باشد، لاگین با
                # یوزر/پس به‌تنهایی رد می‌شود؛ چون این کلاینت نمی‌تواند کد 2FA
                # وارد کند، در این حالت باید از API Token استفاده شود.
                if any(k in msg.lower() for k in ("2fa", "otp", "code", "verif")):
                    hint = (" — اگر روی اکانت پنل ورود دو مرحله‌ای (2FA) فعال است، "
                            "لاگین خودکار با یوزر/پس ممکن نیست؛ از Settings › API Tokens "
                            "در پنل یک توکن بسازید و آن را در تنظیمات این پنل وارد کنید.")
                raise XUIError(f"ورود به پنل ناموفق: {msg}{hint}")
        self._cookie = cookie
        # توکن CSRF بعد از لاگین تازه می‌شود
        new_csrf, _ = await self._fetch_csrf(session)
        self._csrf = new_csrf or csrf

    def _headers(self) -> Dict[str, str]:
        h = {"Accept": "application/json, text/plain, */*", "User-Agent": UA,
             "Referer": f"{self.base_url}/"}
        if self.token:
            h["Authorization"] = f"Bearer {self.token}"
        else:
            if self._cookie:
                h["Cookie"] = self._cookie
            if self._csrf:
                h["X-CSRF-Token"] = self._csrf
        return h

    async def _get_session(self) -> aiohttp.ClientSession:
        """session نگه‌داشته‌شده را برمی‌گرداند و در صورت نبود/بسته‌بودن می‌سازد."""
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=25)
            # verify_ssl=True -> بررسی گواهی (دامنه‌ی واقعی)؛ False -> بدون بررسی (self-signed)
            connector = aiohttp.TCPConnector(ssl=True if self.verify_ssl else False)
            self._session = aiohttp.ClientSession(timeout=timeout, connector=connector)
        return self._session

    async def close(self) -> None:
        """بستن session نگه‌داشته‌شده. پس از پایان کار با کلاینت باید صدا زده شود."""
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

    async def __aenter__(self) -> "XUIClient":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.close()

    async def _request(self, method: str, path: str, allow_404: bool = False, **kw) -> Dict[str, Any]:
        s = await self._get_session()
        await self._ensure_login(s)
        url = f"{self.base_url}{path}"
        async with s.request(method, url, headers=self._headers(), **kw) as resp:
            raw = await resp.text()
            # اگر سشن منقضی شده بود یک بار دوباره لاگین کن
            if resp.status in (401, 403) and not self.token:
                self._cookie = self._csrf = None
                await self._ensure_login(s)
                async with s.request(method, url, headers=self._headers(), **kw) as resp2:
                    raw = await resp2.text()
                    resp = resp2
            if allow_404 and resp.status == 404:
                return {"success": False, "msg": "404"}
            try:
                data = json.loads(raw) if raw else None
            except json.JSONDecodeError:
                data = None
            if not isinstance(data, dict):
                snippet = (raw or "(پاسخ خالی)")[:200]
                raise XUIError(
                    f"پاسخ نامعتبر از پنل برای {path} (HTTP {resp.status}): {snippet}"
                )
            return data

    # ---------- API عمومی ----------
    async def test_connection(self) -> bool:
        try:
            await self.list_inbounds()
            return True
        except Exception:
            return False

    async def list_inbounds(self) -> List[Dict[str, Any]]:
        data = await self._request("GET", "/panel/api/inbounds/list")
        if not data.get("success"):
            raise XUIError(data.get("msg", "خطا در دریافت inboundها"))
        return data.get("obj", [])

    def _build_client(self, client_uuid, email, total_gb, expire_days,
                      flow, enable=True, total_mb=None, expire_hours=None,
                      limit_ip=0):
        # محاسبه‌ی زمان انقضا: ساعت بر روز اولویت دارد (برای تست رایگان)
        expiry_ms = 0
        if expire_hours and expire_hours > 0:
            expiry_ms = int((time.time() + expire_hours * 3600) * 1000)
        elif expire_days and expire_days > 0:
            expiry_ms = int((time.time() + expire_days * 86400) * 1000)
        # محاسبه‌ی حجم: مگابایت بر گیگابایت اولویت دارد (برای تست رایگان)
        if total_mb is not None and total_mb > 0:
            total_bytes = int(total_mb) * 1024 ** 2
        else:
            total_bytes = int(total_gb) * 1024 ** 3 if total_gb else 0
        return {
            "id": client_uuid,
            "email": email,
            "subId": email,            # subId = email تا لینک ساب قابل ساخت باشد
            "flow": flow,
            "limitIp": int(limit_ip or 0),
            "totalGB": total_bytes,
            "expiryTime": expiry_ms,
            "enable": enable,
            "tgId": 0,
            "comment": "",
            "reset": 0,
        }, expiry_ms

    async def add_client(
        self,
        inbound_id: int,
        email: str,
        total_gb: int = 0,
        expire_days: int = 0,
        flow: str = "xtls-rprx-vision",
        total_mb: Optional[int] = None,
        expire_hours: Optional[float] = None,
        limit_ip: int = 0,
        extra_inbound_ids: Optional[List[int]] = None,
    ) -> Dict[str, Any]:
        """ساخت کلاینت جدید روی inbound مشخص.
        total_gb=0 یعنی نامحدود، expire_days=0 یعنی بدون انقضا.
        برای تست رایگان می‌توان total_mb و expire_hours را داد (اولویت بالاتر).
        limit_ip=0 یعنی نامحدود؛ عددی مثل ۱ یا ۲ یعنی حداکثر تعداد IP هم‌زمان مجاز.
        extra_inbound_ids: اگر داده شود، همان کلاینت (همان uuid/email) علاوه بر
        inbound_id اصلی، روی این inbound های اضافه هم ساخته می‌شود (همه در یک
        درخواست) — برای پنل‌هایی که چند inbound/لوکیشن قابل‌فروش دارند."""
        client_uuid = str(uuidlib.uuid4())
        client, expiry_ms = self._build_client(
            client_uuid, email, total_gb, expire_days, flow,
            total_mb=total_mb, expire_hours=expire_hours, limit_ip=limit_ip,
        )
        inbound_ids = [int(inbound_id)]
        for extra in (extra_inbound_ids or []):
            extra = int(extra)
            if extra not in inbound_ids:
                inbound_ids.append(extra)
        # این پنل کلاینت‌ها را به‌صورت Entity مستقل زیر /panel/api/clients مدیریت می‌کند
        # (طبق مستندات Swagger زنده‌ی خودِ پنل)، نه زیر /panel/api/inbounds.
        body = {"client": client, "inboundIds": inbound_ids}
        data = await self._request("POST", "/panel/api/clients/add", json=body)
        if not data.get("success"):
            raise XUIError(data.get("msg", "ساخت کلاینت ناموفق بود"))
        return {"uuid": client_uuid, "email": email,
                "expiry_ms": expiry_ms, "subId": email}

    async def update_client(
        self,
        inbound_id: int,
        client_uuid: str,
        email: str,
        total_gb: int,
        expire_days: int,
        enable: bool = True,
        flow: str = "xtls-rprx-vision",
        limit_ip: int = 0,
        extra_inbound_ids: Optional[List[int]] = None,
    ) -> bool:
        client, _ = self._build_client(
            client_uuid, email, total_gb, expire_days, flow, enable=enable,
            limit_ip=limit_ip,
        )
        inbound_ids = [int(inbound_id)]
        for extra in (extra_inbound_ids or []):
            extra = int(extra)
            if extra not in inbound_ids:
                inbound_ids.append(extra)
        # مسیر واقعی این پنل: POST /panel/api/clients/update/{email}
        # (کلید شناسایی کلاینت برای آپدیت/حذف روی این پنل، email است نه uuid)
        body = {"client": client, "inboundIds": inbound_ids}
        data = await self._request(
            "POST", f"/panel/api/clients/update/{email}", json=body
        )
        return bool(data.get("success"))

    async def find_client_anywhere(self, email: str) -> Optional[Dict[str, Any]]:
        """کلاینتی با این email را در همه‌ی inboundهای پنل جست‌وجو می‌کند و اولین
        نمونه‌ی پیداشده را برمی‌گرداند (سازگار با کدهای قدیمی). اگر کلاینت روی چند
        inbound هم‌زمان باشد (مثلاً دستی به چند inbound اضافه شده)، برای دیدن همه‌ی
        نمونه‌ها از find_client_everywhere استفاده کنید."""
        matches = await self.find_client_everywhere(email)
        return matches[0] if matches else None

    async def find_client_everywhere(self, email: str) -> List[Dict[str, Any]]:
        """کلاینتی با این email را در همه‌ی inboundهای پنل جست‌وجو می‌کند و
        **همه‌ی** نمونه‌های پیداشده را برمی‌گرداند (نه فقط اولی) — چون یک کلاینت
        می‌تواند هم‌زمان روی چند inbound باشد (مثلاً یکی از طریق بات ساخته شده و
        بعداً دستی از پنل به inbound دیگری هم اضافه شده). برای عیب‌یابی دقیق
        (مثلاً چرا تغییرات یک inbound خاص توی ساب دیده نمی‌شود)."""
        inbounds = await self.list_inbounds()
        found: List[Dict[str, Any]] = []
        for ib in inbounds:
            raw_settings = ib.get("settings")
            if isinstance(raw_settings, dict):
                settings_obj = raw_settings
            elif isinstance(raw_settings, (str, bytes, bytearray)) and raw_settings:
                try:
                    settings_obj = json.loads(raw_settings)
                except json.JSONDecodeError:
                    continue
            else:
                continue
            clients = settings_obj.get("clients") or []
            target = next((c for c in clients if c.get("email") == email), None)
            if target:
                found.append({
                    "inbound_id": int(ib.get("id")),
                    "inbound_remark": ib.get("remark", ""),
                    "enable": bool(target.get("enable", True)),
                    "subId": target.get("subId", ""),
                    "expiryTime": int(target.get("expiryTime") or 0),
                    "totalGB": int(target.get("totalGB") or 0),
                })
        return found

    async def fix_client_sub_id_verbose(self, inbound_id: int, email: str) -> Dict[str, Any]:
        """نسخه‌ی پرحرفِ fix_client_sub_id — برای عیب‌یابی، دقیقاً می‌گوید
        کلاینت پیدا شد یا نه، subId قبل/بعد چی بود، و خودِ پنل به درخواست
        اصلاح چی جواب داد (raw msg).

        نکته‌ی مهم: یک کلاینت (یک email) ممکن است هم‌زمان روی چند inbound باشد
        (مثلاً یکی از طریق بات ساخته شده و بعداً دستی از پنل به inbound دیگری هم
        اضافه شده). قبلاً این تابع به محض پیدا کردن اولین نمونه متوقف می‌شد و
        نمونه‌های روی inboundهای دیگر اصلاً بررسی نمی‌شدند — یعنی اگر subId
        نمونه‌ی inbound دوم خراب بود، هیچ‌وقت اصلاح نمی‌شد و کانفیگ‌های آن
        inbound برای همیشه از ساب حذف می‌ماند. حالا همه‌ی نمونه‌ها بررسی/اصلاح
        می‌شوند و نتیجه‌ی هرکدام جداگانه در "matches" برمی‌گردد."""
        inbounds = await self.list_inbounds()
        ordered = sorted(
            inbounds, key=lambda x: 0 if int(x.get("id", -1)) == int(inbound_id) else 1)
        matches: List[Dict[str, Any]] = []
        for ib in ordered:
            raw_settings = ib.get("settings")
            if isinstance(raw_settings, dict):
                settings_obj = raw_settings
            elif isinstance(raw_settings, (str, bytes, bytearray)) and raw_settings:
                try:
                    settings_obj = json.loads(raw_settings)
                except json.JSONDecodeError:
                    continue
            else:
                continue
            clients = settings_obj.get("clients") or []
            target = next((c for c in clients if c.get("email") == email), None)
            if not target:
                continue
            real_inbound_id = int(ib.get("id"))
            old_sub_id = target.get("subId", "")
            if old_sub_id == email:
                matches.append({"inbound_id": real_inbound_id,
                                 "old_sub_id": old_sub_id, "already_ok": True})
                continue
            target["subId"] = email
            body = {"client": target, "inboundIds": [real_inbound_id]}
            data = await self._request(
                "POST", f"/panel/api/clients/update/{email}", json=body)
            matches.append({
                "inbound_id": real_inbound_id,
                "old_sub_id": old_sub_id, "already_ok": False,
                "api_success": bool(data.get("success")),
                "api_msg": data.get("msg", ""),
            })
        if not matches:
            return {"found": False, "matches": []}
        # سازگاری با کدهای قدیمی: فیلدهای تخت هم از روی اولین match پر می‌شوند
        first = matches[0]
        return {"found": True, "matches": matches, **first}

    async def fix_client_sub_id(self, inbound_id: int, email: str) -> bool:
        """فقط subId کلاینت را برابر email می‌کند، بدون دست‌زدن به هیچ فیلد
        دیگری (انقضا/حجم/فعال‌بودن/flow/...). برای کلاینت‌های قدیمی/دستی‌ای که
        subId اصلی‌شان (که پنل موقع ساخت به‌صورت رندوم می‌دهد) با email یکی
        نیست و به همین دلیل لینک ساب ربات (که همیشه base+email می‌سازد) روی
        آن‌ها کار نمی‌کند. برخلاف update_client، اینجا کل شیء کلاینت را از
        خودِ پنل می‌خوانیم و فقط همین یک فیلد را عوض می‌کنیم — تا هیچ مقدار
        دیگری (مثلاً تاریخ انقضا) به‌خاطر بازسازی از نو جابه‌جا نشود.

        کلاینت ممکن است روی inbound دیگری غیر از inbound_id پیش‌فرض پنل باشد
        (مثلاً وقتی دستی یا با ابزار دیگری روی یک inbound متفاوت ساخته شده)،
        پس اول همان inbound پیش‌فرض چک می‌شود و اگر پیدا نشد، همه‌ی
        inboundهای پنل جست‌وجو می‌شوند.

        نکته‌ی مهم: کلاینت ممکن است هم‌زمان روی **چند** inbound باشد (مثلاً
        یکی از طریق بات ساخته شده و بعداً دستی از پنل به inbound دیگری هم
        اضافه شده). قبلاً این تابع به محض اصلاح/تأیید اولین نمونه بلافاصله
        return می‌کرد و نمونه‌های روی inboundهای دیگر اصلاً بررسی نمی‌شدند —
        یعنی اگر subId نمونه‌ی inbound دوم خراب بود، هیچ‌وقت اصلاح نمی‌شد و
        کانفیگ‌های آن inbound برای همیشه از ساب (لینک هوشمند) حذف می‌ماند،
        حتی اگر تغییراتی مثل دامنه/پورت روی همان inbound داده شود. حالا همه‌ی
        نمونه‌ها چک و در صورت نیاز اصلاح می‌شوند.

        خروجی: True اگر حداقل یک نمونه پیدا شد و (از قبل درست بود یا با
        موفقیت اصلاح شد)."""
        inbounds = await self.list_inbounds()
        ordered = sorted(
            inbounds, key=lambda x: 0 if int(x.get("id", -1)) == int(inbound_id) else 1)
        found_any = False
        all_ok = True
        for ib in ordered:
            raw_settings = ib.get("settings")
            if isinstance(raw_settings, dict):
                settings_obj = raw_settings
            elif isinstance(raw_settings, (str, bytes, bytearray)) and raw_settings:
                try:
                    settings_obj = json.loads(raw_settings)
                except json.JSONDecodeError:
                    continue
            else:
                continue
            clients = settings_obj.get("clients") or []
            target = next((c for c in clients if c.get("email") == email), None)
            if not target:
                continue
            found_any = True
            if target.get("subId") == email:
                continue  # این نمونه از قبل درست بوده، برو سراغ inbound بعدی
            target["subId"] = email
            real_inbound_id = int(ib.get("id"))
            body = {"client": target, "inboundIds": [real_inbound_id]}
            data = await self._request(
                "POST", f"/panel/api/clients/update/{email}", json=body)
            if not data.get("success"):
                all_ok = False
        return found_any and all_ok

    async def get_client_traffic(self, email: str) -> Optional[Dict[str, Any]]:
        # طبق مستندات زنده‌ی پنل: GET /panel/api/clients/traffic/{email}
        # (نه /panel/api/clients/get/{email} که یک entity متفاوت -بدون تضمین شامل
        # ترافیک- برمی‌گرداند، و نه /panel/api/inbounds/getClientTraffics که اصلاً
        # روی این پنل وجود ندارد.)
        data = await self._request(
            "GET", f"/panel/api/clients/traffic/{email}", allow_404=True
        )
        if not data.get("success"):
            return None
        obj = data.get("obj")
        if not obj:
            return None
        up = int(obj.get("up") or obj.get("uplink") or 0)
        down = int(obj.get("down") or obj.get("downlink") or 0)
        total = int(obj.get("total") or obj.get("totalGB") or 0)
        enable = obj.get("enable")
        return {"up": up, "down": down, "total": total, "enable": enable}

    async def get_all_clients(self, inbound_id: int) -> List[Dict[str, Any]]:
        """همه‌ی کلاینت‌های یک inbound را برمی‌گرداند — چه از طریق بات ساخته شده باشند
        چه دستی توی پنل (برای Sync/Import کلاینت‌های قدیمی).
        هر آیتم: {uuid, email, total_gb_bytes, expiry_ms, enable, up, down}"""
        inbounds = await self.list_inbounds()
        ib = next((x for x in inbounds if int(x.get("id", -1)) == int(inbound_id)), None)
        if not ib:
            return []
        raw_settings = ib.get("settings")
        if isinstance(raw_settings, dict):
            settings_obj = raw_settings
        elif isinstance(raw_settings, (str, bytes, bytearray)) and raw_settings:
            try:
                settings_obj = json.loads(raw_settings)
            except json.JSONDecodeError:
                settings_obj = {}
        else:
            settings_obj = {}
        clients = settings_obj.get("clients") or []
        stats_by_email = {c.get("email"): c for c in (ib.get("clientStats") or [])}
        result = []
        for c in clients:
            email = c.get("email") or ""
            uuid_val = c.get("id") or ""
            if not uuid_val or not email:
                continue
            stat = stats_by_email.get(email, {})
            result.append({
                "uuid": uuid_val,
                "email": email,
                "total_gb_bytes": int(c.get("totalGB") or 0),
                "expiry_ms": int(c.get("expiryTime") or 0),
                "enable": bool(c.get("enable", True)),
                "up": int(stat.get("up") or 0),
                "down": int(stat.get("down") or 0),
            })
        return result

    async def reset_client_traffic(self, inbound_id: int, email: str) -> bool:
        # مسیر واقعی: POST /panel/api/clients/resetTraffic/{email}
        data = await self._request(
            "POST", f"/panel/api/clients/resetTraffic/{email}"
        )
        return bool(data.get("success"))

    async def set_client_enable(
        self, inbound_id: int, client_uuid: str, email: str,
        total_gb: int, expire_days: int, enable: bool
    ) -> bool:
        return await self.update_client(
            inbound_id, client_uuid, email, total_gb, expire_days, enable=enable
        )

    async def delete_client(self, inbound_id: int, email: str) -> bool:
        """حذف کلاینت با email. مسیر واقعی این پنل: POST /panel/api/clients/del/{email}
        (این پنل کلاینت‌ها را با email شناسایی می‌کند، نه uuid)."""
        data = await self._request("POST", f"/panel/api/clients/del/{email}")
        return bool(data.get("success"))

    # ---------- لینک Subscription ----------
    async def _get_sub_base(self) -> str:
        """لینک پایه‌ی ساب را از تنظیمات پنل می‌سازد و کش می‌کند."""
        if self._sub_base is not None:
            return self._sub_base
        try:
            data = await self._request("POST", "/panel/api/setting/all")
            obj = data.get("obj", {}) if isinstance(data, dict) else {}
            sub_port = obj.get("subPort", 2096)
            sub_path = obj.get("subPath", "/sub/")
            sub_domain = obj.get("subDomain", "")
            has_tls = bool(obj.get("subCertFile") or obj.get("subKeyFile"))
            scheme = "https" if has_tls else "http"
            host = sub_domain or self.base_url.split("//")[-1].split(":")[0].split("/")[0]
            if not sub_path.startswith("/"):
                sub_path = "/" + sub_path
            if not sub_path.endswith("/"):
                sub_path = sub_path + "/"
            self._sub_base = f"{scheme}://{host}:{sub_port}{sub_path}"
        except Exception:
            self._sub_base = ""
        return self._sub_base

    async def build_sub_link(self, inbound_id: int, client_uuid: str, email: str) -> str:
        """لینک Subscription کاربر (همه‌ی کانفیگ‌ها را یکجا می‌دهد). subId=email است."""
        base = await self._get_sub_base()
        if not base:
            return ""
        return f"{base}{email}"


def make_client_from_panel(panel) -> XUIClient:
    """ساخت کلاینت از روی رکورد دیتابیس Panel"""
    return XUIClient(
        panel.base_url,
        panel.username or "",
        panel.password or "",
        panel.sni or "",
        getattr(panel, "token", "") or "",
        bool(getattr(panel, "verify_ssl", False)),
    )


# ══════════════════════════════════════════════════════════════════════
# کانفیگ تکی کلاینت (vless/vmess/trojan/ss) + جایگزینی آی‌پی تمیز پشت کلادفلر
# ══════════════════════════════════════════════════════════════════════
async def fetch_sub_raw_debug(sub_link: str, verify_ssl: bool = False) -> Dict[str, Any]:
    """مثل fetch_sub_raw_configs، ولی به‌جای بلعیدن خطا/جزئیات، وضعیت خام
    HTTP را برمی‌گرداند — برای عیب‌یابی دستی وقتی معلوم نیست چرا لینک ساب
    خالی برمی‌گردد (404؟ صفحه‌ی خطا؟ خالی؟ اتصال رد شد؟)."""
    if not sub_link:
        return {"ok": False, "error": "لینک خالی است"}
    try:
        connector = aiohttp.TCPConnector(ssl=bool(verify_ssl))
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as sess:
            async with sess.get(sub_link, headers={"User-Agent": UA}) as resp:
                raw = await resp.text()
                return {
                    "ok": True, "status": resp.status,
                    "content_type": resp.headers.get("Content-Type", ""),
                    "body_len": len(raw),
                    "body_preview": raw[:300],
                }
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def fetch_sub_raw_configs(sub_link: str, verify_ssl: bool = False) -> List[str]:
    """محتوای لینک Subscription را می‌گیرد و لیست کانفیگ‌های خام (هر خط یک لینک) را برمی‌گرداند.

    خروجی معمول این لینک، یک متن base64 شده است که پس از دیکد، خط‌به‌خط
    شامل vless://... / vmess://... / trojan://... / ss://... می‌شود.
    """
    if not sub_link:
        return []
    try:
        connector = aiohttp.TCPConnector(ssl=bool(verify_ssl))
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout, connector=connector) as sess:
            async with sess.get(sub_link, headers={"User-Agent": UA}) as resp:
                raw = (await resp.text()).strip()
    except Exception:
        return []
    if not raw:
        return []
    text = raw
    try:
        padded = raw + "=" * (-len(raw) % 4)
        decoded = base64.b64decode(padded).decode("utf-8", "ignore")
        if "://" in decoded:
            text = decoded
    except Exception:
        pass
    return [ln.strip() for ln in text.splitlines() if ln.strip() and "://" in ln]


def swap_config_host(link: str, new_host: str) -> str:
    """آدرس (address) داخل یک لینک کانفیگ را با new_host جایگزین می‌کند؛
    بقیه‌ی فیلدها (sni/host header/path/encryption/...) دست‌نخورده می‌مانند."""
    if not link or not new_host:
        return link
    try:
        if link.startswith("vmess://"):
            b64 = link[len("vmess://"):]
            padded = b64 + "=" * (-len(b64) % 4)
            obj = json.loads(base64.b64decode(padded).decode("utf-8", "ignore"))
            obj["add"] = new_host
            new_b64 = base64.b64encode(
                json.dumps(obj, ensure_ascii=False).encode("utf-8")
            ).decode("utf-8")
            return "vmess://" + new_b64
        m = re.match(
            r'^(?P<scheme>[a-zA-Z0-9+.\-]+://)(?P<user>[^@]+)@(?P<host>[^:/?#]+)(?P<rest>.*)$',
            link,
        )
        if not m:
            return link
        return f"{m.group('scheme')}{m.group('user')}@{new_host}{m.group('rest')}"
    except Exception:
        return link


def get_remark(link: str) -> str:
    """نام (remark/ps) فعلیِ داخل یک لینک کانفیگ خام را استخراج می‌کند — همان
    چیزی که پنل موقع ساخت کانفیگ برای آن inbound/کلاینت گذاشته (مثلاً چیزی
    که تو 3x-ui در remark هر inbound تایپ کرده‌ای). اگر لینک قابل‌پارس نبود،
    رشته‌ی خالی برمی‌گرداند (fail-soft)."""
    if not link:
        return ""
    try:
        if link.startswith("vmess://"):
            b64 = link[len("vmess://"):]
            padded = b64 + "=" * (-len(b64) % 4)
            obj = json.loads(base64.b64decode(padded).decode("utf-8", "ignore"))
            return str(obj.get("ps") or "")
        if "#" in link:
            from urllib.parse import unquote
            return unquote(link.split("#", 1)[1])
    except Exception:
        pass
    return ""


# نگاشت کلیدواژه‌های رایج نام کشور/شهرِ لوکیشن سرورهای VPN (که معمولاً ادمین‌ها
# داخل remark هر inbound در 3x-ui می‌نویسند، مثلاً "DE-Frankfurt" یا "Germany")
# به یک لیبل یکدست با پرچم. هر ورودی: (کلیدواژه‌های ممکن به‌صورت lower-case، لیبل نهایی).
# نکته‌ی مهم: کلیدواژه‌ها عمداً «ریشه»ی کلمه‌اند (مثلاً "german" نه "germany")
# تا هم فرم صفت (German) هم اسم کشور (Germany) هم هر پیشوند/پسوند دیگری که
# ادمین دستی تایپ کرده (مثل "Note01_German" یا "Note01_Netherland" — بدون s)
# را با یک substring ساده تشخیص بدهد؛ سخت‌گیری بیش‌ازحد روی املای دقیق باعث
# می‌شود remarkهای واقعی (که همیشه دستوری کامل نیستند) تشخیص داده نشوند.
_LOCATION_MARKERS: List[tuple] = [
    (("german", "deutschland", "frankfurt", "🇩🇪"), "🇩🇪 Germany"),
    (("netherland", "holland", "amsterdam", "🇳🇱"), "🇳🇱 Netherlands"),
    (("finland", "finn", "helsinki", "🇫🇮"), "🇫🇮 Finland"),
    (("france", "french", "paris", "🇫🇷"), "🇫🇷 France"),
    (("turkey", "turkish", "istanbul", "🇹🇷"), "🇹🇷 Turkey"),
    (("united states", "usa", "america", "🇺🇸"), "🇺🇸 USA"),
    (("united kingdom", "britain", "london", "england", "🇬🇧"), "🇬🇧 UK"),
    (("canada", "canadian", "🇨🇦"), "🇨🇦 Canada"),
    (("sweden", "swedish", "stockholm", "🇸🇪"), "🇸🇪 Sweden"),
    (("poland", "polish", "warsaw", "🇵🇱"), "🇵🇱 Poland"),
    (("uae", "dubai", "emirates", "🇦🇪"), "🇦🇪 UAE"),
    (("singapore", "🇸🇬"), "🇸🇬 Singapore"),
    (("japan", "japanese", "tokyo", "🇯🇵"), "🇯🇵 Japan"),
    (("iran", "🇮🇷"), "🇮🇷 Iran"),
]


def detect_location_label(remark: str) -> Optional[str]:
    """از روی متن remark یک inbound (همان‌طور که ادمین داخل پنل 3x-ui نوشته)
    لیبل لوکیشن (با پرچم) را حدس می‌زند. اگر چیزی تشخیص داده نشد None
    برمی‌گرداند — fail-soft، هیچ‌وقت خطا نمی‌دهد."""
    if not remark:
        return None
    text = remark.lower()
    for keywords, label in _LOCATION_MARKERS:
        for kw in keywords:
            if kw in text:
                return label
    # کد دو-حرفی کشور به‌صورت کلمه‌ی مجزا (نه بخشی از یک کلمه‌ی دیگر)، مثل
    # "DE" یا "NL" که خیلی رایج‌اند؛ عمداً بعد از کلیدواژه‌های کامل چک می‌شود
    # تا false-positive کمتر شود (مثلاً "DE" داخل کلمه‌ی دیگری تطبیق نخورد).
    two_letter = {
        "de": "🇩🇪 Germany", "nl": "🇳🇱 Netherlands", "fi": "🇫🇮 Finland",
        "fr": "🇫🇷 France", "tr": "🇹🇷 Turkey", "us": "🇺🇸 USA", "uk": "🇬🇧 UK",
        "gb": "🇬🇧 UK", "ca": "🇨🇦 Canada", "se": "🇸🇪 Sweden", "pl": "🇵🇱 Poland",
        "ae": "🇦🇪 UAE", "sg": "🇸🇬 Singapore", "jp": "🇯🇵 Japan", "ir": "🇮🇷 Iran",
    }
    for token in re.split(r"[^a-z]+", text):
        if token in two_letter:
            return two_letter[token]
    return None


def pick_clean_ip(clean_ips: str) -> Optional[str]:
    """یکی از آی‌پی‌های تمیز ثبت‌شده (هرکدام در یک خط) را به‌صورت تصادفی انتخاب می‌کند.

    (نگه‌داشته‌شده برای سازگاری با کدهای قدیمی؛ برای چند-آی‌پی از pick_clean_ips استفاده کنید.)
    """
    ips = [ln.strip() for ln in (clean_ips or "").splitlines() if ln.strip()]
    return random.choice(ips) if ips else None


def pick_clean_ips(clean_ips: str, count: int) -> List[str]:
    """تا `count` آی‌پی تمیز یکتا (بدون تکرار) از لیست ثبت‌شده انتخاب می‌کند.

    اگر تعداد آی‌پی‌های موجود کمتر از count باشد، همه‌ی آی‌پی‌های موجود (بدون تکرار
    ساختگی) برگردانده می‌شود — چون تکرار یک آی‌پی چیزی به «تمیز بودن» اضافه نمی‌کند.

    (نگه‌داشته‌شده برای سازگاری با کدهای قدیمی/جاهایی که healthcheck لازم ندارند؛
    برای انتخاب هوشمند بر اساس سلامت/سرعت واقعی از get_ranked_clean_ips در
    app.services.ip_healthcheck همراه با این تابع استفاده کنید — نگاه کنید به
    build_client_configs.)
    """
    ips = [ln.strip() for ln in (clean_ips or "").splitlines() if ln.strip()]
    if not ips or count <= 0:
        return []
    ips = list(dict.fromkeys(ips))  # حذف تکراری‌های احتمالی، با حفظ ترتیب
    random.shuffle(ips)
    return ips[:count]


def extract_port(link: str) -> int:
    """پورت را از داخل یک لینک کانفیگ خام (vless/vmess/trojan/ss) استخراج می‌کند.
    برای healthcheck آی‌پی‌های تمیز لازم است (باید همان پورتی که کلاینت واقعی
    با آن وصل می‌شود چک شود، نه یک پورت فرضی). در صورت هر خطایی 443 برمی‌گردد
    (fail-soft — پورت پیش‌فرض رایج‌ترین حالت است)."""
    try:
        if link.startswith("vmess://"):
            b64 = link[len("vmess://"):]
            padded = b64 + "=" * (-len(b64) % 4)
            obj = json.loads(base64.b64decode(padded).decode("utf-8", "ignore"))
            return int(obj.get("port") or 443)
        m = re.search(r'@[^:/?#]+:(\d+)', link)
        if m:
            return int(m.group(1))
    except Exception:
        pass
    return 443


def set_remark_suffix(link: str, suffix: str) -> str:
    """به نام (remark) داخل لینک کانفیگ یک پسوند اضافه می‌کند (برای یکتا کردن نام
    نسخه‌های تولیدشده با آی‌پی‌های مختلف). بقیه‌ی فیلدها دست‌نخورده می‌مانند.

    (نگه‌داشته‌شده برای سازگاری با کدهای قدیمی؛ برای جایگزینی کامل نام از
    set_remark استفاده کنید.)"""
    if not link or not suffix:
        return link
    try:
        if link.startswith("vmess://"):
            b64 = link[len("vmess://"):]
            padded = b64 + "=" * (-len(b64) % 4)
            obj = json.loads(base64.b64decode(padded).decode("utf-8", "ignore"))
            obj["ps"] = f"{obj.get('ps', 'config')}-{suffix}"
            new_b64 = base64.b64encode(
                json.dumps(obj, ensure_ascii=False).encode("utf-8")
            ).decode("utf-8")
            return "vmess://" + new_b64
        from urllib.parse import quote, unquote
        if "#" in link:
            base, frag = link.split("#", 1)
            try:
                name = unquote(frag)
            except Exception:
                name = frag
            return f"{base}#{quote(f'{name}-{suffix}')}"
        return f"{link}#{quote(suffix)}"
    except Exception:
        return link


def set_remark(link: str, name: str) -> str:
    """نام (remark/ps) داخل لینک کانفیگ را کاملاً با `name` جایگزین می‌کند (برخلاف
    set_remark_suffix که به نام قبلی -که معمولاً از پنل می‌آید و شلخته است- اضافه
    می‌کند، این تابع کل نام را عوض می‌کند تا خروجی همیشه تمیز و قابل‌پیش‌بینی باشد)."""
    if not link or not name:
        return link
    try:
        if link.startswith("vmess://"):
            b64 = link[len("vmess://"):]
            padded = b64 + "=" * (-len(b64) % 4)
            obj = json.loads(base64.b64decode(padded).decode("utf-8", "ignore"))
            obj["ps"] = name
            new_b64 = base64.b64encode(
                json.dumps(obj, ensure_ascii=False).encode("utf-8")
            ).decode("utf-8")
            return "vmess://" + new_b64
        from urllib.parse import quote
        if "#" in link:
            base = link.split("#", 1)[0]
            return f"{base}#{quote(name)}"
        return f"{link}#{quote(name)}"
    except Exception:
        return link


async def build_client_configs(panel, sub_link: str, clean_count: Optional[int] = None,
                                display_name: Optional[str] = None,
                                use_healthcheck: bool = True) -> List[str]:
    """کانفیگ‌های خام کلاینت را از روی لینک ساب می‌سازد. اگر پنل پشت کلادفلر باشد
    (panel.is_cf)، علاوه بر کانفیگ‌های اصلی (پشت CF)، به تعداد clean_count نسخه‌ی
    جداگانه با آی‌پی‌های تمیز پنل هم اضافه می‌شود (نه جایگزین؛ اضافه).

    اگر display_name داده شود، نام (ps) همه‌ی کانفیگ‌ها (اصلی و کلین) با آن
    جایگزین می‌شود؛ نسخه‌های کلین با پسوند 🌐۱، 🌐۲ ... مشخص می‌شوند. اگر داده
    نشود، نام‌گذاری خام پنل (بدون تغییر) باقی می‌ماند.

    use_healthcheck=True (پیش‌فرض) یعنی پیش از انتخاب IPهای تمیز، سلامت/سرعت
    واقعی‌شان چک می‌شود (نگاه کنید به app.services.ip_healthcheck) و فقط
    IPهای سالم، سریع‌ترین اول، انتخاب می‌شوند؛ اگر همه از دسترس خارج بودند،
    fail-soft به همان انتخاب رندوم قدیمی برمی‌گردد. برای مسیرهای حساس به
    تأخیر (مثل لحظه‌ی تحویل فوری بعد از خرید) این پارامتر را False بدهید تا
    healthcheck (که چند صد میلی‌ثانیه تا چند ثانیه طول می‌کشد) مسیر خرید را
    کند نکند؛ تنظیم سراسری فعال/غیرفعال‌بودن این قابلیت هم از پنل ادمین
    (کلید clean_ip_healthcheck) قابل کنترل است."""
    configs = await fetch_sub_raw_configs(
        sub_link, verify_ssl=bool(getattr(panel, "verify_ssl", False))
    )
    if not configs:
        return []
    if display_name:
        # قبل از این‌که remark هر کانفیگ رو با display_name یکسان جایگزین
        # کنیم، لیبل لوکیشن رو از روی remark اصلیِ همون inbound (که پنل
        # ساخته) تشخیص می‌دیم. اگه پنل چند inbound با لوکیشن‌های متفاوت داشته
        # باشه (مثلاً یه پنل که یه inbound داخلیش node یه کشور دیگه‌ست)،
        # کاربر باید بتونه تو اپش تشخیص بده کدوم کانفیگ مال کدوم لوکیشنه؛
        # وگرنه (پنل تک‌لوکیشنی) رفتار قبلی (اسم یکسان و ساده) حفظ می‌شه تا
        # برای اکثریت پنل‌ها هیچ تغییری تو ظاهر ساب ایجاد نشه.
        original_remarks = [get_remark(cfg) for cfg in configs]
        detected_locations = [detect_location_label(r) for r in original_remarks]
        distinct = {loc for loc in detected_locations if loc}
        multi_location = len(distinct) > 1
        new_configs = []
        for cfg, loc in zip(configs, detected_locations):
            final_name = f"{display_name} {loc}" if (multi_location and loc) else display_name
            new_configs.append(set_remark(cfg, final_name))
        configs = new_configs
    if getattr(panel, "is_cf", False):
        if clean_count is None:
            try:
                from app.services.settings_store import clean_ip_count
                clean_count = clean_ip_count()
            except Exception:
                clean_count = 5
        raw_ips = [ln.strip() for ln in (getattr(panel, "clean_ips", "") or "").splitlines() if ln.strip()]
        raw_ips = list(dict.fromkeys(raw_ips))  # حذف تکراری، حفظ ترتیب
        ips: List[str] = []
        healthcheck_on = use_healthcheck
        if healthcheck_on:
            try:
                from app.services.settings_store import clean_ip_healthcheck_enabled
                healthcheck_on = clean_ip_healthcheck_enabled()
            except Exception:
                healthcheck_on = True
        if raw_ips and healthcheck_on:
            try:
                from app.services.ip_healthcheck import get_ranked_clean_ips
                port = extract_port(configs[0]) if configs else 443
                panel_id = int(getattr(panel, "id", 0) or 0)
                ranked = await get_ranked_clean_ips(panel_id, raw_ips, port)
                ips = ranked[:clean_count] if ranked else []
            except Exception:
                ips = []
        if not ips:
            # healthcheck خاموش است یا شکست خورده → رفتار قدیمی (انتخاب رندوم)
            ips = pick_clean_ips(getattr(panel, "clean_ips", "") or "", clean_count)
        if ips:
            extra: List[str] = []
            for idx, ip in enumerate(ips, start=1):
                for cfg in configs:
                    swapped = swap_config_host(cfg, ip)
                    if display_name:
                        # نکته‌ی مهم: از نامِ فعلیِ همین cfg (که بالاتر، اگر پنل
                        # چند-لوکیشنی بود، لیبل لوکیشن مثل 🇩🇪 Germany بهش اضافه
                        # شده) استفاده می‌کنیم، نه از display_name خام — وگرنه
                        # همه‌ی نسخه‌های کلین (هر لوکیشنی که باشند) با یک اسم
                        # یکسان (فقط 🌐idx) تحویل داده می‌شوند و لوکیشن‌شان گم
                        # می‌شود.
                        base_name = get_remark(cfg) or display_name
                        swapped = set_remark(swapped, f"{base_name} 🌐{idx}")
                    else:
                        swapped = set_remark_suffix(swapped, f"clean{idx}")
                    extra.append(swapped)
            configs = configs + extra
    return configs
