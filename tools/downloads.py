"""Count how many times people downloaded Kilowatcher, from GitHub's public release numbers.

    python tools/downloads.py OUT.json

Writes a shields.io "endpoint" badge file, which the download page shows and the README
badge reads (https://kilowatcher.thezenithstudio.com/downloads.json). It runs in the
GitHub Pages workflow; nothing is sent from anyone's PC.

Only the files people download by hand are counted (PEOPLE_ASSETS). The app's updater
fetches Kilowatcher-update.exe and latest.json, so updates are not counted. Before 1.0.20
the updater fetched Kilowatcher.exe itself, so those older numbers include some updates.
"""
from __future__ import annotations

import json
import os
import sys
import urllib.request

REPO = "The-Zenith-AVGC-XR-LLP/KiloWatcher"
PEOPLE_ASSETS = {"Kilowatcher.exe", "KilowatcherSetup.exe"}


def count(releases: list[dict]) -> int:
    return sum(a.get("download_count", 0) for r in releases
               for a in r.get("assets", []) if a.get("name") in PEOPLE_ASSETS)


def short(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M".replace(".0M", "M")
    if n >= 1_000:
        return f"{n / 1_000:.1f}k".replace(".0k", "k")
    return str(n)


def badge(n: int) -> dict:
    return {"schemaVersion": 1, "label": "downloads", "message": short(n),
            "color": "257de0", "count": n}


def fetch_releases(repo: str = REPO) -> list[dict]:
    out, page = [], 1
    while True:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/releases?per_page=100&page={page}",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "kilowatcher-site"})
        if os.environ.get("GITHUB_TOKEN"):
            req.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
        with urllib.request.urlopen(req, timeout=30) as r:
            batch = json.load(r)
        out += batch
        if len(batch) < 100:
            return out
        page += 1


def main() -> None:
    n = count(fetch_releases())
    with open(sys.argv[1], "w", encoding="utf-8") as f:
        json.dump(badge(n), f)
    print(f"{n} downloads")


if __name__ == "__main__":
    main()
