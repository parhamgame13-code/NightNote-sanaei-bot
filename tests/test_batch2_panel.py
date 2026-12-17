# Batch 2 (panel integrity) tests — mocked panel, no live calls.
import asyncio
import datetime as dt
import json
import os
import sys
import tempfile

os.environ.setdefault("BOT_TOKEN", "123:dummy")
os.environ.setdefault("ADMIN_IDS", "1")
os.environ.setdefault(
    "DATABASE_URL",
    "sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="batch2-"), "t.db"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest  # noqa: E402

from app.panel.xui import XUIClient, XUIError, make_client_from_panel  # noqa: E402
from app.services import provisioning as prov  # noqa: E402

UTC = dt.UTC


def run(coro):
    return asyncio.run(coro)


class FakeContent:
    def __init__(self, raw: bytes):
        self.raw = raw

    async def read(self, n=-1):
        return self.raw if n < 0 else self.raw[:n]

    async def iter_chunked(self, n):
        # chunkهای کوچک: مثل aiohttp واقعی که بدنه را تکه‌تکه می‌دهد
        for i in range(0, len(self.raw), 64):
            yield self.raw[i:i + 64]


class FakeResp:
    def __init__(self, status, body):
        self.status = status
        self.content = FakeContent(body if isinstance(body, bytes)
                                   else json.dumps(body).encode())

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, headers=None, **kw):
        self.calls.append((method, url, kw))
        return self.responses.pop(0)


def client_with(responses):
    c = XUIClient("https://panel.example", token="t")
    session = FakeSession(responses)

    async def fake_session():
        return session

    c._get_session = fake_session
    return c, session


# ---------- 1. success:false / non-2xx / malformed raise ----------
def test_request_success_false_raises():
    c, _ = client_with([FakeResp(200, {"success": False, "msg": "boom"})])
    with pytest.raises(XUIError, match="boom"):
        run(c._request("POST", "/panel/api/clients/update/x"))


def test_request_non_2xx_and_malformed_raise():
    c, _ = client_with([FakeResp(500, {"success": True})])
    with pytest.raises(XUIError):
        run(c._request("POST", "/x"))
    c, _ = client_with([FakeResp(200, b"<html>not json")])
    with pytest.raises(XUIError):
        run(c._request("POST", "/x"))


def test_mutating_calls_raise_on_panel_failure():
    # delete / reset / update must not fake success
    c, _ = client_with([FakeResp(200, {"success": False, "msg": "nope"})])
    with pytest.raises(XUIError):
        run(c.delete_client(1, "a-b"))
    c, _ = client_with([FakeResp(200, {"success": False, "msg": "nope"})])
    with pytest.raises(XUIError):
        run(c.reset_client_traffic(1, "a-b"))


def test_delete_missing_client_is_ok():
    c, _ = client_with([FakeResp(404, {"success": False, "msg": "404"})])
    assert run(c.delete_client(1, "gone")) is True
    c, _ = client_with([FakeResp(200, {"success": False,
                                        "msg": "client not found"})])
    assert run(c.delete_client(1, "gone")) is True


# ---------- 2. disable = read-modify only enable ----------
EXISTING = {
    "id": "uuid-1", "email": "user-abc", "subId": "strongSubId123456",
    "password": "pw-123", "flow": "xtls-rprx-vision", "limitIp": 2,
    "totalGB": 50 * 1024 ** 3, "expiryTime": 1893456000000,
    "enable": True, "tgId": 0, "comment": "hi", "reset": 0,
    "someFutureField": {"x": 1},
}
INBOUND_VLESS = {
    "id": 1, "protocol": "vless", "remark": "DE",
    "streamSettings": json.dumps({"network": "tcp", "security": "reality"}),
    "settings": json.dumps({"clients": [EXISTING]}),
}


def capture_client(inbounds):
    c = XUIClient("https://panel.example", token="t")
    sent = {}

    async def fake_list():
        return inbounds

    async def fake_request(method, path, **kw):
        sent["method"], sent["path"], sent["body"] = method, path, kw.get("json")
        return {"success": True}

    c.list_inbounds = fake_list
    c._request = fake_request
    return c, sent


def test_disable_preserves_expiry_total_and_unknown_fields():
    c, sent = capture_client([INBOUND_VLESS])
    # old call shape passed total_gb=0/expire_days=0 — must be ignored
    assert run(c.set_client_enable(1, "uuid-1", "user-abc", 0, 0,
                                   enable=False)) is True
    client = sent["body"]["client"]
    assert client["enable"] is False
    assert client["expiryTime"] == EXISTING["expiryTime"]
    assert client["totalGB"] == EXISTING["totalGB"]
    assert client["subId"] == EXISTING["subId"]
    assert client["password"] == EXISTING["password"]
    assert client["flow"] == "xtls-rprx-vision"
    assert client["someFutureField"] == {"x": 1}
    assert "inboundIds" not in sent["body"]


