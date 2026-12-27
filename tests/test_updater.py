import base64
import hashlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from kilowatcher import updater


def keypair():
    k = Ed25519PrivateKey.generate()
    pub = k.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return k, pub


def release(k, version="9.9.9", exe=b"MZ new build", tamper_exe=False, asset=None):
    m = {"app": "kilowatcher", "version": version, "tag": f"v{version}",
         "sha256": hashlib.sha256(exe).hexdigest(), "size": len(exe), "notes": "faster"}
    if asset:
        m["asset"] = asset
    raw = json.dumps(m).encode()
    return {"/latest/download/latest.json": raw,
            "/latest/download/latest.json.sig": base64.b64encode(k.sign(raw)),
            f"/download/v{version}/{asset or 'Kilowatcher.exe'}":
                exe + (b"!" if tamper_exe else b"")}


class Feed:
    def __init__(self, files):
        self.files = files
        feed = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = feed.files.get(self.path)
                self.send_response(200 if body is not None else 404)
                self.end_headers()
                if body is not None:
                    self.wfile.write(body)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture
def setup(monkeypatch, tmp_path):
    k, pub = keypair()
    fake_exe = tmp_path / "app" / "Kilowatcher.exe"
    fake_exe.parent.mkdir()
    fake_exe.write_bytes(b"MZ old build")
    monkeypatch.setattr(updater, "public_key", lambda: pub)
    monkeypatch.setattr(updater, "exe_path", lambda: fake_exe)
    monkeypatch.setattr(updater.Updater, "_loop", lambda self: None)  # no background thread
    monkeypatch.setattr(updater.config, "load", lambda: {"auto_update": False})

    def make(files):
        feed = Feed(files)
        monkeypatch.setattr(updater, "base_url", lambda: feed.url)
        return updater.Updater()
    return k, fake_exe, make


def test_version_compare():
    p = updater.parse_version
    assert p("v1.10.0") > p("1.9.9") > p("1.0.0") and p("1.0.0") == p("1.0.0-beta")


def test_good_update_downloads_and_installs(setup, monkeypatch):
    k, exe, make = setup
    u = make(release(k))
    u.check()
    assert u.state == "ready" and u.latest["version"] == "9.9.9"
    spawned = []
    monkeypatch.setattr(updater.subprocess, "Popen", lambda args, **kw: spawned.append(args))
    restarted = []
    u.on_restart = lambda: restarted.append(True)
    assert u.install()
    assert exe.read_bytes() == b"MZ new build"
    assert exe.with_name("Kilowatcher.old.exe").read_bytes() == b"MZ old build"
    assert "--wait-for-pid" in spawned[0] and restarted


def test_tampered_manifest_rejected(setup):
    k, exe, make = setup
    files = release(k)
    files["/latest/download/latest.json"] = files["/latest/download/latest.json"].replace(
        b"faster", b"evil!!")
    u = make(files)
    u.check()
    assert u.state == "error" and "signature" in u.error
    assert exe.read_bytes() == b"MZ old build"


def test_swapped_exe_rejected(setup):
    k, exe, make = setup
    u = make(release(k, tamper_exe=True))
    u.check()
    assert u.state == "error" and ("size" in u.error or "larger" in u.error)
    assert exe.read_bytes() == b"MZ old build"


def test_same_size_swapped_exe_rejected(setup):
    k, exe, make = setup
    files = release(k)
    files["/download/v9.9.9/Kilowatcher.exe"] = b"MZ bad build"  # same length, other bytes
    u = make(files)
    u.check()
    assert u.state == "error" and "checksum" in u.error
    assert exe.read_bytes() == b"MZ old build"


def test_wrong_key_rejected(setup):
    _, exe, make = setup
    other, _ = keypair()
    u = make(release(other))
    u.check()
    assert u.state == "error" and "signature" in u.error


def test_same_version_is_up_to_date(setup):
    k, exe, make = setup
    u = make(release(k, version=updater.__version__))
    u.check()
    assert u.state == "uptodate"


def test_no_release_yet(setup):
    _, exe, make = setup
    u = make({})
    u.check()
    assert u.state == "error" and "No release" in u.error


def test_updater_uses_its_own_release_file(setup):
    """Updates fetch Kilowatcher-update.exe, so Kilowatcher.exe's count is people only."""
    k, exe, make = setup
    files = release(k, asset="Kilowatcher-update.exe")
    assert "/download/v9.9.9/Kilowatcher.exe" not in files
    u = make(files)
    u.check()
    assert u.state == "ready"


def test_unexpected_release_file_rejected(setup):
    k, exe, make = setup
    for bad in ("../evil.exe", "other.exe", "Kilowatcher.exe/../x.exe", "Kilowatcher.msi"):
        u = make(release(k, asset=bad))
        u.check()
        assert u.state == "error" and "unexpected" in u.error, bad
    assert exe.read_bytes() == b"MZ old build"


def test_release_tool_writes_both_files(tmp_path, monkeypatch):
    import importlib.util
    import sys
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "release_tool", Path(__file__).resolve().parent.parent / "tools" / "release.py")
    rel = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rel)
    k, pub = keypair()
    key = tmp_path / "key.pem"
    key.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))
    monkeypatch.setattr(rel, "KEY_FILE", key)
    exe = tmp_path / "Kilowatcher.exe"
    exe.write_bytes(b"MZ build")
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["release.py", "sign", "--exe", str(exe), "--version",
                                      "9.9.9", "--out", str(out)])
    rel.main()
    assert (out / "Kilowatcher.exe").read_bytes() == (out / "Kilowatcher-update.exe").read_bytes()
    m = updater.verify_manifest((out / "latest.json").read_bytes(),
                                (out / "latest.json.sig").read_bytes(), pub)
    assert m["asset"] == "Kilowatcher-update.exe"


def test_clicks_during_a_check_do_not_queue_more(setup, monkeypatch):
    _, _, make = setup
    u = make({})
    calls = []

    def slow(*a, **kw):
        calls.append(1)
        u.check()  # a second click while the first check runs: returns at once
        raise OSError("offline")
    monkeypatch.setattr(updater, "_get", slow)
    u.check()
    assert len(calls) == 1 and u.state == "error"
    u.check()  # and checking works again afterwards
    assert len(calls) == 2
