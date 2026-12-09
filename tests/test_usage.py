import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from kilowatcher import config, updater, usage


class Counter:
    """Fake install counter that records what the app sends."""

    def __init__(self):
        self.got = []
        me = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                me.got.append((self.path, dict(self.headers), json.loads(self.rfile.read(n))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture
def counter(monkeypatch):
    c = Counter()
    monkeypatch.setattr(usage, "stats_url", lambda: c.url)
    config.save({"usage_count": None, "install_id": "", "usage_last_day": ""})
    yield c
    c.srv.shutdown()


def test_nothing_sent_before_the_user_answers(counter):
    assert config.load()["usage_count"] is None
    assert usage.ping("2026-12-09") is False
    assert counter.got == [] and config.load()["install_id"] == ""


def test_nothing_sent_after_no(counter):
    usage.set_choice(False)
    assert usage.ping("2026-12-09") is False and counter.got == []


def test_yes_sends_only_id_version_channel_once_a_day(counter):
    usage.set_choice(True)
    assert usage.ping("2026-12-09") is True
    assert usage.ping("2026-12-09") is False  # once a day
    assert usage.ping("2026-12-10") is True
    assert len(counter.got) == 2
    path, headers, body = counter.got[0]
    assert path == "/ping"
    assert set(body) == {"id", "version", "channel"}
    assert re.fullmatch(r"[0-9a-f]{32}", body["id"])
    assert body["version"] == usage.__version__ and body["channel"] in {"exe", "store", "source"}
    assert counter.got[1][2]["id"] == body["id"]  # same random id every day
    assert headers.get("User-Agent") == "Kilowatcher"


def test_id_is_random_and_not_the_machine_id(counter):
    config.save({"machine_id": "abc123"})
    usage.set_choice(True)
    iid = usage.install_id()
    assert iid != config.load()["machine_id"]
    usage.set_choice(False)  # no deletes it
    assert config.load()["install_id"] == ""
    usage.set_choice(True)
    assert usage.install_id() != iid  # a new one after saying yes again


def test_offline_is_retried_later(monkeypatch):
    config.save({"usage_count": True, "usage_last_day": ""})
    monkeypatch.setattr(usage, "stats_url", lambda: "http://127.0.0.1:9")  # nothing listens
    assert usage.ping("2026-12-09", timeout=2) is False
    assert config.load()["usage_last_day"] == ""


def test_no_stats_url_means_nothing_is_sent(monkeypatch):
    config.save({"usage_count": True})
    monkeypatch.setattr(updater, "release_info", lambda: {"github_repo": "a/b"})
    assert usage.stats_url() is None and usage.due("2026-12-09") is False


@pytest.mark.parametrize("url,ok", [
    ("https://kilowatcher-stats.example.workers.dev", True),
    ("https://stats.example.com/", True),
    ("http://insecure.example.com", False),
    ("javascript:alert(1)", False),
    ("", False),
])
def test_stats_url_must_be_https(monkeypatch, url, ok):
    monkeypatch.setattr(updater, "release_info", lambda: {"stats_url": url})
    assert (usage.stats_url() is not None) == ok


def test_settings_page_cannot_switch_the_count_on(counter):
    """Only the explicit yes/no endpoint changes it, never a general settings save."""
    from kilowatcher import server
    import urllib.request
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(sampler=None, ctx={}))
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    old_port = config.PORT
    try:
        # the handler checks the Host header against config.PORT
        config.PORT = port
        httpd.RequestHandlerClass = server.make_handler(sampler=None, ctx={})

        def post(path, body):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}",
                                         data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as r:
                return json.loads(r.read())

        post("/api/settings", {"usage_count": True, "install_id": "f" * 32})
        assert config.load()["usage_count"] is None and config.load()["install_id"] == ""
        assert post("/api/usage", {"on": True})["settings"]["usage_count"] is True
        assert post("/api/usage", {"on": False})["settings"]["install_id"] == ""
    finally:
        config.PORT = old_port
        httpd.shutdown()
