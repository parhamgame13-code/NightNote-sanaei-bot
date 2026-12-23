# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""تشخیص فرمت مناسب برای هر کلاینت (بر اساس User-Agent) و تبدیل لینک‌های خام
کانفیگ (vless/vmess/trojan/ss/hysteria2/tuic/wireguard) به فرمت YAML مورد
نیاز Clash/Mihomo یا JSON مورد نیاز sing-box.

اصول این ماژول:
  • تشخیص UA یکجا و یکدست است (detect_client_format) — وب‌سرور و هر
    مصرف‌کننده‌ی دیگری باید از همین تابع استفاده کنند، نه لیست جدا.
  • fail-soft ولی نه بی‌صدا: کانفیگی که فرمت مقصد واقعاً نمی‌تواند
    نمایشش دهد (مثلاً xhttp در sing-box) حذف و تعداد/دلیلش لاگ می‌شود؛
    هرگز ورودی خراب/نیمه‌کاره در خروجی نمی‌آید.
  • TLS به‌صورت پیش‌فرض امن است: skip-cert-verify/insecure فقط وقتی
    خودِ لینک صراحتاً allowInsecure=1 (یا insecure=1) گفته باشد.
  • همه‌ی رشته‌های YAML با quoting کامل نوشته می‌شوند (ضد تزریق از
    طریق نام/رمز/مسیر).
"""
from __future__ import annotations

import base64
import json
import logging
import re
from typing import Any
from urllib.parse import parse_qs, unquote

log = logging.getLogger("sub_formats")

# ── تشخیص فرمت کلاینت از روی User-Agent (تنها منبع حقیقت) ─────────────

# کلاینت‌های مبتنی بر Clash/Mihomo (Stash هم Clash-based است و YAML می‌خواهد)
_CLASH_MARKERS = (
    "clash", "mihomo", "flclash", "clashmeta", "clash.meta", "clash-verge",
    "stash", "clashx", "clashforwindows", "clashforandroid",
)
# کلاینت‌های مبتنی بر sing-box که JSON می‌خواهند
_SINGBOX_MARKERS = (
    "sing-box", "singbox", "karing", "husi",
)
_SINGBOX_TOKEN_RE = re.compile(r"(?<![a-z0-9])(sfa|sfi|sfm|sft)(?![a-z0-9])")
# اپ‌های VPN که لینک خام (base64) می‌خواهند
_RAW_APP_MARKERS = (
    "v2ray", "v2rayng", "v2rayn", "v2raytun", "nekobox", "nekoray", "neko",
    "streisand", "shadowrocket", "hiddify", "v2box", "loon", "quantumult",
    "surge", "furious", "matsuri", "happ", "exclave", "anxray", "sagernet",
    "foxray", "oneclick", "prizrak", "amnezia", "wireguard", "openvpn",
    "daed", "v2free", "fairvpn", "wingsx", "kitsunebi", "potatso", "sager",
    "napsternet", "npv tunnel", "npvtunnel",
)
# نشانه‌های مرورگر واقعی — فقط بعد از رد شدن همه‌ی اپ‌های شناخته‌شده چک
# می‌شوند، چون بعضی اپ‌ها هم UA شبیه مرورگر می‌فرستند.
_BROWSER_MARKERS = (
    "mozilla/", "applewebkit", "chrome/", "chromium/", "safari/",
    "firefox/", "edg/", "opr/", "samsungbrowser", "yandexbrowser",
    "duckduckgo", "brave/", "vivaldi/", "arc/",
)


def detect_client_format(user_agent: str, accept: str = "") -> str:
    """یکی از چهار مقدار: 'clash' / 'singbox' / 'raw' / 'browser'.

    'raw' = متن base64 لینک‌ها (v2rayNG، Shadowrocket، Streisand،
    Hiddify، NekoBox و هر کلاینت ناشناخته‌ی غیرمرورگر).
    'browser' = مرورگر معمولی → صفحه‌ی HTML.
    UA خالی 'raw' حساب می‌شود (بعضی فچرهای ساب UA نمی‌فرستند و HTML
    برایشان بی‌مصرف است؛ مرورگر واقعی همیشه UA دارد).
    """
    ua = (user_agent or "").lower()
    if not ua:
        return "raw"
    if any(m in ua for m in _CLASH_MARKERS):
        return "clash"
    if any(m in ua for m in _SINGBOX_MARKERS) or _SINGBOX_TOKEN_RE.search(ua):
        return "singbox"
    if any(m in ua for m in _RAW_APP_MARKERS):
        return "raw"
    if any(m in ua for m in _BROWSER_MARKERS):
        # بعضی اپ‌ها (مثل NPV Tunnel/NapsternetV) UA مرورگر کروم
        # می‌فرستند ولی Accept آن‌ها text/html ندارد؛ مرورگر واقعی
        # همیشه text/html می‌خواهد. بدون آن، درخواست از اپ است.
        if accept and "text/html" not in accept.lower():
            return "raw"
        return "browser"
    return "raw"


def is_app_client(user_agent: str) -> bool:
    """آیا درخواست از اپ VPN آمده (نه مرورگر)؟ بر پایه‌ی همان تشخیص واحد."""
    return detect_client_format(user_agent) != "browser"


# ── ابزارهای مشترک پارس ────────────────────────────────────────────────

_TRUE_VALUES = {"1", "true", "yes", "on"}


def _truthy(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    return str(v or "").strip().lower() in _TRUE_VALUES


def _b64decode_loose(data: str) -> bytes:
    """دیکد base64 استاندارد یا urlsafe، با یا بدون padding.

    نکته‌ی مهم: base64 استاندارد می‌تواند '+' و '/' داشته باشد و
    urlsafe_b64decode آن‌ها را بی‌صدا حذف و داده را خراب می‌کند؛ پس
    اول به الفبای استاندارد نرمال می‌کنیم."""
    s = (data or "").strip()
    s = s.replace("-", "+").replace("_", "/")
    s += "=" * (-len(s) % 4)
    return base64.b64decode(s, validate=False)


_NETWORKS = {
    "tcp", "ws", "grpc", "xhttp", "splithttp", "httpupgrade",
    "http", "h2", "quic", "kcp", "mkcp",
}


def _norm_network(raw: str) -> str:
    n = (raw or "tcp").strip().lower()
    if n == "splithttp":
        n = "xhttp"
    if n == "mkcp":
        n = "kcp"
    return n if n in _NETWORKS else "tcp"


def _valid_port(v: Any, default: int = 443) -> int | None:
    try:
        p = int(v)
    except (TypeError, ValueError):
        return default
    return p if 1 <= p <= 65535 else None


def _split_host_port(authority_hostport: str, default_port: int = 443) -> tuple[str, int | None]:
    """host[:port] یا [ipv6][:port] را جدا می‌کند."""
    hp = (authority_hostport or "").strip()
    if hp.startswith("["):
        end = hp.find("]")
        if end == -1:
            return "", None
        host = hp[1:end]
        rest = hp[end + 1:]
        if rest.startswith(":") and rest[1:]:
            return host, _valid_port(rest[1:], default_port)
        return host, default_port
    if hp.count(":") == 1:
        host, _, port = hp.partition(":")
        return host, _valid_port(port, default_port) if port else default_port
    # چند ':' یعنی IPv6 بدون براکت (غیراستاندارد ولی دیده می‌شود)
    return hp, default_port


def _parse_query(link: str) -> tuple[dict[str, str], str]:
    """(query dict, fragment name) — بدون تکیه بر urlparse برای authority."""
    frag = ""
    if "#" in link:
        link, frag = link.split("#", 1)
        frag = unquote(frag)
    q: dict[str, str] = {}
    if "?" in link:
        qs = link.split("?", 1)[1]
        q = {k: v[0] for k, v in parse_qs(qs, keep_blank_values=True).items()}
    return q, frag


def _authority(link: str) -> str:
    """بخش بین scheme:// و اولین / یا ? یا # (ممکن است خالی باشد)."""
    rest = link.split("://", 1)[1] if "://" in link else ""
    for sep in ("/", "?", "#"):
        idx = rest.find(sep)
        if idx != -1:
            rest = rest[:idx]
    return rest


