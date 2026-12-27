"""LAN multi-PC monitoring.

Every PC runs Kilowatcher. A PC with "Share this PC" on serves a small READ-ONLY JSON
summary on the LAN (TCP lan_port) to callers that send its pairing token, and answers
UDP discovery broadcasts on the same port number with only its name and port.

Safety:
  * off by default; nothing is listening on the LAN until the user turns sharing on
  * only private / link-local / loopback client addresses are answered
  * every summary request needs the token (constant-time compare)
  * read-only: there is no LAN endpoint that changes anything
  * no internet traffic at all; LAN only
"""
from __future__ import annotations

import datetime as dt
import hmac
import ipaddress
import json
import logging
import secrets
import socket
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, accounts, config, db, report, tariffs, world

log = logging.getLogger("kilowatcher.lan")
DISCOVER_MSG = b"KILOWATCHER_DISCOVER_V1"
API_PATH = "/lan/v1/summary"

def new_token() -> str:
    return secrets.token_urlsafe(12)


def _private(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
        if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
            a = a.ipv4_mapped
        return a.is_private or a.is_loopback or a.is_link_local
    except ValueError:
        return False


def local_ips() -> list[str]:
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:  # the address used for the default route
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # no packet is sent for UDP connect
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(i for i in ips if not i.startswith("127.") and _private(i))


def local_summary(sampler) -> dict:
    """What this PC shares (and what the PCs tab shows for 'This PC')."""
    s = config.load()
    ov = report.overview(sampler)
    apps = report.apps(sampler, "today")["rows"][:5]
    now = ov.get("now") or {}
    return {
        "app": "kilowatcher", "version": __version__, "name": s["pc_name"],
        "machine_id": s.get("machine_id") or None,
        "ts": time.time(),
        "now": {k: now.get(k) for k in ("total_w", "gpu_w", "cpu_w", "base_w")},
        "gpu": ", ".join(now.get("gpu_names") or []) or None,
        "cpu_source": now.get("cpu_source"),
        "today": ov["today"], "month": ov["month"], "projection": ov["projection"],
        "currency": ov["currency"], "symbol": ov["symbol"],
        "top_apps": [{"app": a["app"], "kwh": a["kwh"]} for a in apps],
    }


# ---------------------------------------------------------------- sharing side
class _ShareHandler(BaseHTTPRequestHandler):
    server_version = "Kilowatcher-LAN"
    sampler = None

    def log_message(self, *a):
        pass

    def _send(self, code: int, obj) -> None:
        body = json.dumps(obj, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not _private(self.client_address[0]):
            return self._send(403, {"error": "LAN only"})
        if self.path.split("?")[0] != API_PATH:
            return self._send(404, {"error": "not found"})
        token = config.load().get("lan_token") or ""
        given = self.headers.get("X-Kilowatcher-Token", "")
        if not token or not hmac.compare_digest(given.encode(), token.encode()):
            time.sleep(0.5)  # slow down guessing
            return self._send(401, {"error": "bad token"})
        try:
            return self._send(200, {**local_summary(self.sampler),
                                    "ai": accounts.share_payload()})
        except Exception as e:  # noqa: BLE001
            log.exception("summary failed")
            return self._send(500, {"error": str(e)})

    def do_POST(self):  # read-only service
        self._send(405, {"error": "read-only"})


class ShareService:
    """Starts/stops the LAN listener and discovery responder to match settings."""

    def __init__(self, sampler):
        self.sampler = sampler
        self.httpd: ThreadingHTTPServer | None = None
        self.udp: socket.socket | None = None
        self.key = None
        self.error: str | None = None
        self._lock = threading.Lock()

    def apply(self) -> None:
        s = config.load()
        if s.get("lan_share_enabled") and not s.get("lan_token"):
            s = config.save({"lan_token": new_token()})
        want = (s["lan_bind_host"], int(s["lan_port"])) if s.get("lan_share_enabled") else None
        with self._lock:
            if want == self.key:
                return
            self._stop()
            self.key = want
            self.error = None
            if want:
                try:
                    self._start(*want)
                    log.info("LAN sharing on %s:%s", *want)
                except OSError as e:
                    self.error = f"Could not listen on port {want[1]}: {e}"
                    log.warning(self.error)
                    self._stop()

    def _start(self, host: str, port: int) -> None:
        handler = type("H", (_ShareHandler,), {"sampler": self.sampler})
        self.httpd = ThreadingHTTPServer((host, port), handler)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, name="lan-http", daemon=True).start()
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        u.bind((host, port))
        self.udp = u
        threading.Thread(target=self._udp_loop, args=(u, port), name="lan-udp",
                         daemon=True).start()

    def _udp_loop(self, u: socket.socket, port: int) -> None:
        while self.udp is u:
            try:
                data, addr = u.recvfrom(256)
            except OSError:
                return
            if data.strip() == DISCOVER_MSG and _private(addr[0]):
                reply = json.dumps({"app": "kilowatcher", "name": config.load()["pc_name"],
                                    "port": port, "version": __version__}).encode()
                try:
                    u.sendto(reply, addr)
                except OSError:
                    pass

    def _stop(self) -> None:
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
        if self.udp:
            u, self.udp = self.udp, None
            u.close()
        self.key = None

    def status(self) -> dict:
        s = config.load()
        return {"enabled": bool(s.get("lan_share_enabled")), "listening": self.httpd is not None,
                "port": s["lan_port"], "token": s.get("lan_token"), "ips": local_ips(),
                "name": s["pc_name"], "error": self.error}

    def stop(self) -> None:
        with self._lock:
            self._stop()


def discover(port: int = 8788, timeout: float = 1.5) -> list[dict]:
    """Broadcast on the LAN and collect replies from sharing Kilowatchers."""
    found: dict[str, dict] = {}
    u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    u.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    u.settimeout(0.3)
    targets = {"255.255.255.255", "127.0.0.1"}
    for ip in local_ips():  # directed /24 broadcasts work through more routers
        targets.add(".".join(ip.split(".")[:3]) + ".255")
    for t in targets:
        try:
            u.sendto(DISCOVER_MSG, (t, port))
        except OSError:
            pass
    end = time.time() + timeout
    while time.time() < end:
        try:
            data, addr = u.recvfrom(1024)
        except socket.timeout:
            continue
        except OSError:
            break
        try:
            d = json.loads(data)
            if d.get("app") == "kilowatcher" and _private(addr[0]):
                found[f"{addr[0]}:{d.get('port', port)}"] = {
                    "host": addr[0], "port": int(d.get("port", port)),
                    "name": str(d.get("name", addr[0]))[:64], "version": d.get("version")}
        except ValueError:
            pass
    u.close()
    return list(found.values())


# ---------------------------------------------------------------- monitoring side
def fetch(host: str, port: int, token: str, timeout: float = 3.0) -> dict:
    if not _private(host) and not host.endswith(".local"):
        try:
            host_ip = socket.gethostbyname(host)
        except OSError as e:
            raise ValueError(f"cannot resolve {host}") from e
        if not _private(host_ip):
            raise ValueError("only LAN addresses are allowed")
    req = urllib.request.Request(f"http://{host}:{int(port)}{API_PATH}",
                                 headers={"X-Kilowatcher-Token": token})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (LAN only)
        d = json.loads(r.read(4_000_000))
    if d.get("app") != "kilowatcher":
        raise ValueError("not a Kilowatcher")
    return d


class RemotePoller:
    def __init__(self, every_s: int = 10):
        self.every_s = every_s
        self.cache: dict[str, dict] = {}  # "host:port" -> {"data", "ok", "error", "seen"}
        self._stop = threading.Event()
        self._wake = threading.Event()
        threading.Thread(target=self._loop, name="lan-poll", daemon=True).start()

    def poke(self):
        self._wake.set()

    def _loop(self):
        while not self._stop.is_set():
            remotes = config.load().get("remotes") or []
            keys = set()
            for r in remotes:
                key = f'{r["host"]}:{r["port"]}'
                keys.add(key)
                entry = self.cache.setdefault(key, {"ok": False, "data": None, "seen": None})
                try:
                    d = fetch(r["host"], r["port"], r.get("token", ""))
                    accounts.store_remote(d.get("machine_id"), r.get("name") or d["name"],
                                          d.pop("ai", None))
                    entry.update(ok=True, data=d, error=None, seen=time.time())
                    db.execute(
                        "INSERT INTO remote_daily(day,pc,kwh,cost,currency) VALUES(?,?,?,?,?) "
                        "ON CONFLICT(day,pc) DO UPDATE SET kwh=MAX(kwh,excluded.kwh), "
                        "cost=MAX(cost,excluded.cost), currency=excluded.currency",
                        (dt.date.today().isoformat(), r.get("name") or d["name"],
                         d["today"]["kwh"], d["today"]["cost"], d.get("currency")))
                except Exception as e:  # noqa: BLE001
                    msg = getattr(e, "reason", None) or str(e)
                    if getattr(e, "code", None) == 401:
                        msg = "wrong pairing token"
                    entry.update(ok=False, error=str(msg))
            for k in list(self.cache):
                if k not in keys:
                    self.cache.pop(k, None)
            self._wake.wait(self.every_s)
            self._wake.clear()

    def stop(self):
        self._stop.set()
        self._wake.set()


def pcs_overview(sampler, poller: RemotePoller, cloud=None) -> dict:
    s = config.load()
    me = local_summary(sampler)
    my_sym = s["tariff"].get("symbol")
    rows = [{"key": "local", "name": me["name"] + " (this PC)", "ok": True, "local": True,
             "via": "this", "data": me}]
    lan_ids = set()
    for r in s.get("remotes") or []:
        key = f'{r["host"]}:{r["port"]}'
        c = poller.cache.get(key, {})
        d = c.get("data")
        if d and d.get("machine_id"):
            lan_ids.add(d["machine_id"])
        rows.append({"key": key, "name": r.get("name") or (d or {}).get("name") or key,
                     "host": r["host"], "port": r["port"], "ok": c.get("ok", False),
                     "via": "lan", "error": c.get("error"), "seen": c.get("seen"), "data": d})
    if cloud is not None:
        for mid, d in sorted(cloud.pcs.items(), key=lambda kv: kv[1].get("name", "")):
            if mid in lan_ids:
                continue  # already shown live over the LAN
            age = time.time() - float(d.get("updated") or 0)
            rows.append({"key": "cloud:" + mid, "mid": mid, "name": d.get("name") or mid[:8],
                         "via": "cloud",
                         # it syncs every 5 min: two missed syncs and it's no longer "online"
                         "ok": age < 11 * 60, "seen": d.get("updated"),
                         "error": None if age < 45 * 60 else "not synced recently",
                         "data": d})

    # same meter: this PC + LAN PCs, billed together on this PC's tariff
    meter = [r["data"] for r in rows if r["via"] in ("this", "lan") and r["ok"] and r["data"]]
    away = [r["data"] for r in rows if r["via"] == "cloud" and r["data"]]
    m_month = sum(d["month"]["kwh"] for d in meter)
    m_proj = sum(d["projection"]["kwh"] for d in meter)
    same_cur = [d for d in away if d.get("symbol") == my_sym]
    other_cur = [d for d in away if d.get("symbol") != my_sym]
    month_cost = tariffs.pc_month_cost(m_month, s) + sum(d["month"]["cost"] for d in same_cur)
    proj_cost = tariffs.pc_month_cost(m_proj, s) + sum(d["projection"]["cost"] for d in same_cur)
    every = meter + away
    my_g = world.co2_intensity(s)[0]
    live = [d for d in every if d in meter or (time.time() - float(d.get("updated") or 0)) < 11 * 60]
    combined = {
        "now_w": round(sum((d["now"].get("total_w") or 0) for d in live), 1),
        "now_gpu_w": round(sum((d["now"].get("gpu_w") or 0) for d in live), 1),
        "now_cpu_w": round(sum((d["now"].get("cpu_w") or 0) for d in live), 1),
        "now_base_w": round(sum((d["now"].get("base_w") or 0) for d in live), 1),
        "today_cost": round(sum(d["today"].get("cost") or 0 for d in meter + same_cur), 2),
        "today_co2_kg": round(sum(d["today"].get("co2_kg", d["today"]["kwh"] * my_g / 1000)
                                  for d in every), 3),
        "today_kwh": round(sum(d["today"]["kwh"] for d in every), 3),
        "month_kwh": round(sum(d["month"]["kwh"] for d in every), 3),
        "proj_kwh": round(sum(d["projection"]["kwh"] for d in every), 1),
        "month_cost": round(month_cost, 2), "proj_cost": round(proj_cost, 2),
        # each PC uses its own grid figure; older versions send no co2_kg, use ours
        "month_co2_kg": round(sum(d["month"].get("co2_kg", d["month"]["kwh"] * my_g / 1000)
                                  for d in every), 2),
        "symbol": my_sym, "online": sum(1 for r in rows if r["ok"]), "total": len(rows),
        "other_currency": [{"name": d.get("name"), "symbol": d.get("symbol"),
                            "month_cost": d["month"]["cost"]} for d in other_cur],
    }
    history = [dict(r) for r in db.query(
        "SELECT day, pc, kwh, cost, currency FROM remote_daily WHERE day >= ? ORDER BY day",
        ((dt.date.today() - dt.timedelta(days=29)).isoformat(),))]
    return {"pcs": rows, "combined": combined, "history": history}
