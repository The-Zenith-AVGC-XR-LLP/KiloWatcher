"""Sign in with Google: sync PCs in different places through the user's own Google Drive.

How it works
  * Each PC uploads one small JSON summary (pc-<machine_id>.json) to the hidden,
    app-private Drive "appDataFolder" of the signed-in Google account, and downloads
    the other PCs' summaries. No Kilowatcher server exists; the user's Drive is the store.
  * Uploaded: PC name, live watts, today / month / projected kWh and cost, tariff name,
    currency, last 60 days of daily kWh and cost, top 5 apps by energy today.
    Only if the user turns it on (AI tokens page): token totals per account hash, see
    accounts.share_payload.
    NOT uploaded: chats, chat titles, project names, settings, file paths, anything else.
  * Scopes: openid, email, drive.appdata (non-sensitive; cannot see the user's own files).
  * OAuth "installed app" flow in the system browser with PKCE and a loopback redirect.
    The refresh token is encrypted with Windows DPAPI (only this Windows user can read it).

The official build ships the developer's OAuth client in kilowatcher/oauth_client.json
(the file Google Cloud Console downloads for a "Desktop app" client). Forks put their own.
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import logging
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from . import __version__, accounts, config, db, report

log = logging.getLogger("kilowatcher.cloud")

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
DRIVE_URL = "https://www.googleapis.com/drive/v3"
UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3"
SCOPES = "openid email https://www.googleapis.com/auth/drive.appdata"
TOKEN_FILE = config.DATA_DIR / "google_token.bin"
FILE_PREFIX = "pc-"
SYNC_EVERY_S = 300


# ------------------------------------------------------------------ helpers
def client() -> tuple[str, str] | None:
    """OAuth client: settings override (forks) or the file bundled with the build."""
    s = config.load()
    if s.get("google_client_id"):
        return s["google_client_id"], s.get("google_client_secret", "")
    f = config.resource_dir() / "oauth_client.json"
    if f.exists():
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            d = d.get("installed") or d.get("web") or d
            return d["client_id"], d.get("client_secret", "")
        except Exception:  # noqa: BLE001
            log.exception("bad oauth_client.json")
    return None


def _windows_install_id() -> str:
    """Windows' MachineGuid: set when Windows is installed, unchanged by reinstalling apps."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography", 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as k:
            return str(winreg.QueryValueEx(k, "MachineGuid")[0]).strip().lower()
    except OSError:
        return ""


def stable_id() -> str:
    """Same id for this PC every time Kilowatcher is (re)installed, so a reinstall doesn't
    appear as a second PC. Only a one-way hash of Windows' install id is used; the id itself
    never leaves the PC. '' if Windows doesn't provide one."""
    guid = _windows_install_id()
    return hashlib.sha256(b"kilowatcher-pc-v1:" + guid.encode()).hexdigest()[:32] if guid else ""


def machine_id() -> str:
    s = config.load()
    want = stable_id() or s.get("machine_id") or uuid.uuid4().hex
    if s.get("machine_id") != want:
        old = s.get("machine_id")
        # the old random id's Drive file is removed at the next sync (see Sync.sync_once)
        retired = list(s.get("retired_machine_ids") or []) + ([old] if old else [])
        s = config.save({"machine_id": want, "retired_machine_ids": retired[-10:]})
    return s["machine_id"]


def _protect(data: bytes) -> bytes:
    import win32crypt
    return win32crypt.CryptProtectData(data, "Kilowatcher Google token", None, None, None, 0)


def _unprotect(blob: bytes) -> bytes:
    import win32crypt
    return win32crypt.CryptUnprotectData(blob, None, None, None, 0)[1]


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _jwt_payload(tok: str) -> dict:
    try:
        part = tok.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except Exception:  # noqa: BLE001
        return {}


def _http(method: str, url: str, data: bytes | None = None, headers: dict | None = None,
          timeout: float = 20) -> bytes:
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (Google APIs only)
            return r.read()
    except urllib.error.HTTPError as e:
        raise GoogleError(e.code, _google_message(e), url) from None


class GoogleError(RuntimeError):
    """A Google API answered with an error; keeps Google's own explanation."""
    def __init__(self, code: int, message: str, url: str):
        self.code = code
        where = "sign-in" if "oauth2" in url else "Google Drive"
        super().__init__(f"{where} error {code}: {message}" if message else
                         f"{where} error {code}")


def _google_message(e: urllib.error.HTTPError) -> str:
    """Google's explanation from an error response (never includes tokens)."""
    try:
        d = json.loads(e.read(4000) or b"{}")
    except Exception:  # noqa: BLE001
        return ""
    err = d.get("error")
    if isinstance(err, dict):  # Drive API style
        return str(err.get("message") or err.get("status") or "")[:300]
    return " – ".join(str(x) for x in (err, d.get("error_description")) if x)[:300]


