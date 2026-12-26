"""Copy the local game data into the Docker volume, then build and start the sandbox.

Guests use port 8000. Map edits use http://127.0.0.1:8001 on this computer only.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / ".docker-data"


def seed() -> None:
    DATA.mkdir(exist_ok=True)
    copies = (
        (ROOT / "hideseek.db", DATA / "hideseek.db"),
        (ROOT / ".vapid.pem", DATA / ".vapid.pem"),
    )
    for src, dest in copies:
        if src.exists() and not dest.exists():
            shutil.copy2(src, dest)
            print(f"copied {src.name} into .docker-data")


def main() -> None:
    if shutil.which("docker") is None:
        raise SystemExit("Docker is not installed. Install Docker Desktop or Colima, then run this again.")
    seed()
    subprocess.run(["docker", "compose", "up", "--build", "-d"], cwd=ROOT, check=True)
    print("Game:  http://127.0.0.1:8000")
    print("Host:  http://127.0.0.1:8001   (map edits, this computer only)")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
