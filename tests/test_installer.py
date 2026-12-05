import sys
from pathlib import Path

from kilowatcher import config, installer


def _frozen(monkeypatch, exe: Path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))


def test_portable_rules(tmp_path, monkeypatch):
    monkeypatch.delenv("KILOWATCHER_PORTABLE", raising=False)
    assert installer.is_portable(tmp_path / "dist" / "Kilowatcher.exe")
    assert not installer.is_portable(tmp_path / "Downloads" / "Kilowatcher.exe")
    (tmp_path / "usb").mkdir()
    (tmp_path / "usb" / "portable.txt").write_text("")
    assert installer.is_portable(tmp_path / "usb" / "Kilowatcher.exe")


def test_data_dir_installed_vs_portable(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.delenv("KILOWATCHER_PORTABLE", raising=False)
    _frozen(monkeypatch, tmp_path / "Downloads" / "Kilowatcher.exe")
    assert config._default_data_dir() == tmp_path / "local" / "Kilowatcher" / "data"
    _frozen(monkeypatch, tmp_path / "proj" / "dist" / "Kilowatcher.exe")
    assert config._default_data_dir() == tmp_path / "proj" / "data"


def test_install_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert installer.installed_exe() == tmp_path / "Programs" / "Kilowatcher" / "Kilowatcher.exe"


def test_migrate_data_copies_once(tmp_path, monkeypatch):
    old_exe = tmp_path / "Downloads" / "Kilowatcher.exe"
    (old_exe.parent / "data" / "webview").mkdir(parents=True)
    (old_exe.parent / "data" / "kilowatcher.db").write_text("db")
    (old_exe.parent / "data" / "settings.json").write_text("{}")
    new = tmp_path / "local" / "Kilowatcher" / "data"
    monkeypatch.setattr(config, "DATA_DIR", new)
    installer._migrate_data(old_exe)
    assert (new / "kilowatcher.db").read_text() == "db" and (new / "settings.json").exists()
    assert not (new / "webview").exists()
    (old_exe.parent / "data" / "kilowatcher.db").write_text("newer")
    installer._migrate_data(old_exe)  # never overwrites existing data
    assert (new / "kilowatcher.db").read_text() == "db"


def test_not_installing_from_source():
    assert installer.ensure_installed(hidden=True) is False
