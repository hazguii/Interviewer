"""Bump the version (like `mvn versions:set` / `mvn release:prepare`).

    .venv/bin/python scripts/bump_version.py patch      0.2.0 -> 0.2.1
    .venv/bin/python scripts/bump_version.py minor      0.2.0 -> 0.3.0
    .venv/bin/python scripts/bump_version.py major      0.2.0 -> 1.0.0
    .venv/bin/python scripts/bump_version.py 1.4.2      explicit version
    add --release to also commit and create the git tag vX.Y.Z (local only, nothing is pushed)

pyproject.toml is the single source of truth; the app, the CLI (`interviewer --version`)
and the .app bundle (Info.plist, built by scripts/build_app.sh) all read it from there.
"""
from __future__ import annotations

import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = ROOT / "pyproject.toml"
CHANGELOG = ROOT / "CHANGELOG.md"


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    release = "--release" in sys.argv
    if len(args) != 1:
        sys.exit(__doc__)
    text = PYPROJECT.read_text()
    m = re.search(r'^version = "(\d+)\.(\d+)\.(\d+)"', text, re.M)
    if not m:
        sys.exit("version not found in pyproject.toml")
    major, minor, patch = map(int, m.groups())
    current = f"{major}.{minor}.{patch}"
    kind = args[0]
    if kind == "major":
        new = f"{major + 1}.0.0"
    elif kind == "minor":
        new = f"{major}.{minor + 1}.0"
    elif kind == "patch":
        new = f"{major}.{minor}.{patch + 1}"
    elif re.fullmatch(r"\d+\.\d+\.\d+", kind):
        new = kind
    else:
        sys.exit(__doc__)

    PYPROJECT.write_text(text.replace(f'version = "{current}"', f'version = "{new}"', 1))
    if CHANGELOG.exists():
        log = CHANGELOG.read_text()
        if "## [Unreleased]" in log:
            log = log.replace("## [Unreleased]", f"## [Unreleased]\n\n## [{new}] - {date.today().isoformat()}", 1)
            CHANGELOG.write_text(log)
    print(f"{current} -> {new}")

    if release:
        subprocess.run(["git", "add", str(PYPROJECT), str(CHANGELOG)], cwd=ROOT, check=True)
        subprocess.run(["git", "commit", "-m", f"Release v{new}"], cwd=ROOT, check=True)
        subprocess.run(["git", "tag", f"v{new}"], cwd=ROOT, check=True)
        print(f"Committed and tagged v{new} (local only).")
    else:
        print("Next: update CHANGELOG.md, rebuild the app (scripts/build_app.sh), commit and tag.")


if __name__ == "__main__":
    main()
