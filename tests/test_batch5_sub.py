# تست‌های Batch 5 (subscription/webserver) — کاملاً self-contained،
# بدون هیچ واکشی شبکه‌ی واقعی (همه‌چیز mock است).
import os
import tempfile

os.environ.setdefault("BOT_TOKEN", "dummy-test-token")
os.environ.setdefault("ADMIN_IDS", "1")
os.environ.setdefault(
    "DATABASE_URL",
    "sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="b5-"), "test.db"))

import asyncio
import base64
import datetime as dt
import json
import zipfile

import pytest

from app.panel.sub_formats import (
    _parse_config,
    build_clash_yaml,
    build_singbox_json,
    detect_client_format,
    is_app_client,
    swap_config_host,
)

VLESS = ("vless://11111111-2222-3333-4444-555555555555@example.com:443"
         "?type=ws&security=tls&sni=example.com&path=%2Fws&host=cdn.example.com#main")
BACKUP_CFG = "trojan://backup-secret@backup.example.com:443?sni=backup.example.com#backup"


# ── UA detection ───────────────────────────────────────────────────────

@pytest.mark.parametrize("ua,expected", [
    ("Stash/2.5.0 (iPhone; iOS 17)", "clash"),
    ("clash-verge/2.0", "clash"),
    ("FlClash/0.8", "clash"),
    ("mihomo/1.19", "clash"),
    ("sing-box/1.11.0", "singbox"),
    ("SFA/1.11.0 (Android)", "singbox"),
    ("SFI/1.11.0 (iOS)", "singbox"),
    ("Karing/1.0", "singbox"),
    ("Husi/1.0", "singbox"),
    ("v2rayNG/1.8.5", "raw"),
    ("v2rayN/6.0", "raw"),
    ("Shadowrocket/2.2", "raw"),
    ("Streisand/1.0", "raw"),
    ("Hiddify/2.0", "raw"),
    ("NekoBox/1.3", "raw"),
    ("nekoray/3.0", "raw"),
    ("Happ/1.0", "raw"),
    ("Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/120 Safari/537.36", "browser"),
    ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) AppleWebKit/605 Safari/604", "browser"),
    ("Mozilla/5.0 Firefox/121.0", "browser"),
    ("curl/8.0", "raw"),
    ("", "raw"),
])
def test_ua_detection_table(ua, expected):
    assert detect_client_format(ua) == expected
    assert is_app_client(ua) == (expected != "browser")


# ── ss parsing variants ────────────────────────────────────────────────

def test_ss_sip002_base64url_with_plugin_ipv6():
    userinfo = base64.urlsafe_b64encode(
        b"chacha20-ietf-poly1305:secret").decode().rstrip("=")
    link = (f"ss://{userinfo}@[2001:db8::1]:8388/"
            "?plugin=obfs-local%3Bobfs%3Dhttp%3Bobfs-host%3Dcdn.example.com#sip")
    p = _parse_config(link)
    assert p["method"] == "chacha20-ietf-poly1305"
    assert p["password"] == "secret"
    assert p["server"] == "2001:db8::1" and p["port"] == 8388
    assert p["plugin"] == "obfs-local"
    assert p["plugin_opts"]["obfs-host"] == "cdn.example.com"
    clash = build_clash_yaml([link])
    assert "plugin: obfs" in clash and "cdn.example.com" in clash
    sb = json.loads(build_singbox_json([link]))
    ob = sb["outbounds"][0]
    assert ob["plugin"] == "obfs-local"
    assert "obfs-host=cdn.example.com" in ob["plugin_opts"]


def test_ss_standard_base64_with_plus_slash():
    # base64 استاندارد حاوی '+' — با urlsafe_b64decode خراب می‌شد
    pw = "p~ss?10>>"
    b64 = base64.b64encode(f"aes-256-gcm:{pw}".encode()).decode()
    assert "+" in b64 or "/" in b64
    p = _parse_config(f"ss://{b64}@example.com:8388#std")
    assert p["method"] == "aes-256-gcm" and p["password"] == pw


def test_ss_plain_userinfo():
    p = _parse_config("ss://aes-128-gcm:p%40ss%3Aw@host.example.com:443#plain")
    assert p["method"] == "aes-128-gcm" and p["password"] == "p@ss:w"


