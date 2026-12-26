"""Start the game server if it is not already up, and print the addresses a phone can open.

The desktop window runs this too, with --json. It does not change Tailscale settings.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from hideseek.config import PORT, ROOT

LOCAL = f"http://127.0.0.1:{PORT}"
LOG = Path(tempfile.gettempdir()) / "hideseek-host.log"
START_TIMEOUT_S = 60


def healthy() -> bool:
    try:
        with urllib.request.urlopen(f"{LOCAL}/api/health", timeout=2) as res:
            return json.loads(res.read()).get("ok") is True
    except (OSError, ValueError):
        return False


def tailscale_ip() -> str | None:
    exe = shutil.which("tailscale") or "/usr/local/bin/tailscale"
    try:
        return subprocess.check_output([exe, "ip", "-4"], text=True, timeout=5).split()[0]
    except (OSError, subprocess.SubprocessError, IndexError):
        return None


def ensure_server() -> None:
    if healthy():
        return
    with LOG.open("a", encoding="utf-8") as log:
        proc = subprocess.Popen([sys.executable, "-m", "hideseek"], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT,
                                start_new_session=True)
    deadline = time.monotonic() + START_TIMEOUT_S
    while not healthy():
        if proc.poll() is not None or time.monotonic() > deadline:
            raise SystemExit(f"The game server did not start. See {LOG}")
        time.sleep(0.25)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true", help="print the addresses as JSON")
    as_json = ap.parse_args().json
    ensure_server()
    ip = tailscale_ip()
    phone = f"http://{ip}:{PORT}" if ip else None
    if as_json:
        print(json.dumps({"local": LOCAL, "phone": phone}))
        return
    print(f"This computer:  {LOCAL}  (the only address that can edit maps)")
    print(f"Phone:          {phone or 'Tailscale is not running, so use this computer’s Wi-Fi address'}")
    print("Share the lobby code yourself; the board never shows it. Do not port-forward this port.")


if __name__ == "__main__":
    main()
