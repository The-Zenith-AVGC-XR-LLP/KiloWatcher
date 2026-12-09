import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "downloads", Path(__file__).parent.parent / "tools" / "downloads.py")
downloads = importlib.util.module_from_spec(spec)
spec.loader.exec_module(downloads)


def test_counts_only_files_people_download():
    releases = [
        {"assets": [{"name": "Kilowatcher.exe", "download_count": 5},
                    {"name": "KilowatcherSetup.exe", "download_count": 7},
                    {"name": "Kilowatcher-update.exe", "download_count": 900},
                    {"name": "latest.json", "download_count": 1200},
                    {"name": "latest.json.sig", "download_count": 1200}]},
        {"assets": [{"name": "KilowatcherSetup.exe", "download_count": 3}]},
        {"assets": []},
    ]
    assert downloads.count(releases) == 15


def test_badge_is_a_shields_endpoint():
    b = downloads.badge(1234)
    assert b["schemaVersion"] == 1 and b["label"] == "downloads"
    assert b["message"] == "1.2k" and b["count"] == 1234
    assert downloads.short(64) == "64" and downloads.short(2000) == "2k"
    assert downloads.short(3_400_000) == "3.4M"
