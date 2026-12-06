"""End-to-end Google sync test against a local fake of Google OAuth + Drive appDataFolder."""
import base64
import json
import threading
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from kilowatcher import cloud, config


class FakeGoogle:
    def __init__(self):
        self.files = {}  # id -> {"name", "body"}
        self.n = 0
        self.issued = set()
        self.revoked = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _json(self, code, obj):
                b = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def _body(self):
                return self.rfile.read(int(self.headers.get("Content-Length", 0)))

            def _authed(self):
                tok = self.headers.get("Authorization", "")[7:]
                if tok not in fake.issued:
                    self._json(401, {"error": "bad token"})
                    return False
                return True

            def do_POST(self):
                u = urllib.parse.urlparse(self.path)
                if u.path == "/token":
                    f = {k: v[0] for k, v in urllib.parse.parse_qs(self._body().decode()).items()}
                    fake.n += 1
                    at = f"access-{fake.n}"
                    fake.issued.add(at)
                    if f["grant_type"] == "authorization_code":
                        assert f["code"] == "the-code" and len(f["code_verifier"]) > 40
                        payload = base64.urlsafe_b64encode(
                            json.dumps({"email": "me@example.com"}).encode()).decode().rstrip("=")
                        return self._json(200, {"access_token": at, "expires_in": 3600,
                                                "refresh_token": "refresh-1",
                                                "id_token": f"x.{payload}.y",
                                                "scope": cloud.SCOPES})
                    assert f["refresh_token"] == "refresh-1"
                    return self._json(200, {"access_token": at, "expires_in": 3600})
                if u.path == "/revoke":
                    fake.revoked.append(self._body())
                    return self._json(200, {})
                if u.path == "/upload/files" and self._authed():
                    body = self._body()
                    boundary = self.headers["Content-Type"].split("boundary=")[1]
                    parts = body.split(f"--{boundary}".encode())
                    meta = json.loads(parts[1].split(b"\r\n\r\n", 1)[1].strip())
                    content = parts[2].split(b"\r\n\r\n", 1)[1].rstrip(b"\r\n")
                    assert meta["parents"] == ["appDataFolder"]
                    fake.n += 1
                    fid = f"f{fake.n}"
                    fake.files[fid] = {"name": meta["name"], "body": content}
                    return self._json(200, {"id": fid})

            def do_PATCH(self):
                fid = self.path.split("/files/")[1].split("?")[0]
                if self._authed():
                    fake.files[fid]["body"] = self._body()
                    self._json(200, {"id": fid})

            def do_GET(self):
                if not self._authed():
                    return
                u = urllib.parse.urlparse(self.path)
                if u.path == "/drive/files":
                    assert "appDataFolder" in u.query
                    return self._json(200, {"files": [{"id": k, "name": v["name"]}
                                                      for k, v in fake.files.items()]})
                fid = u.path.split("/files/")[1]
                self.send_response(200)
                self.end_headers()
                self.wfile.write(fake.files[fid]["body"])

            def do_DELETE(self):
                if self._authed():
                    fake.files.pop(self.path.split("/files/")[1], None)
                    self.send_response(204)
                    self.end_headers()

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture
def google(monkeypatch, tmp_path):
    g = FakeGoogle()
    monkeypatch.setattr(cloud, "AUTH_URL", g.base + "/auth")
    monkeypatch.setattr(cloud, "TOKEN_URL", g.base + "/token")
    monkeypatch.setattr(cloud, "REVOKE_URL", g.base + "/revoke")
    monkeypatch.setattr(cloud, "DRIVE_URL", g.base + "/drive")
    monkeypatch.setattr(cloud, "UPLOAD_URL", g.base + "/upload")
    monkeypatch.setattr(cloud, "TOKEN_FILE", tmp_path / "google_token.bin")
    monkeypatch.setattr(cloud, "client", lambda: ("test-client", "test-secret"))

    def fake_browser(url):  # play the user: Google redirects back with a code
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        assert q["code_challenge_method"] == ["S256"] and "drive.appdata" in q["scope"][0]
        back = q["redirect_uri"][0] + "?" + urllib.parse.urlencode(
            {"code": "the-code", "state": q["state"][0]})
        threading.Thread(target=lambda: urllib.request.urlopen(back, timeout=5).read(),
                         daemon=True).start()
        return True

    monkeypatch.setattr(cloud.webbrowser, "open", fake_browser)
    yield g
    g.srv.shutdown()


def payload(mid, name, kwh):
    return {"app": "kilowatcher", "machine_id": mid, "name": name, "updated": 0,
            "now": {"total_w": 100}, "today": {"kwh": kwh, "cost": kwh * 7},
            "month": {"kwh": kwh * 3, "cost": kwh * 21}, "projection": {"kwh": 1, "cost": 7},
            "currency": "INR", "symbol": "₹", "daily": [{"day": "2026-12-05", "kwh": kwh,
                                                         "cost": kwh * 7}]}