def _common_fields(q: dict[str, str], server: str) -> dict[str, Any]:
    security = (q.get("security") or "").strip().lower()
    alpn = [a.strip() for a in (q.get("alpn") or "").split(",") if a.strip()]
    return {
        "network": _norm_network(q.get("type") or q.get("network") or "tcp"),
        "path": q.get("path", "") or "",
        "host": q.get("host", "") or "",
        "sni": q.get("sni", "") or q.get("peer", "") or "",
        "tls": security in ("tls", "reality", "xtls"),
        "reality": security == "reality",
        "pbk": q.get("pbk", "") or "",
        "sid": q.get("sid", "") or "",
        "spx": q.get("spx", "") or "",
        "fp": (q.get("fp") or "").strip(),
        "flow": q.get("flow", "") or "",
        "service_name": q.get("serviceName", "") or q.get("service_name", "") or "",
        "mode": (q.get("mode") or "").strip(),
        "header_type": (q.get("headerType") or "").strip().lower(),
        "alpn": alpn,
        # فقط صراحت خود لینک؛ fp/pin به‌تنهایی یعنی insecure نیست
        # (pinning دقیقاً برعکس است: اعتبارسنجی سخت‌گیرانه‌تر).
        "allow_insecure": _truthy(q.get("allowInsecure")) or _truthy(q.get("insecure"))
                          or _truthy(q.get("allow_insecure")),
        "pin": q.get("pcs", "") or q.get("pinSHA256", "") or q.get("pin", "") or "",
        "encryption": (q.get("encryption") or "").strip(),
    }


