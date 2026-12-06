"""Build the Microsoft Store package (MSIX) from dist/Kilowatcher.exe.

    python tools/make_msix.py            # uses store/identity.json (from Partner Center)

Output: release/store/Kilowatcher-<version>.msix, ready to upload in Partner Center.
The Store signs the package, so no certificate is needed here. Inside the package the app
detects it is a Store install and leaves installing, updating and start-up to Windows.
"""
from __future__ import annotations

import glob
import json
import shutil
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from kilowatcher import __version__  # noqa: E402

STORE = ROOT / "store"


def makeappx() -> str:
    found = sorted(glob.glob(r"C:\Program Files (x86)\Windows Kits\10\bin\10.*\x64\makeappx.exe"))
    if not found:
        sys.exit("makeappx.exe not found: install the Windows SDK (winget install Microsoft.WindowsSDK.10.0.26100)")
    return found[-1]


def logos(out: Path) -> None:
    from PIL import Image
    src = Image.open(ROOT / "assets" / "kilowatcher-logo.png").convert("RGBA")

    def square(size: int, pad: float, name: str) -> None:
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        inner = round(size * (1 - 2 * pad))
        canvas.alpha_composite(src.resize((inner, inner), Image.LANCZOS),
                               ((size - inner) // 2, (size - inner) // 2))
        canvas.save(out / name)

    square(44, 0.0, "Square44x44Logo.png")
    square(44, 0.0, "Square44x44Logo.targetsize-44_altform-unplated.png")
    square(150, 0.12, "Square150x150Logo.png")
    square(50, 0.0, "StoreLogo.png")
    wide = Image.new("RGBA", (310, 150), (0, 0, 0, 0))
    wide.alpha_composite(src.resize((110, 110), Image.LANCZOS), (100, 20))
    wide.save(out / "Wide310x150Logo.png")


def main() -> None:
    ident = json.loads((STORE / "identity.json").read_text(encoding="utf-8"))
    if "REPLACE" in json.dumps(ident) and "--allow-placeholder" not in sys.argv:
        sys.exit("Fill in store/identity.json from Partner Center > Product identity first "
                 "(or pass --allow-placeholder for a local test build).")
    exe = ROOT / "dist" / "Kilowatcher.exe"
    if not exe.exists():
        sys.exit("Build dist/Kilowatcher.exe first (build.ps1).")
    version = ".".join(__version__.split(".")[:3]) + ".0"  # Store needs the last number 0

    stage = ROOT / "build" / "msix"
    shutil.rmtree(stage, ignore_errors=True)
    (stage / "Assets").mkdir(parents=True)
    shutil.copy2(exe, stage / "Kilowatcher.exe")
    logos(stage / "Assets")
    tpl = (STORE / "AppxManifest.template.xml").read_text(encoding="utf-8")
    (stage / "AppxManifest.xml").write_text(tpl.format(
        name=escape(ident["name"]), publisher=escape(ident["publisher"], {'"': "&quot;"}),
        publisher_display_name=escape(ident["publisher_display_name"]), version=version),
        encoding="utf-8")

    out = ROOT / "release" / "store" / f"Kilowatcher-{version}.msix"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    subprocess.run([makeappx(), "pack", "/d", str(stage), "/p", str(out), "/o"], check=True,
                   stdout=subprocess.DEVNULL)
    print(f"Built {out} ({out.stat().st_size // 1048576} MB), version {version}")


if __name__ == "__main__":
    main()
