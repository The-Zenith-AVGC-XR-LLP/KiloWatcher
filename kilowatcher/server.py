"""Local web UI + JSON API on 127.0.0.1 only."""
from __future__ import annotations

import copy
import datetime as dt
import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from . import (__version__, accounts, autostart, config, db, detect, icons, installer, lan, report,
               tariffs, tokens, usage, world)

log = logging.getLogger("kilowatcher.server")
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/logo.png": ("logo.png", "image/png"),
    "/zenith-logo.png": ("zenith-logo.png", "image/png"),
    "/favicon.ico": ("logo.ico", "image/x-icon"),
}

LINKS = {"github": "https://github.com/The-Zenith-AVGC-XR-LLP/KiloWatcher",
         "donate": "https://paypal.me/raj1920",
         "site": "https://kilowatcher.thezenithstudio.com/",
         "privacy": "https://kilowatcher.thezenithstudio.com/privacy.html",
         "startup": "ms-settings:startupapps"}


def make_handler(sampler, on_show=None, ctx=None):
    ctx = ctx or {}
    allowed_hosts = {f"127.0.0.1:{config.PORT}", f"localhost:{config.PORT}"}

    class H(BaseHTTPRequestHandler):
        server_version = "Kilowatcher"

        def log_message(self, *a):  # quiet
            pass

        def _send(self, code, body: bytes, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, default=str).encode())

        def _host_ok(self) -> bool:  # blocks DNS-rebinding
            return self.headers.get("Host", "") in allowed_hosts

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            u = urlparse(self.path)
            q = parse_qs(u.query)
            try:
                if u.path.startswith("/flags/"):
                    code = u.path[7:].removesuffix(".svg").lower()
                    f = config.resource_dir() / "static" / "flags" / f"{code}.svg"
                    if code.isalpha() and len(code) == 2 and f.exists():
                        return self._send(200, f.read_bytes(), "image/svg+xml")
                    return self._send(404, b"not found", "text/plain")
                if u.path == "/api/world":
                    s = config.load()
                    return self._json({"countries": world.countries(),
                                       "windows_country": config.windows_country(),
                                       "country": s.get("country"), "region": s.get("region"),
                                       "provider": s.get("provider")})
                if u.path.startswith("/api/world/"):
                    try:
                        return self._json(world.country_detail(u.path[11:]))
                    except KeyError:
                        return self._json({"error": "unknown country"}, 404)
                if u.path in STATIC:
                    name, ctype = STATIC[u.path]
                    return self._send(200, (config.resource_dir() / "static" / name)
                                      .read_bytes(), ctype)
                if u.path == "/api/overview":
                    return self._json(report.overview(sampler))
                if u.path == "/api/live":
                    icons.ensure([icons.exe_of(a[0]) for a in (sampler.current.get("apps") or [])])
                    return self._json({"now": sampler.current, "series": list(sampler.live)})
                if u.path.startswith("/icon/"):  # /icon/<exe>.png, cached app icons only
                    f = icons.icon_file(unquote(u.path[6:]).removesuffix(".png"))
                    if f:
                        return self._send(200, f.read_bytes(), "image/png")
                    return self._send(404, b"not found", "text/plain")
                if u.path == "/api/apps":
                    r = report.apps(sampler, q.get("period", ["today"])[0])
                    icons.ensure([icons.exe_of(x["app"]) for x in r["rows"]])
                    return self._json(r)
                if u.path == "/api/settings":
                    return self._json({"settings": config.load(), "version": __version__,
                                       "presets": {k: v["name"] for k, v in
                                                   tariffs.PRESETS.items()},
                                       "data_dir": str(config.DATA_DIR),
                                       "autostart": autostart.is_installed(),
                                       "installed": installer.running_installed(),
                                       "portable": installer.is_portable(),
                                       "store": config.is_store(),
                                       "usage_available": usage.stats_url() is not None})
                if u.path == "/api/pcs":
                    return self._json(lan.pcs_overview(sampler, ctx["poller"], ctx.get("cloud")))
                if u.path == "/api/cloud":
                    return self._json(ctx["cloud"].status())
                if u.path == "/api/lan":
                    return self._json(ctx["share"].status())
                if u.path == "/api/update":
                    return self._json(ctx["updater"].status())
                if u.path == "/api/tokens":
                    return self._json(tokens.summary(q.get("month", [None])[0]))
                if u.path == "/api/ai":
                    return self._json(accounts.overview(int(q.get("days", ["7"])[0])))
                return self._send(404, b"not found", "text/plain")
            except Exception as e:  # noqa: BLE001
                log.exception("GET %s", u.path)
                return self._json({"error": str(e)}, 500)

        def do_POST(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            origin = self.headers.get("Origin")
            if origin and origin.split("//")[-1] not in allowed_hosts:
                return self._send(403, b"bad origin", "text/plain")
            if "application/json" not in self.headers.get("Content-Type", ""):
                return self._send(415, b"json only", "text/plain")
            try:
                n = min(int(self.headers.get("Content-Length", 0)), 1_000_000)
                body = json.loads(self.rfile.read(n) or b"{}")
                p = urlparse(self.path).path
                if p == "/api/open":  # fixed links only, never a URL from the page
                    url = LINKS.get(str(body.get("link")))
                    if not url:
                        return self._json({"error": "unknown link"}, 400)
                    import webbrowser
                    if url.startswith("ms-settings:"):
                        import os
                        os.startfile(url)  # noqa: S606 (fixed Windows Settings page)
                    else:
                        webbrowser.open(url)
                    return self._json({"ok": True})
                if p == "/api/settings":
                    body.pop("lan_token", None)  # only changed via regenerate
                    body.pop("remotes", None)    # only changed via add/remove
                    for k in ("machine_id", "retired_machine_ids", "google_client_id",
                              "google_client_secret", "power_detected", "ai_sync",
                              "usage_count", "install_id", "usage_last_day"):
                        body.pop(k, None)
                    out = config.save(body)
                    if "share" in ctx:
                        ctx["share"].apply()
                    if "cloud" in ctx:
                        ctx["cloud"].poke()
                    return self._json({"settings": out})
                if p == "/api/cloud/login":
                    ctx["cloud"].account.start_login()
                    return self._json(ctx["cloud"].status())
                if p == "/api/cloud/sync":
                    ctx["cloud"].poke()
                    return self._json({"ok": True})
                if p == "/api/cloud/forget":
                    ok = ctx["cloud"].forget(str(body.get("machine_id", "")))
                    return self._json({"ok": ok})
                if p == "/api/cloud/logout":
                    if body.get("delete_this_pc"):
                        try:
                            ctx["cloud"].delete_mine()
                        except Exception as e:  # noqa: BLE001
                            log.warning("delete from Drive failed: %s", e)
                    ctx["cloud"].account.sign_out()
                    ctx["cloud"].pcs = {}
                    return self._json(ctx["cloud"].status())
                if p == "/api/power/detect":  # switch the power model to automatic and detect now
                    config.save({"power_auto": True})
                    est = detect.apply()
                    return self._json({"ok": bool(est), "settings": config.load(),
                                       "error": None if est else "Couldn't read the hardware details."})
                if p == "/api/update/check":
                    threading.Thread(target=ctx["updater"].check, daemon=True).start()
                    return self._json({"ok": True})
                if p == "/api/usage":  # the user's yes/no to the anonymous install count
                    out = usage.set_choice(bool(body.get("on")))
                    if out.get("usage_count") and "usage" in ctx:
                        ctx["usage"].poke()
                    return self._json({"settings": out})
                if p == "/api/update/install":
                    threading.Thread(target=ctx["updater"].install, daemon=True).start()
                    return self._json({"ok": True})
                if p == "/api/lan/token":
                    config.save({"lan_token": lan.new_token()})
                    return self._json(ctx["share"].status())
                if p == "/api/lan/discover":
                    port = int(body.get("port") or config.load()["lan_port"])
                    return self._json({"found": lan.discover(port)})
                if p == "/api/pcs/add":
                    host = str(body.get("host", "")).strip()
                    port = int(body.get("port") or 8788)
                    token = str(body.get("token", "")).strip()
                    try:
                        d = lan.fetch(host, port, token)
                    except Exception as e:  # noqa: BLE001
                        if getattr(e, "code", None) == 401:
                            e = "wrong pairing token"
                        return self._json({"error": f"Could not reach {host}:{port} – {e}"}, 400)
                    name = str(body.get("name") or d.get("name") or host)[:64]
                    rem = [r for r in config.load().get("remotes", [])
                           if not (r["host"] == host and int(r["port"]) == port)]
                    rem.append({"name": name, "host": host, "port": port, "token": token})
                    config.save({"remotes": rem})
                    ctx["poller"].poke()
                    return self._json({"ok": True, "name": name})
                if p == "/api/pcs/remove":
                    host, port = str(body.get("host")), int(body.get("port") or 0)
                    rem = [r for r in config.load().get("remotes", [])
                           if not (r["host"] == host and int(r["port"]) == port)]
                    config.save({"remotes": rem})
                    ctx["poller"].poke()
                    return self._json({"ok": True})
                if p == "/api/tariff/choose":
                    cc = str(body.get("country", "")).upper()
                    if cc not in world.COUNTRIES:
                        return self._json({"error": "unknown country"}, 400)
                    rg, pv = str(body.get("region") or ""), str(body.get("provider") or "")
                    if body.get("bill"):
                        b = body["bill"]
                        try:
                            t = world.tariff_from_bill(cc, float(b.get("amount") or 0),
                                                       float(b.get("kwh") or 0),
                                                       float(b.get("fixed") or 0))
                        except ValueError as e:
                            return self._json({"error": str(e)}, 400)
                        key = "BILL"
                    else:
                        t, key = world.build_tariff(cc, rg, pv)
                    return self._json({"settings": config.save({
                        "country": cc, "region": rg, "provider": pv, "tariff_preset": key,
                        "tariff": t, "tariff_confirmed": True})})
                if p == "/api/tariff/preset":
                    key = body.get("key")
                    if key not in tariffs.PRESETS:
                        return self._json({"error": "unknown preset"}, 400)
                    return self._json({"settings": config.save({
                        "tariff_preset": key, "tariff": copy.deepcopy(tariffs.PRESETS[key])})})
                if p == "/api/autostart":
                    if config.is_store():  # Windows manages the Store app's startup task
                        return self._json({"autostart": None, "store": True})
                    if body.get("on"):
                        autostart.install()
                    else:
                        autostart.uninstall()
                    return self._json({"autostart": autostart.is_installed()})
                if p == "/api/quit":
                    if ctx.get("quit"):
                        threading.Timer(0.3, ctx["quit"]).start()
                    return self._json({"ok": True})
                if p == "/api/show":
                    if on_show:
                        on_show()
                    return self._json({"ok": True})
                if p == "/api/tokens/scan":
                    threading.Thread(target=tokens.scan, daemon=True).start()
                    return self._json({"ok": True})
                if p == "/api/ai/rename":
                    accounts.rename(str(body.get("account")), str(body.get("name") or ""))
                    return self._json({"ok": True})
                if p == "/api/ai/assign":
                    accounts.assign(str(body.get("chat")), body.get("account") or None)
                    return self._json({"ok": True})
                if p == "/api/ai/sync":  # share token totals with the user's other PCs
                    out = config.save({"ai_sync": bool(body.get("on"))})
                    if "cloud" in ctx:
                        ctx["cloud"].poke()  # off: the next upload no longer contains them
                    return self._json({"settings": out})
                if p == "/api/ai/export":
                    path = accounts.export_csv(str(body.get("first")), str(body.get("last")))
                    return self._json({"ok": True, "path": str(path)})
                if p == "/api/manual":
                    day = str(body.get("day") or dt.date.today().isoformat())[:10]
                    db.execute("INSERT INTO manual_ai(day,agent,note,cost_usd) VALUES(?,?,?,?)",
                               (day, str(body.get("agent", ""))[:80],
                                str(body.get("note", ""))[:200], float(body.get("cost_usd", 0))))
                    return self._json({"ok": True})
                if p == "/api/manual/delete":
                    db.execute("DELETE FROM manual_ai WHERE id=?", (int(body["id"]),))
                    return self._json({"ok": True})
                return self._send(404, b"not found", "text/plain")
            except Exception as e:  # noqa: BLE001
                log.exception("POST")
                return self._json({"error": str(e)}, 400)

    return H


def serve(sampler, on_show=None, ctx=None) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((config.HOST, config.PORT), make_handler(sampler, on_show, ctx))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, name="http", daemon=True).start()
    return httpd