def test_ss_legacy_whole_base64():
    b64 = base64.b64encode(b"aes-256-gcm:pw@legacy.example.com:1080").decode()
    p = _parse_config(f"ss://{b64}#legacy")
    assert p["server"] == "legacy.example.com" and p["port"] == 1080
    assert p["password"] == "pw"


def test_ss2022_password_with_colon():
    userinfo = base64.urlsafe_b64encode(
        b"2022-blake3-aes-256-gcm:userkey:serverkey").decode().rstrip("=")
    p = _parse_config(f"ss://{userinfo}@example.com:8388#ss2022")
    assert p["method"] == "2022-blake3-aes-256-gcm"
    assert p["password"] == "userkey:serverkey"


# ── YAML escape / injection ────────────────────────────────────────────

def test_yaml_escape_injection():
    evil_name = 'x"\n  - name: injected\n    type: ss'
    link = ("trojan://p%22ass%0Aword@example.com:443?sni=example.com#"
            + evil_name.replace(" ", "%20").replace("\n", "%0A").replace('"', "%22"))
    out = build_clash_yaml([link], remark_prefix='Br"and\n- evil')
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load(out)
    assert len(doc["proxies"]) == 1
    assert doc["proxies"][0]["name"] == evil_name
    assert doc["proxies"][0]["password"] == 'p"ass\nword'
    assert doc["rules"] == ['MATCH,Br"and\n- evil - Select']


def test_yaml_path_and_host_escaped():
    link = ("vless://uuid-1@example.com:443?type=ws&security=tls"
            "&path=%2F%22%3A%0Aevil&host=a%22b#n")
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load(build_clash_yaml([link]))
    assert doc["proxies"][0]["ws-opts"]["path"] == '/":\nevil'
    assert doc["proxies"][0]["ws-opts"]["headers"]["Host"] == 'a"b'


# ── insecure TLS default ───────────────────────────────────────────────

def test_insecure_tls_default_secure():
    clash = build_clash_yaml([VLESS])
    assert "skip-cert-verify: false" in clash
    sb = json.loads(build_singbox_json([VLESS]))
    assert sb["outbounds"][0]["tls"]["insecure"] is False
    trojan = "trojan://pw@example.com:443?sni=example.com#t"
    assert "skip-cert-verify: false" in build_clash_yaml([trojan])
    assert json.loads(build_singbox_json([trojan]))["outbounds"][0]["tls"]["insecure"] is False


def test_insecure_tls_only_when_explicit():
    link = VLESS.replace("#main", "&allowInsecure=1#main")
    assert "skip-cert-verify: true" in build_clash_yaml([link])
    sb = json.loads(build_singbox_json([link]))
    assert sb["outbounds"][0]["tls"]["insecure"] is True
    # fp به‌تنهایی نباید insecure کند
    link_fp = VLESS.replace("#main", "&fp=chrome#main")
    assert "skip-cert-verify: false" in build_clash_yaml([link_fp])


# ── xhttp / httpupgrade / hy2 / tuic / wg ─────────────────────────────

XHTTP = ("vless://uuid-1@example.com:443?type=xhttp&security=reality"
         "&pbk=KEY&sid=ab&path=%2Fxh&host=cdn.example.com&mode=stream-one#xh")
HTTPUPGRADE = ("vless://uuid-2@example.com:443?type=httpupgrade&security=tls"
               "&sni=example.com&path=%2Fhu&host=cdn.example.com#hu")


def test_xhttp_clash_and_singbox_drop():
    clash = build_clash_yaml([XHTTP])
    assert "network: xhttp" in clash and "xhttp-opts:" in clash
    assert "stream-one" in clash
    sb = json.loads(build_singbox_json([XHTTP]))
    tags = [o["tag"] for o in sb["outbounds"]]
    assert "xh" not in tags  # sing-box xhttp ندارد: حذف صریح، نه خراب
    assert sb["route"]["final"] == "direct"


def test_httpupgrade_both_formats():
    clash = build_clash_yaml([HTTPUPGRADE])
    assert "v2ray-http-upgrade: true" in clash
    sb = json.loads(build_singbox_json([HTTPUPGRADE]))
    tr = sb["outbounds"][0]["transport"]
    assert tr["type"] == "httpupgrade" and tr["path"] == "/hu"
    assert tr["host"] == "cdn.example.com"