def _parse_vmess(link: str) -> dict[str, Any] | None:
    rest = link[len("vmess://"):]
    # فرم جدید AEAD: vmess://uuid@host:port?params#name
    if "@" in _authority(link):
        return _parse_generic(link, "vmess")
    try:
        obj = json.loads(_b64decode_loose(rest.split("#")[0]).decode("utf-8", "ignore"))
        if not isinstance(obj, dict):
            return None
        port = _valid_port(obj.get("port") or 443)
        server = str(obj.get("add") or "").strip().strip("[]")
        if not server or port is None or not obj.get("id"):
            return None
        network = _norm_network(str(obj.get("net") or "tcp"))
        tls_val = str(obj.get("tls") or "").strip().lower()
        return {
            "proto": "vmess",
            "name": str(obj.get("ps") or "config"),
            "server": server,
            "port": port,
            "uuid": str(obj.get("id") or ""),
            "alter_id": int(obj.get("aid") or 0),
            "cipher": str(obj.get("scy") or "auto"),
            "network": network,
            "path": str(obj.get("path") or ""),
            "host": str(obj.get("host") or ""),
            "tls": tls_val in ("tls", "reality"),
            "reality": tls_val == "reality",
            "sni": str(obj.get("sni") or ""),
            "service_name": str(obj.get("path") or "") if network == "grpc" else "",
            "header_type": str(obj.get("type") or "").strip().lower(),
            "mode": str(obj.get("mode") or ""),
            "fp": str(obj.get("fp") or ""),
            "alpn": [a.strip() for a in str(obj.get("alpn") or "").split(",") if a.strip()],
            "allow_insecure": _truthy(obj.get("allowInsecure")) or _truthy(obj.get("insecure")),
            "pbk": str(obj.get("pbk") or ""), "sid": str(obj.get("sid") or ""),
            "spx": "", "flow": "", "pin": "", "encryption": "",
        }
    except Exception:
        return None


def _parse_ss(link: str) -> dict[str, Any] | None:
    """پارس Shadowsocks در هر سه فرم رایج:
      1) SIP002:  ss://base64url(method:password)@host:port/?plugin=...#name
      2) Plain:   ss://method:password@host:port#name  (رمز percent-encoded)
      3) Legacy:  ss://base64(method:password@host:port)#name
    پلاگین‌ها (obfs-local / v2ray-plugin) هم از query خوانده می‌شوند."""
    try:
        q, name = _parse_query(link)
        authority = _authority(link)
        method = password = server = ""
        port: int | None = None

        if "@" in authority:
            userinfo, _, hostport = authority.rpartition("@")
            server, port = _split_host_port(unquote(hostport))
            if ":" in userinfo:
                # فرم plain — رمز ممکن است ':' داشته باشد (SS2022 چندکاربره)
                m, _, p = userinfo.partition(":")
                method, password = unquote(m), unquote(p)
            else:
                decoded = _b64decode_loose(unquote(userinfo)).decode("utf-8", "ignore")
                if ":" not in decoded:
                    return None
                method, _, password = decoded.partition(":")
        else:
            # فرم legacy: کل authority یک بلاک base64 است
            decoded = _b64decode_loose(unquote(authority)).decode("utf-8", "ignore")
            if "@" not in decoded:
                return None
            userinfo, _, hostport = decoded.rpartition("@")
            if ":" not in userinfo:
                return None
            method, _, password = userinfo.partition(":")
            server, port = _split_host_port(hostport)

        server = (server or "").strip().strip("[]")
        method = (method or "").strip()
        if not server or not method or port is None:
            return None
        result: dict[str, Any] = {
            "proto": "ss", "name": name or "ss", "server": server, "port": port,
            "method": method, "password": password,
            "network": "tcp", "path": "", "host": "", "sni": "",
            "tls": False, "reality": False, "allow_insecure": False,
            "fp": "", "alpn": [], "flow": "", "service_name": "",
            "header_type": "", "mode": "", "pbk": "", "sid": "", "spx": "",
            "pin": "", "encryption": "",
            "plugin": "", "plugin_opts": {},
        }
        plugin_raw = q.get("plugin", "") or ""
        if plugin_raw:
            parts = plugin_raw.split(";")
            result["plugin"] = parts[0].strip()
            opts: dict[str, str] = {}
            for part in parts[1:]:
                if "=" in part:
                    k, _, v = part.partition("=")
                    opts[k.strip()] = v.strip()
                elif part.strip():
                    opts[part.strip()] = "true"
            result["plugin_opts"] = opts
        return result
    except Exception:
        return None


