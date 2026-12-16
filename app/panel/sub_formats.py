# ══════════════════════════════════════════════════════════════════════
# 🔷  این ربات توسط کانال تلگرام @NightNote_official ساخته و توسعه یافته است.
#     هرگونه کپی‌برداری، بازفروش یا بازنشر این کد بدون اجازه‌ی صریح صاحب
#     کانال، نقض مالکیت این پروژه است و تخلف محسوب می‌شود.
#     © NightNote — Created by @NightNote_official — Unauthorized copying/
#     redistribution of this code is strictly prohibited.
# ══════════════════════════════════════════════════════════════════════
"""تشخیص فرمت مناسب برای هر کلاینت (بر اساس User-Agent) و تبدیل لینک‌های خام
کانفیگ (vless/vmess/trojan/ss) به فرمت YAML مورد نیاز Clash/Clash-Meta یا
JSON مورد نیاز sing-box.

این ماژول کاملاً مستقل و fail-soft است: اگر پارس یک کانفیگ خاص شکست بخورد،
فقط همان یکی نادیده گرفته می‌شود و بقیه‌ی کانفیگ‌ها در خروجی می‌مانند —
هیچ‌وقت کل خروجی به خاطر یک کانفیگ خراب خالی نمی‌شود.
"""
from __future__ import annotations

import base64
import json
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, unquote, urlparse

# ── تشخیص فرمت کلاینت از روی User-Agent ────────────────────────────────

_CLASH_MARKERS = ("clash", "clashmeta", "clash-verge", "clash.meta", "flclash", "stash")
_SINGBOX_MARKERS = ("sing-box", "singbox", "karing", "husi", "sfa", "sfi", "sfm")


def detect_client_format(user_agent: str) -> str:
    """یکی از سه مقدار را برمی‌گرداند: 'clash' / 'singbox' / 'raw'.

    'raw' یعنی همان رفتار قبلی (متن base64 خام) — برای v2rayNG، v2rayN،
    streisand، hiddify، nekoray، shadowrocket، و هر اپ ناشناخته‌ی دیگر.
    """
    ua = (user_agent or "").lower()
    if not ua:
        return "raw"
    if any(m in ua for m in _CLASH_MARKERS):
        return "clash"
    if any(m in ua for m in _SINGBOX_MARKERS):
        return "singbox"
    # نکته: نسخه‌های جدید nekobox هم از sing-box format پشتیبانی می‌کنند اما
    # UA آن‌ها اغلب حاوی "nekobox" است که می‌تواند raw هم بخواهد؛ برای اطمینان
    # و سازگاری با نسخه‌های قدیمی‌تر، nekobox عمداً در raw می‌ماند مگر اینکه
    # صراحتاً sing-box را در UA خودش اعلام کند (که در _SINGBOX_MARKERS پوشش
    # داده شده).
    return "raw"


# ── پارس کردن یک لینک کانفیگ خام به یک دیکشنری میانی یکسان ─────────────

def _parse_vmess(link: str) -> Optional[Dict[str, Any]]:
    try:
        b64 = link[len("vmess://"):]
        padded = b64 + "=" * (-len(b64) % 4)
        obj = json.loads(base64.b64decode(padded).decode("utf-8", "ignore"))
        return {
            "proto": "vmess",
            "name": obj.get("ps") or "config",
            "server": obj.get("add", ""),
            "port": int(obj.get("port") or 443),
            "uuid": obj.get("id", ""),
            "alter_id": int(obj.get("aid") or 0),
            "network": obj.get("net", "tcp"),
            "path": obj.get("path", "") or "",
            "host": obj.get("host", "") or "",
            "tls": (obj.get("tls") or "") in ("tls", "reality"),
            "sni": obj.get("sni") or obj.get("host") or "",
            "service_name": obj.get("path", "") if obj.get("net") == "grpc" else "",
        }
    except Exception:
        return None


def _parse_generic(link: str, proto: str) -> Optional[Dict[str, Any]]:
    """برای vless / trojan / ss که همگی ساختار scheme://user@host:port?query#name دارند."""
    try:
        u = urlparse(link)
        name = unquote(u.fragment) if u.fragment else proto
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        server = u.hostname or ""
        port = u.port or 443
        result: Dict[str, Any] = {
            "proto": proto,
            "name": name,
            "server": server,
            "port": int(port),
            "network": q.get("type", "tcp"),
            "path": q.get("path", "") or "",
            "host": q.get("host", "") or "",
            "sni": q.get("sni", "") or q.get("peer", "") or server,
            "tls": q.get("security", "") in ("tls", "reality", "xtls"),
            "reality": q.get("security", "") == "reality",
            "pbk": q.get("pbk", ""),
            "sid": q.get("sid", ""),
            "fp": q.get("fp", "chrome"),
            "flow": q.get("flow", "") or "",
            "service_name": q.get("serviceName", "") or "",
        }
        if proto == "vless":
            result["uuid"] = unquote(u.username or "")
        elif proto == "trojan":
            result["password"] = unquote(u.username or "")
        elif proto == "ss":
            # دو حالت رایج: ss://base64(method:password)@host:port#name
            # یا (قدیمی‌تر) ss://base64(method:password@host:port)#name
            userinfo = u.username or ""
            try:
                padded = userinfo + "=" * (-len(userinfo) % 4)
                decoded = base64.urlsafe_b64decode(padded).decode("utf-8", "ignore")
            except Exception:
                decoded = unquote(userinfo)
            if ":" in decoded:
                method, _, password = decoded.partition(":")
            else:
                method, password = "aes-256-gcm", decoded
            result["method"] = method
            result["password"] = password
        return result
    except Exception:
        return None