def _post_form(url: str, fields: dict) -> dict:
    body = urllib.parse.urlencode(fields).encode()
    return json.loads(_http("POST", url, body,
                            {"Content-Type": "application/x-www-form-urlencoded"}))


# ------------------------------------------------------------------ account
class Account:
    def __init__(self):
        self._lock = threading.Lock()
        self._access: tuple[str, float] | None = None
        self.email: str | None = None
        self.login_state: str = "idle"  # idle | waiting | error
        self.login_error: str | None = None
        self._load()

    def _load(self):
        if TOKEN_FILE.exists():
            try:
                d = json.loads(_unprotect(TOKEN_FILE.read_bytes()))
                self._refresh_token = d["refresh_token"]
                self.email = d.get("email")
                return
            except Exception:  # noqa: BLE001
                log.warning("stored Google token unreadable; sign in again")
        self._refresh_token = None

    def _store(self, refresh_token: str, email: str | None):
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        TOKEN_FILE.write_bytes(_protect(json.dumps(
            {"refresh_token": refresh_token, "email": email}).encode()))
        self._refresh_token, self.email = refresh_token, email

    @property
    def signed_in(self) -> bool:
        return bool(self._refresh_token)

    # --- browser sign-in -------------------------------------------------
    def start_login(self) -> None:
        if self.login_state == "waiting":
            return
        c = client()
        if not c:
            self.login_state, self.login_error = "error", \
                "Google sign-in is not set up in this build (no OAuth client)."
            return
        self.login_state, self.login_error = "waiting", None
        threading.Thread(target=self._login, args=c, name="google-login", daemon=True).start()

    def _login(self, client_id: str, client_secret: str) -> None:
        verifier = secrets.token_urlsafe(64)
        challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
        state = secrets.token_urlsafe(16)
        result: dict = {}

        class CB(BaseHTTPRequestHandler):
            timeout = 5  # a browser's idle pre-connect must not block the real redirect

            def log_message(self, *a):
                pass

            def do_GET(self):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                if "code" not in q and "error" not in q:
                    self.send_response(404)
                    self.end_headers()
                    return
                result.update({k: v[0] for k, v in q.items()})
                ok = "code" in q and q.get("state", [""])[0] == state
                msg = ("Signed in. You can close this tab and go back to Kilowatcher."
                       if ok else "Sign-in was cancelled or failed. You can close this tab.")
                body = (f"<html><body style='font:16px Segoe UI,sans-serif;padding:40px'>"
                        f"<h2>Kilowatcher</h2><p>{msg}</p></body></html>").encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        try:
            srv = HTTPServer(("127.0.0.1", 0), CB)
            srv.timeout = 1
            redirect = f"http://127.0.0.1:{srv.server_address[1]}/"
            url = AUTH_URL + "?" + urllib.parse.urlencode({
                "client_id": client_id, "redirect_uri": redirect, "response_type": "code",
                "scope": SCOPES, "code_challenge": challenge, "code_challenge_method": "S256",
                "state": state, "access_type": "offline", "prompt": "consent"})
            webbrowser.open(url)
            end = time.time() + 300
            while not result and time.time() < end:
                srv.handle_request()
            srv.server_close()
            if not result:
                raise RuntimeError("Timed out waiting for Google sign-in.")
            if result.get("state") != state:
                raise RuntimeError("Sign-in response did not match (state).")
            if "error" in result:
                raise RuntimeError("Google sign-in was cancelled." if result["error"] ==
                                   "access_denied" else f"Google error: {result['error']}")
            tok = _post_form(TOKEN_URL, {
                "code": result["code"], "client_id": client_id, "client_secret": client_secret,
                "redirect_uri": redirect, "grant_type": "authorization_code",
                "code_verifier": verifier})
            if "drive.appdata" not in tok.get("scope", "drive.appdata"):
                raise RuntimeError("Please allow Kilowatcher to store its data in your "
                                   "Google Drive (the checkbox on Google's consent page).")
            email = _jwt_payload(tok.get("id_token", "")).get("email")
            with self._lock:
                self._store(tok["refresh_token"], email)
                self._access = (tok["access_token"], time.time() + int(tok.get("expires_in", 3600)))
            self.login_state = "idle"
            log.info("signed in to Google as %s", email)
        except Exception as e:  # noqa: BLE001
            log.warning("Google sign-in failed: %s", e)
            self.login_state, self.login_error = "error", str(e)

    # --- tokens ------------------------------------------------------------
    def access_token(self) -> str:
        with self._lock:
            if self._access and self._access[1] - 60 > time.time():
                return self._access[0]
            if not self._refresh_token:
                raise RuntimeError("not signed in")
            c = client()
            if not c:
                raise RuntimeError("no OAuth client")
            try:
                tok = _post_form(TOKEN_URL, {
                    "client_id": c[0], "client_secret": c[1],
                    "refresh_token": self._refresh_token, "grant_type": "refresh_token"})
            except GoogleError as e:
                if e.code in (400, 401):  # revoked or expired: sign in again
                    self._sign_out_local()
                    raise RuntimeError("Google access was removed; please sign in again.") from e
                raise
            self._access = (tok["access_token"], time.time() + int(tok.get("expires_in", 3600)))
            return self._access[0]

    def _sign_out_local(self):
        self._refresh_token, self._access, self.email = None, None, None
        TOKEN_FILE.unlink(missing_ok=True)

    def sign_out(self) -> None:
        rt = self._refresh_token
        with self._lock:
            self._sign_out_local()
        if rt:
            try:
                _post_form(REVOKE_URL, {"token": rt})
            except Exception:  # noqa: BLE001
                pass