def test_sign_in_and_two_pcs_sync(google, monkeypatch, tmp_path):
    acc = cloud.Account()
    assert not acc.signed_in
    acc._login("test-client", "test-secret")  # same code path as the Sign-in button
    assert acc.login_state == "idle", acc.login_error
    assert acc.signed_in and acc.email == "me@example.com"
    raw = cloud.TOKEN_FILE.read_bytes()
    assert b"refresh-1" not in raw  # encrypted with DPAPI
    assert cloud.Account().signed_in  # survives a restart

    # PC A and PC B share the Google account; simulate them by swapping machine ids
    sync = cloud.CloudSync.__new__(cloud.CloudSync)
    sync.account, sync.drive, sync.pcs, sync._my_file_id = acc, cloud.Drive(acc), {}, None
    sync.sampler = None
    current = {}
    monkeypatch.setattr(cloud, "machine_id", lambda: current["mid"])
    monkeypatch.setattr(cloud, "my_payload", lambda s: payload(current["mid"], current["name"],
                                                               current["kwh"]))
    for mid, name, kwh in (("aaa", "Home-PC", 2.0), ("bbb", "Office-PC", 5.0)):
        current.update(mid=mid, name=name, kwh=kwh)
        sync.sync_once()
    assert set(sync.pcs) == {"aaa"}  # B sees A (not itself)
    assert sync.pcs["aaa"]["name"] == "Home-PC"
    current.update(mid="aaa", name="Home-PC", kwh=2.5)
    sync.sync_once()  # A updates its file in place and sees B
    assert set(sync.pcs) == {"bbb"} and len(google.files) == 2

    # token refresh after expiry
    acc._access = ("expired", 0)
    assert acc.access_token().startswith("access-")

    # sign out + remove this PC's data
    sync.delete_mine()
    assert [f["name"] for f in google.files.values()] == ["pc-bbb.json"]
    acc.sign_out()
    assert not acc.signed_in and not cloud.TOKEN_FILE.exists() and google.revoked


def test_cancelled_sign_in(google, monkeypatch):
    def deny(url):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        back = q["redirect_uri"][0] + "?" + urllib.parse.urlencode(
            {"error": "access_denied", "state": q["state"][0]})
        threading.Thread(target=lambda: urllib.request.urlopen(back, timeout=5).read(),
                         daemon=True).start()
    monkeypatch.setattr(cloud.webbrowser, "open", deny)
    acc = cloud.Account()
    acc._login("test-client", "test-secret")
    assert acc.login_state == "error" and "cancelled" in acc.login_error
    assert not acc.signed_in


def test_tests_use_isolated_data_dir():
    assert "kilowatcher-test-" in str(config.DATA_DIR)


def test_machine_id_survives_reinstall(monkeypatch):
    from kilowatcher import cloud, config
    monkeypatch.setattr(cloud, "_windows_install_id", lambda: "1234-abcd")
    config.save({"machine_id": "oldrandom", "retired_machine_ids": []})
    mid = cloud.machine_id()
    assert mid == cloud.stable_id() and len(mid) == 32 and "1234" not in mid
    assert config.load()["retired_machine_ids"] == ["oldrandom"]  # its Drive file gets removed
    config.save({"machine_id": "", "retired_machine_ids": []})      # "reinstall": settings gone
    assert cloud.machine_id() == mid                                 # same PC, same id


def test_forget_refuses_own_and_bad_ids(monkeypatch):
    from kilowatcher import cloud
    monkeypatch.setattr(cloud, "_windows_install_id", lambda: "1234-abcd")
    s = cloud.CloudSync.__new__(cloud.CloudSync)
    s.pcs = {}
    assert not s.forget(cloud.machine_id())
    assert not s.forget("../etc")


def test_leftover_copy_of_this_pc():
    from kilowatcher.cloud import is_leftover_of
    me = {"id_kind": "stable", "name": "R4NG3", "gpu": "RTX 4060 Laptop GPU"}
    old = {"name": "r4ng3", "gpu": "RTX 4060 Laptop GPU", "updated": 1000}
    assert is_leftover_of(old, me, now=1000 + 11 * 60)
    assert not is_leftover_of(old, me, now=1000 + 5 * 60)                 # still updating
    assert not is_leftover_of({**old, "id_kind": "stable"}, me, now=99999)  # a real PC
    assert not is_leftover_of({**old, "name": "TZ_SERVER"}, me, now=99999)
    assert not is_leftover_of({**old, "gpu": "RTX 5090"}, me, now=99999)
    assert not is_leftover_of(old, {**me, "id_kind": "random"}, now=99999)