def test_hy2_tuic_wg_both_formats():
    links = [
        "hy2://pass@example.com:443?sni=example.com&obfs=salamander&obfs-password=ob#hy",
        "tuic://uuid-3:pass@example.com:443?sni=example.com&congestion_control=bbr#tu",
        ("wireguard://privkey%3D@example.com:51820?publickey=pubkey%3D"
         "&address=172.16.0.2%2F32%2Cfd01%3A%3A2%2F128&mtu=1280#wg"),
    ]
    clash = build_clash_yaml(links)
    for marker in ("type: hysteria2", "type: tuic", "type: wireguard",
                   "private-key:", "ipv6:"):
        assert marker in clash
    sb = json.loads(build_singbox_json(links))
    types = [o["type"] for o in sb["outbounds"]]
    assert "hysteria2" in types and "tuic" in types
    assert sb["endpoints"][0]["type"] == "wireguard"
    assert sb["endpoints"][0]["peers"][0]["public_key"] == "pubkey="


# ── IPv6 host swap ─────────────────────────────────────────────────────

@pytest.mark.parametrize("link,new_host,expected", [
    ("vless://u@[2001:db8::1]:443?type=ws#n", "2001:db8::2",
     "vless://u@[2001:db8::2]:443?type=ws#n"),
    ("vless://u@example.com:443#n", "[2001:db8::2]",
     "vless://u@[2001:db8::2]:443#n"),
    ("vless://u@[2001:db8::1]:8443#n", "1.2.3.4",
     "vless://u@1.2.3.4:8443#n"),
    ("trojan://pw@example.com:443?sni=example.com#n", "2001:db8::5",
     "trojan://pw@[2001:db8::5]:443?sni=example.com#n"),
])
def test_ipv6_host_swap(link, new_host, expected):
    assert swap_config_host(link, new_host) == expected


def test_ipv6_host_swap_vmess_and_ss_legacy():
    obj = {"v": "2", "ps": "n", "add": "2001:db8::1", "port": "443",
           "id": "uuid", "aid": "0", "net": "tcp", "tls": ""}
    link = "vmess://" + base64.b64encode(json.dumps(obj).encode()).decode()
    swapped = swap_config_host(link, "2001:db8::9")
    decoded = json.loads(base64.b64decode(swapped[len("vmess://"):]))
    assert decoded["add"] == "2001:db8::9"
    legacy = "ss://" + base64.b64encode(b"aes-256-gcm:pw@example.com:1080").decode() + "#l"
    p = _parse_config(swap_config_host(legacy, "2001:db8::7"))
    assert p["server"] == "2001:db8::7" and p["port"] == 1080


# ── sub-backup SSRF validation ─────────────────────────────────────────

def test_sub_backup_url_validation():
    from app.services.sub_backup import _is_public_ip, validate_backup_url
    assert validate_backup_url("https://sub.example.com/abc") is None
    assert validate_backup_url("http://8.8.8.8:8080/sub") is None
    for bad in ("file:///etc/passwd", "gopher://example.com/",
                "http://127.0.0.1/admin", "http://[::1]/",
                "http://169.254.169.254/latest/meta-data/",
                "http://10.0.0.5/sub", "http://192.168.1.1/sub",
                "https://user:pass@example.com/sub",
                "http://localhost:8080/sub", "http://foo.local/sub"):
        assert validate_backup_url(bad) is not None, bad
    assert _is_public_ip("8.8.8.8") and not _is_public_ip("100.64.0.1")
    assert not _is_public_ip("::1") and _is_public_ip("2606:4700:4700::1111")


# ── backup_restore guards ──────────────────────────────────────────────

def test_backup_restore_archive_traversal(tmp_path):
    from app.services.backup_restore import safe_extract_archive
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as zf:
        zf.writestr("../escape.txt", "x")
    with pytest.raises(RuntimeError):
        safe_extract_archive(str(evil), str(tmp_path / "out"))
    good = tmp_path / "good.zip"
    with zipfile.ZipFile(good, "w") as zf:
        zf.writestr("a/b.txt", "hello")
    out = safe_extract_archive(str(good), str(tmp_path / "out2"))
    assert out and out[0].read_text() == "hello"