def _parse_generic(link: str, proto: str) -> dict[str, Any] | None:
    """vless / trojan / vmess(AEAD) / hysteria2 / tuic / wireguard —
    همگی scheme://user@host:port?query#name هستند."""
    try:
        q, name = _parse_query(link)
        authority = _authority(link)
        if "@" not in authority:
            return None
        userinfo, _, hostport = authority.rpartition("@")
        server, port = _split_host_port(unquote(hostport))
        server = (server or "").strip().strip("[]")
        if not server or port is None:
            return None
        result: dict[str, Any] = {
            "proto": proto, "name": name or proto, "server": server, "port": port,
        }
        result.update(_common_fields(q, server))
        user = unquote(userinfo)
        if proto in ("vless", "vmess"):
            if not user:
                return None
            result["uuid"] = user
            result.setdefault("alter_id", 0)
            result.setdefault("cipher", q.get("encryption") and "auto" or "auto")
            if proto == "vmess":
                result["alter_id"] = int(q.get("aid") or 0)
        elif proto == "trojan":
            if not user:
                return None
            result["password"] = user
            result["tls"] = True  # تروجان ذاتاً روی TLS است
        elif proto == "hysteria2":
            result["password"] = user
            result["tls"] = True
            result["obfs"] = (q.get("obfs") or "").strip()
            result["obfs_password"] = q.get("obfs-password", "") or ""
            result["up"] = q.get("up", "") or ""
            result["down"] = q.get("down", "") or ""
            result["ports"] = q.get("mport", "") or q.get("ports", "") or ""
        elif proto == "tuic":
            # tuic://uuid:password@host:port?congestion_control=bbr&udp_relay_mode=native&alpn=h3&sni=
            if ":" in user:
                uuid, _, pwd = user.partition(":")
            else:
                uuid, pwd = user, ""
            if not uuid:
                return None
            result["uuid"] = uuid
            result["password"] = pwd
            result["tls"] = True
            result["congestion_control"] = (q.get("congestion_control") or "bbr").strip()
            result["udp_relay_mode"] = (q.get("udp_relay_mode") or "native").strip()
            if not result["alpn"]:
                result["alpn"] = ["h3"]
        elif proto == "wireguard":
            if not user:
                return None
            result["private_key"] = user
            result["public_key"] = q.get("publickey", "") or q.get("publicKey", "") or ""
            result["pre_shared_key"] = (q.get("presharedkey", "") or
                                        q.get("preSharedKey", "") or "")
            addrs = [a.strip() for a in (q.get("address") or "").split(",") if a.strip()]
            result["addresses"] = addrs
            result["mtu"] = _valid_port(q.get("mtu"), 0) or 0
            reserved = (q.get("reserved") or "").strip()
            result["reserved"] = ([int(x) for x in reserved.split(",") if x.strip().isdigit()]
                                  if reserved else [])
            result["tls"] = False
        return result
    except Exception:
        return None


def _parse_config(link: str) -> dict[str, Any] | None:
    link = (link or "").strip()
    low = link.lower()
    if low.startswith("vmess://"):
        return _parse_vmess(link)
    if low.startswith("vless://"):
        return _parse_generic(link, "vless")
    if low.startswith("trojan://"):
        return _parse_generic(link, "trojan")
    if low.startswith("ss://"):
        return _parse_ss(link)
    if low.startswith(("hysteria2://", "hy2://")):
        return _parse_generic(link, "hysteria2")
    if low.startswith("tuic://"):
        return _parse_generic(link, "tuic")
    if low.startswith(("wireguard://", "wg://")):
        return _parse_generic(link, "wireguard")
    return None


# ── جایگزینی هاست (clean-IP) با پشتیبانی درست IPv6 ────────────────────

def _bracket_host(host: str) -> str:
    h = (host or "").strip()
    if ":" in h and not h.startswith("["):
        return f"[{h}]"
    return h


def swap_config_host(link: str, new_host: str) -> str:
    """آدرس داخل لینک کانفیگ را با new_host جایگزین می‌کند؛ بقیه‌ی فیلدها
    (sni/host header/path/...) دست‌نخورده می‌مانند.

    IPv6 هر دو طرف درست هندل می‌شود: هاست قدیمی [2001:db8::1]:443 و
    هاست جدید 2001:db8::2 (با براکت در خروجی). توجه: نسخه‌ی قدیمی این
    تابع در app/panel/xui.py با regex روی ':' می‌شکست؛ آنجا باید به
    همین تابع delegate شود."""
    if not link or not new_host:
        return link
    new_host = new_host.strip()
    try:
        if link.lower().startswith("vmess://") and "@" not in _authority(link):
            b64 = link[len("vmess://"):].split("#")[0]
            obj = json.loads(_b64decode_loose(b64).decode("utf-8", "ignore"))
            obj["add"] = new_host.strip("[]")
            new_b64 = base64.b64encode(
                json.dumps(obj, ensure_ascii=False).encode("utf-8")).decode()
            return "vmess://" + new_b64
        scheme, sep, rest = link.partition("://")
        if not sep:
            return link
        # authority = تا اولین / ? #
        cut = len(rest)
        for ch in ("/", "?", "#"):
            idx = rest.find(ch)
            if idx != -1:
                cut = min(cut, idx)
        authority, tail = rest[:cut], rest[cut:]
        if "@" not in authority:
            # ss legacy: کل authority base64 است
            if scheme.lower() == "ss":
                decoded = _b64decode_loose(unquote(authority)).decode("utf-8", "ignore")
                if "@" in decoded:
                    userinfo, _, hostport = decoded.rpartition("@")
                    _, port = _split_host_port(hostport)
                    rebuilt = f"{userinfo}@{_bracket_host(new_host)}:{port or 443}"
                    enc = base64.urlsafe_b64encode(rebuilt.encode()).decode().rstrip("=")
                    return f"{scheme}://{enc}{tail}"
            return link
        userinfo, _, hostport = authority.rpartition("@")
        _, port = _split_host_port(hostport)
        port_part = f":{port}" if port else ""
        return f"{scheme}://{userinfo}@{_bracket_host(new_host)}{port_part}{tail}"
    except Exception:
        return link


