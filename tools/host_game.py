"""Start the game server if it is not already up, and print the addresses a phone can open.

The server already listens on every interface, so a phone on the same Tailscale network can open
the Tailscale address directly. This script does not change Tailscale settings.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = int(os.environ.get("PORT", "8000"))
HEALTH = f"http://127.0.0.1:{PORT}/api/health"


def healthy() -> bool:
    try:
        with urllib.request.urlopen(HEALTH, timeout=2) as res:
            return json.loads(res.read()).get("ok") is True
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return False


def python_bin() -> str:
    local = ROOT / ".venv" / "bin" / "python"
    if local.exists():
        return str(local)
    return sys.executable


def tailscale_ip() -> str | None:
    exe = shutil.which("tailscale") or "/usr/local/bin/tailscale"
    if not Path(exe).exists():
        return None
    try:
        out = subprocess.check_output([exe, "ip", "-4"], text=True, timeout=5).strip()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        return None
    return out.splitlines()[0] if out else None


def start_server() -> subprocess.Popen | None:
    if healthy():
        return None
    log = open("/tmp/hideseek-host.log", "a", encoding="utf-8")
    proc = subprocess.Popen(
        [python_bin(), "-m", "hideseek"],
        cwd=ROOT,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    for _ in range(40):
        if healthy():
            return proc
        if proc.poll() is not None:
            raise SystemExit("server exited; see /tmp/hideseek-host.log")
        time.sleep(0.25)
    raise SystemExit("server did not become healthy; see /tmp/hideseek-host.log")


def main() -> None:
    started = start_server()
    ip = tailscale_ip()
    print(f"Local:  http://127.0.0.1:{PORT}")
    if ip:
        print(f"Phone:  http://{ip}:{PORT}")
        print("On the phone, connect Tailscale to this same tailnet, then open the Phone address.")
        print("Live GPS and lock-screen alerts need HTTPS. This tailnet has Tailscale Serve turned off,")
        print("so the phone address is plain HTTP: map pins still work, live location does not.")
    else:
        print("Tailscale is not available, so only this computer and the local network can open the game.")
    print("Guests can create a lobby, join with a code, and play.")
    print("Share the lobby code yourself. The board does not publish codes.")
    print("Map rebuilds and card edits only work on this computer, at the Local address.")
    print("Do not port-forward port 8000, and do not enable Tailscale Funnel.")
    if started:
        print(f"Started the server (pid {started.pid}). Log: /tmp/hideseek-host.log")
    else:
        print("Server was already running.")


if __name__ == "__main__":
    main()