def test_secure_backup_path_perms(tmp_path, monkeypatch):
    monkeypatch.setenv("BACKUP_DIR", str(tmp_path / "backups"))
    from app.services.backup_restore import make_backup_path, secure_backup_dir
    p = make_backup_path(".db")
    assert p.exists() and p.parent == secure_backup_dir()
    if os.name == "posix":
        assert oct(p.stat().st_mode & 0o777) == "0o600"
        assert oct(p.parent.stat().st_mode & 0o777) == "0o700"


# ── webserver: expired/disabled/quota => no configs ────────────────────

def _setup_db():
    from app.database.db import engine, get_session
    from app.database.models import Base, Panel, User
    Base.metadata.create_all(engine)
    with get_session() as s:
        user = s.query(User).filter_by(tg_id=999001).first()
        if not user:
            user = User(tg_id=999001, lang="fa")
            s.add(user)
            s.flush()
        panel = s.query(Panel).filter_by(name="b5-panel").first()
        if not panel:
            panel = Panel(name="b5-panel", base_url="https://panel.example.com",
                          inbound_id=1)
            s.add(panel)
            s.flush()
        return user.id, panel.id


def _make_service(user_id, panel_id, token, status="active", expire_at=None):
    from app.database.db import get_session
    from app.database.models import Service
    with get_session() as s:
        svc = s.query(Service).filter_by(sub_token=token).first()
        if svc:
            svc.status = status
            svc.expire_at = expire_at
            return svc.id
        svc = Service(user_id=user_id, panel_id=panel_id, remark="b5",
                      client_uuid="uuid-b5", client_email="b5@example.com",
                      sub_link="https://panel.example.com/sub/x",
                      sub_token=token, total_gb=10, status=status,
                      expire_at=expire_at, backup_ids="1")
        s.add(svc)
        s.flush()
        return svc.id


def _run_sub_requests(monkeypatch, traffic, requests):
    """requests: [(token, ua)] -> [(status, headers, text)] با mock کامل."""
    from aiohttp.test_utils import TestClient, TestServer

    from app.services import provisioning, sub_backup
    from app.webserver import server

    async def fake_configs(panel, sub_link, display_name=""):
        return [VLESS]

    async def fake_traffic(service_id):
        return traffic

    async def fake_backups(ids):
        return [BACKUP_CFG]

    monkeypatch.setattr(server, "build_client_configs", fake_configs)
    monkeypatch.setattr(provisioning, "refresh_traffic", fake_traffic)
    monkeypatch.setattr(sub_backup, "get_backup_configs_for_ids", fake_backups)
    server._config_cache.clear()
    server._traffic_cache.clear()
    server._rate_limiter._hits.clear()

    async def scenario():
        client = TestClient(TestServer(server.build_app()))
        await client.start_server()
        try:
            out = []
            for token, ua in requests:
                headers = {"User-Agent": ua}
                if "Mozilla" in ua:  # مرورگر واقعی Accept متنی می‌فرستد
                    headers["Accept"] = "text/html,application/xhtml+xml"
                resp = await client.get(f"/sub/{token}", headers=headers)
                out.append((resp.status, dict(resp.headers), await resp.text()))
            return out
        finally:
            await client.close()

    return asyncio.run(scenario())


ACTIVE_TRAFFIC = {"up": 10, "down": 20, "used": 30,
                  "total": 10 * 1024 ** 3, "enable": True}
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/120 Safari/537.36"


def test_expired_sub_returns_no_configs(monkeypatch):
    user_id, panel_id = _setup_db()
    past = dt.datetime.now(dt.UTC) - dt.timedelta(days=1)
    _make_service(user_id, panel_id, "b5-expired-token", "expired", past)
    results = _run_sub_requests(monkeypatch, ACTIVE_TRAFFIC, [
        ("b5-expired-token", "v2rayNG/1.8"),
        ("b5-expired-token", "clash-verge/2.0"),
        ("b5-expired-token", "sing-box/1.11"),
        ("b5-expired-token", BROWSER_UA),
    ])
    raw, clash, singbox, html = results
    assert base64.b64decode(raw[2]).decode() == ""
    assert "example.com" not in clash[2] and "backup-secret" not in clash[2]
    assert "proxies: []" in clash[2]
    assert "example.com" not in singbox[2] and "backup-secret" not in singbox[2]
    assert "فعال نیست" in html[2]
    assert "v2rayng://" not in html[2] and "data:image" not in html[2]
    for _, headers, _ in results:
        assert "no-store" in headers.get("Cache-Control", "")