# ── YAML امن ───────────────────────────────────────────────────────────

def _yaml_escape(s: Any) -> str:
    """رشته را به‌صورت YAML double-quoted scalar امن برمی‌گرداند.
    خروجی json.dumps زیرمجموعه‌ی معتبر YAML است و کوتیشن/بک‌اسلش/
    newline/کاراکتر کنترلی را escape می‌کند — تزریق از طریق نام یا
    رمز (مثلاً «x"\\n  - name: evil») ممکن نیست."""
    return json.dumps(str(s if s is not None else ""), ensure_ascii=False)


def _dedupe_names(parsed: list[dict[str, Any]], remark_prefix: str) -> None:
    names: list[str] = []
    for p in parsed:
        name = (p.get("name") or "").strip() or f"{remark_prefix or 'config'}-{len(names) + 1}"
        base, i = name, 1
        while name in names:
            i += 1
            name = f"{base} #{i}"
        names.append(name)
        p["_out_name"] = name


def _parse_all(configs: list[str], fmt: str) -> list[dict[str, Any]]:
    parsed, dropped = [], 0
    for link in configs or []:
        p = _parse_config(link)
        if p:
            parsed.append(p)
        else:
            dropped += 1
    if dropped:
        log.warning("%s: dropped %d unparseable/unsupported config(s)", fmt, dropped)
    return parsed


# ── تولید خروجی Clash / Mihomo (YAML) ──────────────────────────────────

def _clash_transport(lines: list[str], p: dict[str, Any]) -> bool:
    """خطوط network/opts را اضافه می‌کند. False یعنی این ترنسپورت در
    Clash/Mihomo قابل نمایش نیست و کانفیگ باید حذف شود."""
    network = p.get("network") or "tcp"
    path = p.get("path") or "/"
    host = p.get("host") or ""
    if network == "tcp":
        if p.get("header_type") == "http":
            lines.append("    network: http")
            lines.append("    http-opts:")
            lines.append(f"      path: [{_yaml_escape(path)}]")
            if host:
                lines.append("      headers:")
                lines.append(f"        Host: [{_yaml_escape(host)}]")
        else:
            lines.append("    network: tcp")
        return True
    if network == "ws":
        lines.append("    network: ws")
        lines.append("    ws-opts:")
        lines.append(f"      path: {_yaml_escape(path)}")
        if host:
            lines.append("      headers:")
            lines.append(f"        Host: {_yaml_escape(host)}")
        return True
    if network == "httpupgrade":
        # Mihomo این را به‌صورت پرچم روی ws مدل می‌کند
        lines.append("    network: ws")
        lines.append("    ws-opts:")
        lines.append(f"      path: {_yaml_escape(path)}")
        lines.append("      v2ray-http-upgrade: true")
        if host:
            lines.append("      headers:")
            lines.append(f"        Host: {_yaml_escape(host)}")
        return True
    if network == "grpc":
        lines.append("    network: grpc")
        if p.get("service_name"):
            lines.append("    grpc-opts:")
            lines.append(f"      grpc-service-name: {_yaml_escape(p['service_name'])}")
        return True
    if network == "xhttp":
        # نیازمند Mihomo >= 1.19
        lines.append("    network: xhttp")
        lines.append("    xhttp-opts:")
        lines.append(f"      path: {_yaml_escape(path)}")
        if host:
            lines.append(f"      host: {_yaml_escape(host)}")
        if p.get("mode"):
            lines.append(f"      mode: {_yaml_escape(p['mode'])}")
        return True
    if network in ("http", "h2"):
        lines.append("    network: h2")
        lines.append("    h2-opts:")
        lines.append(f"      path: {_yaml_escape(path)}")
        if host:
            lines.append(f"      host: [{_yaml_escape(host)}]")
        return True
    # kcp / quic برای vless/vmess/trojan در Mihomo معادل ندارند
    return False