# ------------------------------------------------------------------ Drive appDataFolder
class Drive:
    def __init__(self, account: Account):
        self.acc = account

    def _h(self, extra: dict | None = None) -> dict:
        return {"Authorization": f"Bearer {self.acc.access_token()}", **(extra or {})}

    def list(self) -> list[dict]:
        q = urllib.parse.urlencode({"spaces": "appDataFolder", "pageSize": 200,
                                    "fields": "files(id,name,modifiedTime)"})
        return json.loads(_http("GET", f"{DRIVE_URL}/files?{q}", headers=self._h())
                          ).get("files", [])

    def download(self, file_id: str) -> dict:
        return json.loads(_http("GET", f"{DRIVE_URL}/files/{file_id}?alt=media",
                                headers=self._h()))

    def upload(self, name: str, obj: dict, file_id: str | None) -> str:
        body = json.dumps(obj).encode()
        if file_id:
            r = _http("PATCH", f"{UPLOAD_URL}/files/{file_id}?uploadType=media", body,
                      self._h({"Content-Type": "application/json"}))
            return json.loads(r)["id"]
        boundary = "kw" + secrets.token_hex(8)
        meta = json.dumps({"name": name, "parents": ["appDataFolder"]})
        multipart = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                     f"{meta}\r\n--{boundary}\r\nContent-Type: application/json\r\n\r\n"
                     ).encode() + body + f"\r\n--{boundary}--\r\n".encode()
        r = _http("POST", f"{UPLOAD_URL}/files?uploadType=multipart&fields=id", multipart,
                  self._h({"Content-Type": f"multipart/related; boundary={boundary}"}))
        return json.loads(r)["id"]

    def delete(self, file_id: str) -> None:
        _http("DELETE", f"{DRIVE_URL}/files/{file_id}", headers=self._h())


# ------------------------------------------------------------------ sync
def my_payload(sampler) -> dict:
    s = config.load()
    ov = report.overview(sampler)
    now = ov.get("now") or {}
    return {
        "app": "kilowatcher", "schema": 1, "version": __version__,
        "machine_id": machine_id(), "id_kind": "stable" if stable_id() else "random",
        "name": s["pc_name"], "updated": time.time(),
        "now": {k: now.get(k) for k in ("total_w", "gpu_w", "cpu_w", "base_w")},
        "gpu": ", ".join(now.get("gpu_names") or []) or None,
        "today": ov["today"], "month": ov["month"], "projection": ov["projection"],
        "currency": ov["currency"], "symbol": ov["symbol"], "tariff_name": ov["tariff_name"],
        "daily": [{"day": d["day"], "kwh": d["kwh"], "cost": d["cost"]} for d in ov["daily"]],
        "top_apps": [{"app": a["app"], "kwh": a["kwh"]}
                     for a in report.apps(sampler, "today")["rows"][:5]],
        "ai": accounts.share_payload(),
    }


LEFTOVER_AFTER_S = 10 * 60


def is_leftover_of(other: dict, me: dict, now: float | None = None) -> bool:
    """True if `other` is an old copy of this same PC: written by a version from before
    PC ids survived reinstalls, with this PC's name and graphics card, and no longer
    updating. A real PC that happens to match keeps syncing, so it's never removed."""
    if me.get("id_kind") != "stable" or other.get("id_kind") == "stable":
        return False
    if (other.get("name") or "").strip().lower() != (me.get("name") or "").strip().lower():
        return False
    if (other.get("gpu") or "") != (me.get("gpu") or ""):
        return False
    age = (now or time.time()) - float(other.get("updated") or 0)
    return age > LEFTOVER_AFTER_S


