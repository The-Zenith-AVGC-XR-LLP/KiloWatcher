"""Kilowatcher entry point: sampler + token watcher + local web UI + tray icon."""
from __future__ import annotations

import argparse
import os
import logging
import logging.handlers
import sys
import threading

from . import __version__, autostart, config

URL = f"http://{config.HOST}:{config.PORT}/"


def _setup_logging():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(config.LOG_PATH, maxBytes=1_000_000,
                                             backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[h])


def _single_instance() -> object | None:
    import win32api
    import win32event
    import winerror
    m = win32event.CreateMutex(None, False, f"Local\\Kilowatcher_single_instance_{config.PORT}")
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        return None
    return m


def start_tray(show, on_quit, check_updates=None):
    import pystray
    from PIL import Image

    img = Image.open(config.resource_dir() / "static" / "logo.png")

    def toggle_autostart(icon, item):
        if config.is_store():  # the Store app's startup task is switched in Windows Settings
            os.startfile("ms-settings:startupapps")  # noqa: S606
            return
        if autostart.is_installed():
            autostart.uninstall()
        else:
            autostart.install()

    menu = pystray.Menu(
        pystray.MenuItem("Open Kilowatcher", lambda icon, item: show(), default=True),
        pystray.MenuItem("Start at login…" if config.is_store() else "Start at login",
                         toggle_autostart,
                         checked=None if config.is_store() else
                         (lambda item: autostart.is_installed())),
        pystray.MenuItem("Check for updates",
                         lambda icon, item: check_updates and check_updates(),
                         visible=check_updates is not None),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", lambda icon, item: on_quit()),
    )
    icon = pystray.Icon("Kilowatcher", img, "Kilowatcher – by Zenith Avgcxr LLP", menu)
    icon.run_detached()
    return icon


def _windows_dark_mode() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion"
                            r"\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def _ask_running_instance_to_show():
    import urllib.request
    try:
        req = urllib.request.Request(URL + "api/show", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=3).read()
    except Exception:
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(prog="Kilowatcher", description="PC electricity cost tracker")
    ap.add_argument("--install-autostart", action="store_true")
    ap.add_argument("--uninstall-autostart", action="store_true")
    ap.add_argument("--hidden", action="store_true", help="start in the tray (used at login)")
    ap.add_argument("--headless", action="store_true", help="no window or tray (testing)")
    ap.add_argument("--uninstall", action="store_true", help="remove Kilowatcher from this PC")
    ap.add_argument("--quiet", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--wait-for-pid", type=int, help=argparse.SUPPRESS)  # used by updates
    ap.add_argument("--version", action="version", version=__version__)
    a = ap.parse_args(argv)

    if a.install_autostart:
        print("Autostart installed:", autostart.install())
        return 0
    if a.uninstall_autostart:
        print("Autostart removed" if autostart.uninstall() else "Autostart was not installed")
        return 0

    from . import installer
    if a.uninstall:
        return installer.uninstall(quiet=a.quiet)

    _setup_logging()
    log = logging.getLogger("kilowatcher")
    from . import updater
    updater.cleanup_old(a.wait_for_pid)  # after a self-update: wait for the old version
    if not a.headless and installer.ensure_installed(hidden=a.hidden):
        return 0  # the installed copy has been started
    mutex = _single_instance()
    if mutex is None:  # already running: bring its window up
        _ask_running_instance_to_show()
        return 0

    from . import cloud, db, lan, server, tokens
    from .sampler import Sampler

    db.conn()
    db.first_seen()
    sampler = Sampler()
    sampler.start()
    from . import detect
    threading.Thread(target=detect.apply, name="detect-power", daemon=True).start()
    watcher = tokens.TokenWatcher()
    share = lan.ShareService(sampler)
    share.apply()
    poller = lan.RemotePoller()
    cloud.machine_id()
    sync = cloud.CloudSync(sampler)
    done = threading.Event()
    ui: dict = {"visible": not (a.hidden or a.headless)}

    def tell_page(hidden: bool):
        """Pause the page's polling and animations while the window is in the tray (a
        hidden WebView otherwise keeps redrawing charts: ~10% of a CPU core for nothing)."""
        w = ui.get("window")
        if w is None:
            return

        def run():
            try:
                w.evaluate_js(f"window.kwHidden && kwHidden({'true' if hidden else 'false'})")
            except Exception:  # noqa: BLE001  (page not loaded yet)
                pass
        threading.Thread(target=run, daemon=True).start()  # never block the UI thread

    def show():
        w = ui.get("window")
        if w is not None:
            w.show()
            w.restore()
            ui["visible"] = True
            tell_page(False)
            if ui.get("updater"):
                ui["updater"].check_soon()

    def shutdown():
        if done.is_set():
            return
        done.set()
        log.info("shutting down")
        watcher.stop()
        poller.stop()
        sync.stop()
        share.stop()
        sampler.stop()
        upd.stop()
        counter.stop()
        httpd.shutdown()
        if ui.get("tray"):
            ui["tray"].stop()
        if ui.get("window"):
            ui["window"].destroy()

    from . import usage
    counter = usage.UsagePinger()
    upd = updater.Updater(on_restart=shutdown, window_visible=lambda: ui["visible"])
    ui["updater"] = upd
    httpd = server.serve(sampler, on_show=show, ctx={
        "share": share, "poller": poller, "cloud": sync, "updater": upd, "usage": counter,
        "quit": shutdown})
    log.info("Kilowatcher %s running (data: %s)", __version__, config.DATA_DIR)

    try:
        if a.headless:
            done.wait()
            return 0
        import webview

        win = webview.create_window(
            "Kilowatcher – by Zenith Avgcxr LLP", URL, width=1280, height=860,
            min_size=(900, 600), hidden=a.hidden, text_select=True,
            background_color="#0b0b0d" if _windows_dark_mode() else "#f4f5f7")
        ui["window"] = win

        def on_closing():
            if done.is_set():
                return True
            win.hide()  # close button sends it to the tray; Quit is in the tray menu
            ui["visible"] = False
            tell_page(True)
            if upd.state == "ready" and config.load().get("auto_update", True):
                threading.Thread(target=upd.install, daemon=True).start()
            return False

        win.events.closing += on_closing
        win.events.loaded += lambda: tell_page(not ui["visible"])  # started hidden (--hidden)
        # from the tray the window is hidden, so a found update installs straight away
        ui["tray"] = start_tray(show, shutdown, check_updates=None if config.is_store() else (
            lambda: threading.Thread(target=upd.check, daemon=True).start()))
        webview.start(private_mode=False,
                      storage_path=str(config.DATA_DIR / "webview"))
    except KeyboardInterrupt:
        pass
    finally:
        shutdown()
    del mutex
    return 0


if __name__ == "__main__":
    sys.exit(main())
