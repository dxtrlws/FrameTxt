"""Fetch the extra title fonts listed in fonts.json from github.com/google/fonts.

Run during the Docker build. A font that fails to download is skipped with a
warning; FrameTxt then falls back to the next font for that genre.
"""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path
from urllib.parse import quote

BASE = "https://raw.githubusercontent.com/google/fonts/main/"
HERE = Path(__file__).resolve().parent


def fetch(url: str, dest: Path) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=60) as resp:  # noqa: S310 - fixed https host
            data = resp.read()
    except Exception as exc:  # noqa: BLE001
        print(f"  ! {url}: {exc}", file=sys.stderr)
        return False
    dest.write_bytes(data)
    return True


def main() -> int:
    manifest = json.loads((HERE / "fonts.json").read_text())
    ok = failed = 0
    for fam in manifest["families"]:
        src = fam.get("download")
        if not src:
            continue
        folder = HERE / fam["dir"]
        folder.mkdir(exist_ok=True)
        for filename in [*fam["files"].values(), "OFL.txt"]:
            dest = folder / filename
            if dest.exists():
                continue
            if fetch(BASE + quote(f"{src}/{filename}"), dest):
                ok += 1
            else:
                failed += 1
    print(f"fonts: {ok} downloaded, {failed} failed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