def _clash_tls_lines(lines: list[str], p: dict[str, Any], *, sni_key: str = "servername") -> None:
    if p.get("sni"):
        lines.append(f"    {sni_key}: {_yaml_escape(p['sni'])}")
    # امن به‌صورت پیش‌فرض: فقط با allowInsecure صریح در لینک
    lines.append(f"    skip-cert-verify: {'true' if p.get('allow_insecure') else 'false'}")
    if p.get("alpn"):
        alpn = ", ".join(_yaml_escape(a) for a in p["alpn"])
        lines.append(f"    alpn: [{alpn}]")
    fp = p.get("fp") or ("chrome" if p.get("reality") else "")
    if fp:
        lines.append(f"    client-fingerprint: {_yaml_escape(fp)}")
    if p.get("pin"):
        lines.append(f"    fingerprint: {_yaml_escape(p['pin'])}")
    if p.get("reality") and p.get("pbk"):
        lines.append("    reality-opts:")
        lines.append(f"      public-key: {_yaml_escape(p['pbk'])}")
        if p.get("sid"):
            lines.append(f"      short-id: {_yaml_escape(p['sid'])}")


def build_clash_yaml(configs: list[str], remark_prefix: str = "") -> str:
    parsed = _parse_all(configs, "clash")
    _dedupe_names(parsed, remark_prefix)

    blocks: list[tuple[str, list[str]]] = []
    dropped = 0
    for p in parsed:
        proto = p["proto"]
        lines: list[str] = [f"  - name: {_yaml_escape(p['_out_name'])}"]
        ok = True
        if proto in ("vmess", "vless", "trojan"):
            lines.append(f"    type: {proto}")
            lines.append(f"    server: {_yaml_escape(p['server'])}")
            lines.append(f"    port: {p['port']}")
            if proto == "trojan":
                lines.append(f"    password: {_yaml_escape(p['password'])}")
            else:
                lines.append(f"    uuid: {_yaml_escape(p['uuid'])}")
            if proto == "vmess":
                lines.append(f"    alterId: {int(p.get('alter_id') or 0)}")
                lines.append(f"    cipher: {_yaml_escape(p.get('cipher') or 'auto')}")
            if proto == "vless":
                if p.get("flow"):
                    lines.append(f"    flow: {_yaml_escape(p['flow'])}")
                enc = (p.get("encryption") or "").strip()
                if enc and enc != "none":
                    lines.append(f"    encryption: {_yaml_escape(enc)}")
            if proto != "trojan":
                lines.append(f"    tls: {'true' if p.get('tls') else 'false'}")
            ok = _clash_transport(lines, p)
            if ok and (p.get("tls") or proto == "trojan"):
                _clash_tls_lines(lines, p,
                                 sni_key="sni" if proto == "trojan" else "servername")
        elif proto == "ss":
            lines.append("    type: ss")
            lines.append(f"    server: {_yaml_escape(p['server'])}")
            lines.append(f"    port: {p['port']}")
            lines.append(f"    cipher: {_yaml_escape(p.get('method', 'aes-256-gcm'))}")
            lines.append(f"    password: {_yaml_escape(p.get('password', ''))}")
            plugin = (p.get("plugin") or "").strip()
            opts = p.get("plugin_opts") or {}
            if plugin in ("obfs-local", "simple-obfs", "obfs"):
                lines.append("    plugin: obfs")
                lines.append("    plugin-opts:")
                lines.append(f"      mode: {_yaml_escape(opts.get('obfs', 'http'))}")
                if opts.get("obfs-host"):
                    lines.append(f"      host: {_yaml_escape(opts['obfs-host'])}")
            elif plugin == "v2ray-plugin":
                lines.append("    plugin: v2ray-plugin")
                lines.append("    plugin-opts:")
                lines.append(f"      mode: {_yaml_escape(opts.get('mode', 'websocket'))}")
                if opts.get("host"):
                    lines.append(f"      host: {_yaml_escape(opts['host'])}")
                if opts.get("path"):
                    lines.append(f"      path: {_yaml_escape(opts['path'])}")
                if _truthy(opts.get("tls")):
                    lines.append("      tls: true")
            elif plugin:
                ok = False  # پلاگین ناشناخته: خروجی خراب نساز
        elif proto == "hysteria2":
            lines.append("    type: hysteria2")
            lines.append(f"    server: {_yaml_escape(p['server'])}")
            lines.append(f"    port: {p['port']}")
            if p.get("ports"):
                lines.append(f"    ports: {_yaml_escape(p['ports'])}")
            lines.append(f"    password: {_yaml_escape(p.get('password', ''))}")
            if p.get("obfs"):
                lines.append(f"    obfs: {_yaml_escape(p['obfs'])}")
                lines.append(f"    obfs-password: {_yaml_escape(p.get('obfs_password', ''))}")
            if p.get("up"):
                lines.append(f"    up: {_yaml_escape(p['up'])}")
            if p.get("down"):
                lines.append(f"    down: {_yaml_escape(p['down'])}")
            _clash_tls_lines(lines, p, sni_key="sni")
        elif proto == "tuic":
            lines.append("    type: tuic")
            lines.append(f"    server: {_yaml_escape(p['server'])}")
            lines.append(f"    port: {p['port']}")
            lines.append(f"    uuid: {_yaml_escape(p['uuid'])}")
            lines.append(f"    password: {_yaml_escape(p.get('password', ''))}")
            lines.append(f"    congestion-controller: {_yaml_escape(p.get('congestion_control', 'bbr'))}")
            lines.append(f"    udp-relay-mode: {_yaml_escape(p.get('udp_relay_mode', 'native'))}")
            if not p.get("alpn"):
                p["alpn"] = ["h3"]
            _clash_tls_lines(lines, p, sni_key="sni")
        elif proto == "wireguard":
            lines.append("    type: wireguard")
            lines.append(f"    server: {_yaml_escape(p['server'])}")
            lines.append(f"    port: {p['port']}")
            for addr in p.get("addresses") or []:
                ip = addr.split("/")[0]
                key = "ipv6" if ":" in ip else "ip"
                lines.append(f"    {key}: {_yaml_escape(addr)}")
            lines.append(f"    private-key: {_yaml_escape(p.get('private_key', ''))}")
            lines.append(f"    public-key: {_yaml_escape(p.get('public_key', ''))}")
            if p.get("pre_shared_key"):
                lines.append(f"    pre-shared-key: {_yaml_escape(p['pre_shared_key'])}")
            if p.get("reserved"):
                lines.append(f"    reserved: {p['reserved']}")
            if p.get("mtu"):
                lines.append(f"    mtu: {int(p['mtu'])}")
            if not p.get("public_key"):
                ok = False
        else:
            ok = False

        if not ok:
            dropped += 1
            log.warning("clash: dropped %s config (network=%s) — not representable",
                        proto, p.get("network"))
            continue
        lines.append("    udp: true")
        blocks.append((p["_out_name"], lines))

    if dropped:
        log.warning("clash: %d config(s) dropped as unrepresentable", dropped)
    if not blocks:
        return "proxies: []\nproxy-groups: []\nrules:\n  - MATCH,DIRECT\n"

    out: list[str] = ["proxies:"]
    for _, lines in blocks:
        out.extend(lines)
    names_yaml = ", ".join(_yaml_escape(n) for n, _ in blocks)
    group = (remark_prefix or "NightNote") + " - Select"
    out.append("proxy-groups:")
    out.append(f"  - name: {_yaml_escape(group)}")
    out.append("    type: select")
    out.append(f"    proxies: [{names_yaml}, Auto]")
    out.append("  - name: Auto")
    out.append("    type: url-test")
    out.append(f"    proxies: [{names_yaml}]")
    out.append("    url: http://www.gstatic.com/generate_204")
    out.append("    interval: 300")
    out.append("rules:")
    # کل قانون یک scalar است؛ کوتیشن فقط دور نام گروه، YAML را خراب می‌کند
    out.append(f"  - {_yaml_escape('MATCH,' + group)}")
    return "\n".join(out) + "\n"