def test_disabled_and_quota_sub_return_no_configs(monkeypatch):
    user_id, panel_id = _setup_db()
    future = dt.datetime.now(dt.UTC) + dt.timedelta(days=10)
    _make_service(user_id, panel_id, "b5-disabled-token", "disabled", future)
    _make_service(user_id, panel_id, "b5-quota-token", "active", future)
    _make_service(user_id, panel_id, "b5-paneloff-token", "active", future)

    quota_traffic = {"up": 5, "down": 5, "used": 10, "total": 10, "enable": True}
    results = _run_sub_requests(monkeypatch, quota_traffic, [
        ("b5-disabled-token", "v2rayNG/1.8"),
        ("b5-quota-token", "v2rayNG/1.8"),
        ("b5-quota-token", BROWSER_UA),
    ])
    assert base64.b64decode(results[0][2]).decode() == ""
    assert base64.b64decode(results[1][2]).decode() == ""
    assert "حجم تمام شده" in results[2][2]

    off_traffic = dict(ACTIVE_TRAFFIC, enable=False)
    results = _run_sub_requests(monkeypatch, off_traffic, [
        ("b5-paneloff-token", "clash-verge/2.0"),
    ])
    assert "example.com" not in results[0][2]


def test_active_sub_still_serves_configs_and_backups(monkeypatch):
    user_id, panel_id = _setup_db()
    future = dt.datetime.now(dt.UTC) + dt.timedelta(days=10)
    _make_service(user_id, panel_id, "b5-active-token", "active", future)
    results = _run_sub_requests(monkeypatch, ACTIVE_TRAFFIC, [
        ("b5-active-token", "v2rayNG/1.8"),
        ("b5-active-token", "Stash/2.5"),
        ("b5-active-token", BROWSER_UA),
    ])
    decoded = base64.b64decode(results[0][2]).decode()
    assert "vless://" in decoded and "backup-secret" in decoded
    assert "type: vless" in results[1][2]  # Stash => Clash YAML, نه HTML
    assert "data:image" in results[2][2]
    assert "Content-Security-Policy" in results[2][1]
    assert results[2][1].get("Referrer-Policy") == "no-referrer"


# ── هدرهای اطلاعیه ساب (announce / support / web page / title) ────────
def _sub_headers(monkeypatch, *, disp_name="Parhambld", token="tok123",
                 stored=None, public_base="https://media.example.com:8443"):
    from aiohttp import web

    from app.services import settings_store
    from app.webserver import server

    stored = stored or {}
    monkeypatch.setattr(settings_store, "get_setting",
                        lambda key, default="": stored.get(key, default))
    monkeypatch.setattr(server.settings, "PUBLIC_BASE_URL", public_base)
    monkeypatch.setattr(server.settings, "SUB_BRAND_NAME", "NightNote")
    resp = web.Response(text="x")
    server._apply_sub_headers(
        resp, traffic={"up": 10, "down": 20, "total": 0}, total_gb=0,
        expire_at=None, disp_name=disp_name, token=token)
    return resp.headers


def _decode_b64_header(value):
    assert value.startswith("base64:")
    return base64.b64decode(value[len("base64:"):]).decode()


def test_sub_announce_default_with_name(monkeypatch):
    h = _sub_headers(monkeypatch)
    announce = _decode_b64_header(h["announce"])
    assert "به NightNote خوش اومدی" in announce
    assert "اشتراک رو آپدیت کن" in announce
    assert announce.endswith("نام اشتراک شما: Parhambld")
    assert _decode_b64_header(h["Profile-Title"]) == "NightNote-Parhambld"
    assert h["profile-web-page-url"] == \
        "https://media.example.com:8443/sub/tok123"
    assert "support-url" not in h  # placeholder/تنظیم‌نشده