def test_update_missing_client_raises_not_found():
    c, _sent = capture_client([dict(INBOUND_VLESS,
                                    settings=json.dumps({"clients": []}))])
    with pytest.raises(XUIError) as ei:
        run(c.update_client(1, "u", "missing", total_gb=10))
    assert ei.value.not_found is True


# ---------- 4. renew expiry math ----------
def test_renew_expiry_stacks_on_remaining_days():
    now = dt.datetime(2026, 12, 16, tzinfo=UTC)
    old = now + dt.timedelta(days=3)  # early auto-renew
    assert prov.compute_renew_expiry(old, 30, now) == old + dt.timedelta(days=30)
    old = now - dt.timedelta(days=5)  # already expired
    assert prov.compute_renew_expiry(old, 30, now) == now + dt.timedelta(days=30)
    assert prov.compute_renew_expiry(None, 30, now) == now + dt.timedelta(days=30)
    assert prov.compute_renew_expiry(old, 0, now) is None  # unlimited plan


# ---------- 3. grace period ----------
def test_grace_period_decision():
    now = dt.datetime(2026, 12, 16, tzinfo=UTC)
    assert prov.should_delete_expired(now - dt.timedelta(days=6), now) is False
    assert prov.should_delete_expired(now - dt.timedelta(days=7), now) is True
    assert prov.should_delete_expired(now - dt.timedelta(days=30), now) is True
    assert prov.should_delete_expired(now + dt.timedelta(days=10), now) is False
    # quota-exhausted with time left / unlimited time: never auto-delete
    assert prov.should_delete_expired(None, now) is False


# ---------- 6/8. flow per protocol, password, limit_ip, subId ----------
def add_on(inbound):
    c, sent = capture_client([inbound])
    res = run(c.add_client(inbound_id=inbound["id"], email="user-abc",
                           total_gb=10, expire_days=30, limit_ip=3))
    return res, sent["body"]["client"]


def test_add_vless_tcp_reality_gets_vision():
    res, client = add_on(dict(INBOUND_VLESS, settings=json.dumps({"clients": []})))
    assert client["flow"] == "xtls-rprx-vision"
    assert client["limitIp"] == 3
    assert res["subId"] == client["subId"] != "user-abc"
    assert len(client["subId"]) >= 16
    assert client["password"] and len(client["password"]) >= 16


@pytest.mark.parametrize("protocol,stream", [
    ("vless", {"network": "ws", "security": "tls"}),
    ("vless", {"network": "tcp", "security": "none"}),
    ("trojan", {"network": "tcp", "security": "tls"}),
    ("shadowsocks", {"network": "tcp", "security": "none"}),
    ("vmess", {"network": "tcp", "security": "tls"}),
])
def test_add_no_vision_where_invalid_and_password_present(protocol, stream):
    inbound = {"id": 2, "protocol": protocol,
               "streamSettings": json.dumps(stream),
               "settings": json.dumps({"clients": []})}
    _res, client = add_on(inbound)
    assert client["flow"] == ""
    assert client["password"] and len(client["password"]) >= 16


def test_email_suffix_entropy():
    emails = {prov._gen_email(42, "myname") for _ in range(50)}
    assert len(emails) == 50
    for e in emails:
        suffix = e.rsplit("-", 1)[1]
        assert len(suffix) >= 16
        assert e.startswith("myname-")


def test_sub_ids_unique_and_not_email():
    ids = set()
    for _ in range(20):
        _res, client = add_on(dict(INBOUND_VLESS,
                                   settings=json.dumps({"clients": []})))
        assert client["subId"] != client["email"]
        assert client["email"] not in client["subId"]
        ids.add(client["subId"])
    assert len(ids) == 20


# ---------- 9. verify_ssl defaults ----------
def test_verify_ssl_defaults_true():
    assert XUIClient("https://x").verify_ssl is True

    class P:
        base_url = "https://x"
        username = ""
        password = ""
        sni = ""
        token = ""
        verify_ssl = None
    assert make_client_from_panel(P()).verify_ssl is True
    P.verify_ssl = False  # explicit per-panel opt-out
    assert make_client_from_panel(P()).verify_ssl is False


# ---------- 7. capacity recount/enforcement (tmp sqlite) ----------
def test_capacity_recount_and_enforcement():
    from app.database.db import engine, get_session
    from app.database.models import Base, Panel, Service, User
    Base.metadata.create_all(engine)
    with get_session() as s:
        u = User(tg_id=999001)
        p = Panel(name="t", base_url="https://x", capacity=1,
                  active_clients=99)  # drifted counter
        s.add_all([u, p])
        s.flush()
        s.add(Service(user_id=u.id, panel_id=p.id, client_email="a",
                      status="active"))
        s.add(Service(user_id=u.id, panel_id=p.id, client_email="b",
                      status="expired"))
        pid = p.id
    prov.recount_all_panels()
    with get_session() as s:
        panel = s.query(Panel).filter_by(id=pid).first()
        assert panel.active_clients == 1  # recounted from DB, drift fixed
        s.expunge(panel)
    with pytest.raises(RuntimeError):
        prov._ensure_capacity(panel)