def _parse_config(link: str) -> Optional[Dict[str, Any]]:
    if link.startswith("vmess://"):
        return _parse_vmess(link)
    if link.startswith("vless://"):
        return _parse_generic(link, "vless")
    if link.startswith("trojan://"):
        return _parse_generic(link, "trojan")
    if link.startswith("ss://"):
        return _parse_generic(link, "ss")
    return None


def _yaml_escape(s: str) -> str:
    s = (s or "").replace("\\", "\\\\").replace('"', '\\"')
    return f'"{s}"'


# ── تولید خروجی Clash / Clash-Meta (YAML) ──────────────────────────────

def build_clash_yaml(configs: List[str], remark_prefix: str = "") -> str:
    proxies: List[Dict[str, Any]] = []
    names: List[str] = []
    for link in configs:
        p = _parse_config(link)
        if not p:
            continue
        name = p["name"] or f"{remark_prefix or 'config'}-{len(proxies) + 1}"
        # جلوگیری از نام تکراری (Clash با نام تکراری proxy را رد می‌کند)
        base_name, i = name, 1
        while name in names:
            i += 1
            name = f"{base_name} #{i}"
        names.append(name)
        p["_clash_name"] = name
        proxies.append(p)

    if not proxies:
        return "proxies: []\nproxy-groups: []\nrules:\n  - MATCH,DIRECT\n"

    lines: List[str] = ["proxies:"]
    for p in proxies:
        n = _yaml_escape(p["_clash_name"])
        proto = p["proto"]
        lines.append(f"  - name: {n}")
        if proto == "vmess":
            lines.append("    type: vmess")
            lines.append(f"    server: {_yaml_escape(p['server'])}")
            lines.append(f"    port: {p['port']}")
            lines.append(f"    uuid: {_yaml_escape(p['uuid'])}")
            lines.append(f"    alterId: {p['alter_id']}")
            lines.append("    cipher: auto")
            lines.append(f"    tls: {'true' if p['tls'] else 'false'}")
            lines.append(f"    network: {p['network']}")
            if p["tls"] and p.get("sni"):
                lines.append(f"    servername: {_yaml_escape(p['sni'])}")
            if p["network"] == "ws":
                lines.append("    ws-opts:")
                lines.append(f"      path: {_yaml_escape(p.get('path') or '/')}")
                if p.get("host"):
                    lines.append("      headers:")
                    lines.append(f"        Host: {_yaml_escape(p['host'])}")
            elif p["network"] == "grpc" and p.get("service_name"):
                lines.append("    grpc-opts:")
                lines.append(f"      grpc-service-name: {_yaml_escape(p['service_name'])}")
        elif proto == "vless":
            lines.append("    type: vless")
            lines.append(f"    server: {_yaml_escape(p['server'])}")
            lines.append(f"    port: {p['port']}")
            lines.append(f"    uuid: {_yaml_escape(p['uuid'])}")
            lines.append(f"    tls: {'true' if p['tls'] else 'false'}")
            lines.append(f"    network: {p['network']}")
            if p.get("flow"):
                lines.append(f"    flow: {_yaml_escape(p['flow'])}")
            if p.get("sni"):
                lines.append(f"    servername: {_yaml_escape(p['sni'])}")
            if p.get("fp"):
                lines.append(f"    client-fingerprint: {_yaml_escape(p['fp'])}")
            if p.get("reality"):
                lines.append("    reality-opts:")
                lines.append(f"      public-key: {_yaml_escape(p.get('pbk', ''))}")
                if p.get("sid"):
                    lines.append(f"      short-id: {_yaml_escape(p['sid'])}")
            if p["network"] == "ws":
                lines.append("    ws-opts:")
                lines.append(f"      path: {_yaml_escape(p.get('path') or '/')}")
                if p.get("host"):
                    lines.append("      headers:")
                    lines.append(f"        Host: {_yaml_escape(p['host'])}")
            elif p["network"] == "grpc" and p.get("service_name"):
                lines.append("    grpc-opts:")
                lines.append(f"      grpc-service-name: {_yaml_escape(p['service_name'])}")
        elif proto == "trojan":
            lines.append("    type: trojan")
            lines.append(f"    server: {_yaml_escape(p['server'])}")
            lines.append(f"    port: {p['port']}")
            lines.append(f"    password: {_yaml_escape(p['password'])}")
            lines.append("    skip-cert-verify: true")
            if p.get("sni"):
                lines.append(f"    sni: {_yaml_escape(p['sni'])}")
            if p["network"] and p["network"] != "tcp":
                lines.append(f"    network: {p['network']}")
                if p["network"] == "ws":
                    lines.append("    ws-opts:")
                    lines.append(f"      path: {_yaml_escape(p.get('path') or '/')}")
                    if p.get("host"):
                        lines.append("      headers:")
                        lines.append(f"        Host: {_yaml_escape(p['host'])}")
                elif p["network"] == "grpc" and p.get("service_name"):
                    lines.append("    grpc-opts:")
                    lines.append(f"      grpc-service-name: {_yaml_escape(p['service_name'])}")
        elif proto == "ss":
            lines.append("    type: ss")
            lines.append(f"    server: {_yaml_escape(p['server'])}")
            lines.append(f"    port: {p['port']}")
            lines.append(f"    cipher: {_yaml_escape(p.get('method', 'aes-256-gcm'))}")
            lines.append(f"    password: {_yaml_escape(p.get('password', ''))}")
        lines.append("    udp: true")

    proxy_names_yaml = ", ".join(_yaml_escape(p["_clash_name"]) for p in proxies)
    lines.append("proxy-groups:")
    lines.append(f"  - name: {_yaml_escape((remark_prefix or 'NightNote') + ' - Select')}")
    lines.append("    type: select")
    lines.append(f"    proxies: [{proxy_names_yaml}, Auto]")
    lines.append(f"  - name: Auto")
    lines.append("    type: url-test")
    lines.append(f"    proxies: [{proxy_names_yaml}]")
    lines.append("    url: http://www.gstatic.com/generate_204")
    lines.append("    interval: 300")
    lines.append("rules:")
    lines.append(f"  - MATCH,{_yaml_escape((remark_prefix or 'NightNote') + ' - Select')}")

    return "\n".join(lines) + "\n"