def test_sub_announce_custom_and_support(monkeypatch):
    h = _sub_headers(monkeypatch, stored={
        "sub_announce": "اشتراک {name} فعال است",
        "support_username": "@NightNoteSupport",
    })
    assert _decode_b64_header(h["announce"]) == "اشتراک Parhambld فعال است"
    assert h["support-url"] == "https://t.me/NightNoteSupport"


def test_sub_headers_placeholder_support_and_no_token(monkeypatch):
    h = _sub_headers(monkeypatch, token="",
                     stored={"support_username": "YourSupport"})
    assert "support-url" not in h
    assert "profile-web-page-url" not in h


def test_sub_title_brand_not_duplicated(monkeypatch):
    h = _sub_headers(monkeypatch, disp_name="NightNote-Parhambld")
    assert _decode_b64_header(h["Profile-Title"]) == "NightNote-Parhambld"


# ── کانفیگ اطلاعاتی اول ساب ──────────────────────────────────────────
def _info_remarks(line):
    from urllib.parse import unquote
    assert line.startswith(
        "vless://00000000-0000-0000-0000-000000000000@127.0.0.1:443"
        "?encryption=none&security=none&type=tcp#")
    return unquote(line.split("#", 1)[1])


def test_info_config_unlimited_remarks():
    from app.webserver.server import build_info_config
    exp = dt.datetime.now(dt.UTC) + dt.timedelta(days=89, hours=12)
    line = build_info_config(
        disp_name="Parhambld",
        traffic={"up": 1024 ** 3, "down": 2 * 1024 ** 3, "total": 0},
        total_gb=0, expire_at=exp)
    assert _info_remarks(line) == "Parhambld ❪∞❫-❪90Day❫"
    # remarks باید URL-encode شده باشد (فاصله/پرانتز خام در لینک نباشد)
    assert " " not in line and "❪" not in line


def test_info_config_volume_remaining():
    from app.webserver.server import build_info_config
    exp = dt.datetime.now(dt.UTC) + dt.timedelta(days=9, hours=1)
    line = build_info_config(
        disp_name="Ali",
        traffic={"up": int(1.5 * 1024 ** 3), "down": int(5.28 * 1024 ** 3),
                 "total": 10 * 1024 ** 3},
        total_gb=10, expire_at=exp)
    assert _info_remarks(line) == "Ali ❪3.22GB❫-❪10Day❫"
    # بدون traffic: حجم سرویس، مصرف صفر
    line = build_info_config(disp_name="Ali", traffic=None, total_gb=50,
                             expire_at=exp)
    assert _info_remarks(line) == "Ali ❪50.00GB❫-❪10Day❫"
    # نه traffic نه حجم: بدون کانفیگ اطلاعاتی
    assert build_info_config(disp_name="Ali", traffic=None, total_gb=0,
                             expire_at=exp) is None


def test_info_config_first_in_raw_not_in_clash(monkeypatch):
    # شبیه‌سازی مسیر handle_sub برای فرمت خام و clash با همان توابع
    from app.webserver.server import build_info_config
    exp = dt.datetime.now(dt.UTC) + dt.timedelta(days=30)
    info = build_info_config(disp_name="Ali", traffic={"up": 0, "down": 0,
                             "total": 0}, total_gb=0, expire_at=exp)
    lines = [info, VLESS]
    body = base64.b64decode(base64.b64encode("\n".join(lines).encode())).decode()
    first, second = body.splitlines()
    assert _info_remarks(first).startswith("Ali ")
    assert second == VLESS
    clash = build_clash_yaml([VLESS], remark_prefix="Ali")
    assert "❪" not in clash and "127.0.0.1" not in clash


def test_npv_tunnel_chrome_ua_without_html_accept_is_raw():
    """NPV Tunnel UA کروم می‌فرستد؛ با Accept غیر HTML باید raw بگیرد."""
    ua = ("Mozilla/5.0 (Linux; Android 14; K) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/127.0.0.0 Mobile Safari/537.36")
    assert detect_client_format(ua, "*/*") == "raw"
    assert detect_client_format(
        ua, "text/html,application/xhtml+xml,*/*;q=0.8") == "browser"
    assert detect_client_format(ua) == "browser"