class CloudSync:
    def __init__(self, sampler, account: Account | None = None):
        self.sampler = sampler
        self.account = account or Account()
        self.drive = Drive(self.account)
        self.pcs: dict[str, dict] = {}     # machine_id -> payload (other PCs)
        self.last_sync: float | None = None
        self.error: str | None = None
        self.syncing = False
        self._my_file_id: str | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        threading.Thread(target=self._loop, name="cloud-sync", daemon=True).start()

    def enabled(self) -> bool:
        return self.account.signed_in and bool(config.load().get("cloud_sync_enabled", True))

    def sync_once(self) -> None:
        mid = machine_id()
        files = self.drive.list()
        mine = [f for f in files if f["name"] == f"{FILE_PREFIX}{mid}.json"]
        self._my_file_id = mine[0]["id"] if mine else None
        me = my_payload(self.sampler)
        self._my_file_id = self.drive.upload(f"{FILE_PREFIX}{mid}.json", me, self._my_file_id)
        retired = {f"{FILE_PREFIX}{r}.json" for r in config.load().get("retired_machine_ids") or []}
        if retired:  # this PC's own files from before it had a stable id
            for f in files:
                if f["name"] in retired:
                    self.drive.delete(f["id"])
            files = [f for f in files if f["name"] not in retired]
            config.save({"retired_machine_ids": []})
        seen = {}
        for f in files:
            if not f["name"].startswith(FILE_PREFIX) or f["id"] == self._my_file_id:
                continue
            try:
                d = self.drive.download(f["id"])
            except Exception as e:  # noqa: BLE001
                log.warning("could not read %s: %s", f["name"], e)
                continue
            if d.get("app") != "kilowatcher" or d.get("machine_id") == mid:
                continue
            if is_leftover_of(d, me):
                log.info("removing leftover copy of this PC from Drive: %s", f["name"])
                try:
                    self.drive.delete(f["id"])
                except Exception as e:  # noqa: BLE001
                    log.warning("could not remove %s: %s", f["name"], e)
                continue
            accounts.store_remote(d["machine_id"], d.get("name", ""), d.pop("ai", None))
            seen[d["machine_id"]] = d
            for day in d.get("daily", [])[-60:]:  # keep history locally too
                db.execute(
                    "INSERT INTO remote_daily(day,pc,kwh,cost,currency) VALUES(?,?,?,?,?) "
                    "ON CONFLICT(day,pc) DO UPDATE SET kwh=excluded.kwh, cost=excluded.cost, "
                    "currency=excluded.currency",
                    (day["day"], d.get("name", d["machine_id"][:8]), day["kwh"], day["cost"],
                     d.get("currency")))
        self.pcs = seen
        self.last_sync = time.time()
        self.error = None

    def _loop(self):
        self._stop.wait(15)
        while not self._stop.is_set():
            if self.enabled():
                self.syncing = True
                try:
                    self.sync_once()
                except Exception as e:  # noqa: BLE001
                    msg = str(getattr(e, "reason", "") or e)
                    if isinstance(e, urllib.error.URLError) and not isinstance(
                            e, urllib.error.HTTPError):
                        msg = "offline – will retry"
                    self.error = msg
                    log.warning("cloud sync failed: %s", e)
                finally:
                    self.syncing = False
            self._wake.wait(SYNC_EVERY_S)
            self._wake.clear()

    def poke(self):
        if self.enabled():
            self.syncing = True  # show the spinner right away; the loop clears it
        self._wake.set()

    def forget(self, mid: str) -> bool:
        """Take another PC's summary off Drive (e.g. an old copy of a reinstalled PC).
        If that PC is still running and signed in, it simply appears again at its next sync."""
        if not mid or mid == machine_id() or not all(c in "0123456789abcdef" for c in mid):
            return False
        for f in self.drive.list():
            if f["name"] == f"{FILE_PREFIX}{mid}.json":
                self.drive.delete(f["id"])
        self.pcs.pop(mid, None)
        accounts.forget_remote(mid)
        return True

    def delete_mine(self) -> None:
        mid = machine_id()
        for f in self.drive.list():
            if f["name"] == f"{FILE_PREFIX}{mid}.json":
                self.drive.delete(f["id"])
        self._my_file_id = None

    def status(self) -> dict:
        return {
            "available": client() is not None,
            "signed_in": self.account.signed_in, "email": self.account.email,
            "login_state": self.account.login_state, "login_error": self.account.login_error,
            "enabled": bool(config.load().get("cloud_sync_enabled", True)),
            "last_sync": self.last_sync, "error": self.error, "pcs": len(self.pcs),
            "syncing": self.syncing,
            "every_min": SYNC_EVERY_S // 60,
        }

    def stop(self):
        self._stop.set()
        self._wake.set()
