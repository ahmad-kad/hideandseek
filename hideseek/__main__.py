"""python -m hideseek [--open] [--share]  -> serves the game (settings: see config.py)"""
import argparse
import contextlib
import copy
import ctypes
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from . import hosting
from .config import HOST, PORT, admin_port

WS_MAX_BYTES = 1024 * 1024
OPEN_TIMEOUT_S = 60


def _serving() -> bool:
    try:
        with urllib.request.urlopen(f"{hosting.LOCAL}/api/health", timeout=2) as res:
            return res.status == 200
    except OSError:
        return False


def _listen(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    # On Windows SO_REUSEADDR would share the port with another program, and either could get the players.
    sock.setsockopt(socket.SOL_SOCKET, getattr(socket, "SO_EXCLUSIVEADDRUSE", socket.SO_REUSEADDR), 1)
    try:
        sock.bind((HOST, port))
    except OSError as e:
        raise SystemExit(f"Can't use port {port}: {e.strerror}. Close the program using it, or set PORT to another number.")
    sock.set_inheritable(True)
    return sock


def _open_when_ready() -> None:
    deadline = time.monotonic() + OPEN_TIMEOUT_S
    while time.monotonic() < deadline:
        if _serving():
            webbrowser.open(hosting.LOCAL)
            return
        time.sleep(0.3)


def _stay_awake() -> None:
    """A host computer that dozes off stops the game for everyone. Closing a laptop's lid still sleeps it."""
    if sys.platform == "darwin":
        with contextlib.suppress(OSError):
            subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())])      # ends when the game does
    elif sys.platform == "win32":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)              # ES_CONTINUOUS | ES_SYSTEM_REQUIRED


def _print_addresses() -> None:
    print(f"\n  This computer:  {hosting.LOCAL}")
    for link in hosting.invite_links(is_host=True):
        print(f"  {link['where'] + ':':<15} {link['url']}")
    print("\n  Leave this window open while you play, and a laptop's lid open. Close the window to stop;"
          "\n  games resume the next time you start.\n", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(prog="python -m hideseek", description="Serve the game.")
    ap.add_argument("--open", action="store_true", help="open the game in the browser once it is ready")
    ap.add_argument("--share", action="store_true", help="also make an https link friends anywhere can use")
    args = ap.parse_args()

    if _serving():
        if args.share:
            raise SystemExit(f"The game is already running at {hosting.LOCAL}. Stop it first, then start it with --share.")
        print(f"The game is already running at {hosting.LOCAL}")
        if args.open:
            webbrowser.open(hosting.LOCAL)
        return

    # One process, one or two sockets: lobbies live in memory, so the host port cannot be a second server.
    sockets = [_listen(p) for p in (PORT, admin_port()) if p]
    _print_addresses()
    _stay_awake()
    if args.share:
        hosting.start_sharing()
    if args.open:
        threading.Thread(target=_open_when_ready, daemon=True).start()
    # the game's own logger (startup timings, replay notes) prints alongside uvicorn's
    # and for someone who double-clicked, only problems: the addresses above must stay on screen
    level = "warning" if args.open else "info"
    log_config = copy.deepcopy(LOGGING_CONFIG)
    log_config["loggers"]["hideseek"] = {"handlers": ["default"], "level": level.upper(), "propagate": False}
    uvicorn.Server(uvicorn.Config("hideseek.server:app", host=HOST, port=PORT, log_level=level,
                                  log_config=log_config, ws_max_size=WS_MAX_BYTES)).run(sockets=sockets)


if __name__ == "__main__":
    main()