# ── تولید خروجی sing-box (JSON) ─────────────────────────────────────────

def _singbox_transport(p: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
    """(transport, ok) — ok=False یعنی sing-box این ترنسپورت را ندارد
    (xhttp/kcp) و کانفیگ باید حذف شود، نه اینکه بی‌صدا tcp شود."""
    network = p.get("network") or "tcp"
    path = p.get("path") or "/"
    host = p.get("host") or ""
    if network == "tcp":
        if p.get("header_type") == "http":
            return None, False
        return None, True
    if network == "ws":
        t: dict[str, Any] = {"type": "ws", "path": path}
        if host:
            t["headers"] = {"Host": host}
        return t, True
    if network == "httpupgrade":
        t = {"type": "httpupgrade", "path": path}
        if host:
            t["host"] = host
        return t, True
    if network == "grpc":
        t = {"type": "grpc"}
        if p.get("service_name"):
            t["service_name"] = p["service_name"]
        return t, True
    if network in ("http", "h2"):
        t = {"type": "http", "path": path}
        if host:
            t["host"] = [host]
        return t, True
    if network == "quic":
        return {"type": "quic"}, True
    return None, False  # xhttp / kcp


def _singbox_tls(p: dict[str, Any]) -> dict[str, Any] | None:
    if not p.get("tls"):
        return None
    tls: dict[str, Any] = {
        "enabled": True,
        "server_name": p.get("sni") or p["server"],
        # امن به‌صورت پیش‌فرض؛ فقط allowInsecure صریح در لینک
        "insecure": bool(p.get("allow_insecure")),
    }
    if p.get("alpn"):
        tls["alpn"] = list(p["alpn"])
    if p.get("pin"):
        tls["certificate_public_key_sha256"] = [p["pin"]]
    if p.get("reality") and p.get("pbk"):
        tls["reality"] = {"enabled": True, "public_key": p["pbk"],
                          "short_id": p.get("sid", "")}
    fp = p.get("fp") or ("chrome" if p.get("reality") else "")
    if fp:
        tls["utls"] = {"enabled": True, "fingerprint": fp}
    return tls


def build_singbox_json(configs: list[str], remark_prefix: str = "") -> str:
    parsed = _parse_all(configs, "singbox")
    _dedupe_names(parsed, remark_prefix)

    outbounds: list[dict[str, Any]] = []
    endpoints: list[dict[str, Any]] = []
    dropped = 0
    for p in parsed:
        proto = p["proto"]
        tag = p["_out_name"]

        if proto == "wireguard":
            if not p.get("public_key"):
                dropped += 1
                continue
            # sing-box جدید WireGuard را endpoint می‌داند، نه outbound
            ep: dict[str, Any] = {
                "type": "wireguard", "tag": tag, "mtu": int(p.get("mtu") or 1408),
                "address": list(p.get("addresses") or []),
                "private_key": p.get("private_key", ""),
                "peers": [{
                    "address": p["server"], "port": p["port"],
                    "public_key": p["public_key"],
                    "allowed_ips": ["0.0.0.0/0", "::/0"],
                }],
            }
            if p.get("pre_shared_key"):
                ep["peers"][0]["pre_shared_key"] = p["pre_shared_key"]
            if p.get("reserved"):
                ep["peers"][0]["reserved"] = p["reserved"]
            endpoints.append(ep)
            continue

        transport, ok = _singbox_transport(p)
        enc = (p.get("encryption") or "").strip()
        if proto == "vless" and enc and enc != "none":
            ok = False  # رمزنگاری ML-KEM ولس در sing-box وانیلا نیست
        if not ok:
            dropped += 1
            log.warning("singbox: dropped %s config (network=%s) — not representable",
                        proto, p.get("network"))
            continue

        ob: dict[str, Any] = {"tag": tag, "server": p["server"],
                              "server_port": p["port"]}
        if proto == "vmess":
            ob.update({"type": "vmess", "uuid": p["uuid"],
                       "security": p.get("cipher") or "auto",
                       "alter_id": int(p.get("alter_id") or 0)})
        elif proto == "vless":
            ob.update({"type": "vless", "uuid": p["uuid"]})
            if p.get("flow"):
                ob["flow"] = p["flow"]
        elif proto == "trojan":
            ob.update({"type": "trojan", "password": p["password"]})
        elif proto == "ss":
            ob.update({"type": "shadowsocks",
                       "method": p.get("method", "aes-256-gcm"),
                       "password": p.get("password", "")})
            plugin = (p.get("plugin") or "").strip()
            opts = p.get("plugin_opts") or {}
            if plugin in ("obfs-local", "simple-obfs", "obfs"):
                ob["plugin"] = "obfs-local"
                ob["plugin_opts"] = f"obfs={opts.get('obfs', 'http')}" + (
                    f";obfs-host={opts['obfs-host']}" if opts.get("obfs-host") else "")
            elif plugin == "v2ray-plugin":
                ob["plugin"] = "v2ray-plugin"
                parts = [f"mode={opts.get('mode', 'websocket')}"]
                if opts.get("host"):
                    parts.append(f"host={opts['host']}")
                if opts.get("path"):
                    parts.append(f"path={opts['path']}")
                if _truthy(opts.get("tls")):
                    parts.append("tls")
                ob["plugin_opts"] = ";".join(parts)
            elif plugin:
                dropped += 1
                log.warning("singbox: dropped ss config with unknown plugin")
                continue
            transport = None
        elif proto == "hysteria2":
            ob.update({"type": "hysteria2", "password": p.get("password", "")})
            if p.get("obfs"):
                ob["obfs"] = {"type": p["obfs"],
                              "password": p.get("obfs_password", "")}
            if p.get("ports"):
                ob["server_ports"] = [p["ports"]]
            transport = None
        elif proto == "tuic":
            ob.update({"type": "tuic", "uuid": p["uuid"],
                       "password": p.get("password", ""),
                       "congestion_control": p.get("congestion_control", "bbr"),
                       "udp_relay_mode": p.get("udp_relay_mode", "native")})
            if not p.get("alpn"):
                p["alpn"] = ["h3"]
            transport = None
        else:
            dropped += 1
            continue

        tls_obj = None if proto == "ss" else _singbox_tls(p)
        if tls_obj:
            ob["tls"] = tls_obj
        if transport:
            ob["transport"] = transport
        outbounds.append(ob)

    if dropped:
        log.warning("singbox: %d config(s) dropped as unrepresentable", dropped)

    selector_targets = [o["tag"] for o in outbounds] + [e["tag"] for e in endpoints]
    group = (remark_prefix or "NightNote") + " - Select"
    outbounds.append({"type": "direct", "tag": "direct"})
    if selector_targets:
        outbounds.append({
            "type": "selector", "tag": group,
            "outbounds": selector_targets + ["direct"],
            "default": selector_targets[0],
        })
        final = group
    else:
        final = "direct"

    doc: dict[str, Any] = {"outbounds": outbounds, "route": {"final": final}}
    if endpoints:
        doc["endpoints"] = endpoints
    return json.dumps(doc, ensure_ascii=False, indent=2)