# ── تولید خروجی sing-box (JSON) ─────────────────────────────────────────

def build_singbox_json(configs: List[str], remark_prefix: str = "") -> str:
    outbounds: List[Dict[str, Any]] = []
    tags: List[str] = []
    for link in configs:
        p = _parse_config(link)
        if not p:
            continue
        tag = p["name"] or f"{remark_prefix or 'config'}-{len(outbounds) + 1}"
        base_tag, i = tag, 1
        while tag in tags:
            i += 1
            tag = f"{base_tag} #{i}"
        tags.append(tag)

        ob: Dict[str, Any] = {"tag": tag, "server": p["server"], "server_port": p["port"]}

        tls_obj: Optional[Dict[str, Any]] = None
        if p.get("tls"):
            tls_obj = {"enabled": True, "server_name": p.get("sni") or p["server"],
                       "insecure": True}
            if p.get("reality"):
                tls_obj["reality"] = {"enabled": True, "public_key": p.get("pbk", ""),
                                       "short_id": p.get("sid", "")}
            if p.get("fp"):
                tls_obj["utls"] = {"enabled": True, "fingerprint": p["fp"]}

        transport_obj: Optional[Dict[str, Any]] = None
        network = p.get("network") or "tcp"
        if network == "ws":
            transport_obj = {"type": "ws", "path": p.get("path") or "/"}
            if p.get("host"):
                transport_obj["headers"] = {"Host": p["host"]}
        elif network == "grpc" and p.get("service_name"):
            transport_obj = {"type": "grpc", "service_name": p["service_name"]}

        if p["proto"] == "vmess":
            ob.update({"type": "vmess", "uuid": p["uuid"], "security": "auto",
                       "alter_id": p["alter_id"]})
        elif p["proto"] == "vless":
            ob.update({"type": "vless", "uuid": p["uuid"]})
            if p.get("flow"):
                ob["flow"] = p["flow"]
        elif p["proto"] == "trojan":
            ob.update({"type": "trojan", "password": p["password"]})
        elif p["proto"] == "ss":
            ob.update({"type": "shadowsocks", "method": p.get("method", "aes-256-gcm"),
                       "password": p.get("password", "")})
            # shadowsocks در sing-box معمولاً tls/transport ندارد
            tls_obj = None
            transport_obj = None

        if tls_obj:
            ob["tls"] = tls_obj
        if transport_obj:
            ob["transport"] = transport_obj

        outbounds.append(ob)

    if not outbounds:
        outbounds = [{"type": "direct", "tag": "direct"}]
        selector_targets = ["direct"]
    else:
        outbounds.append({"type": "direct", "tag": "direct"})
        selector_targets = [o["tag"] for o in outbounds if o["type"] != "direct"]
        outbounds.append({
            "type": "selector",
            "tag": (remark_prefix or "NightNote") + " - Select",
            "outbounds": selector_targets + ["direct"],
            "default": selector_targets[0] if selector_targets else "direct",
        })

    doc = {
        "outbounds": outbounds,
        "route": {
            "final": (remark_prefix or "NightNote") + " - Select" if selector_targets else "direct",
        },
    }
    return json.dumps(doc, ensure_ascii=False, indent=2)
