"""Where friends can reach this server: the addresses for the invite panel, and an optional public tunnel."""
from __future__ import annotations

import re
import shutil
import socket
import subprocess
import threading

from .config import HOST, IN_DOCKER, PORT, PUBLIC_URL

LOCAL = f"http://127.0.0.1:{PORT}"
CLOUDFLARED_HELP = ("--share needs cloudflared (free, no account): `brew install cloudflared`, `winget install "
                    "Cloudflare.cloudflared`, or see https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/downloads/")
_TUNNEL_URL = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")

_tunnel_url: str | None = None


def lan_ip() -> str | None:
    """This computer's address on the local network. Connecting a UDP socket sends nothing; it only picks a route."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
        except OSError:
            return None
    return None if ip.startswith("127.") else ip


def tailscale_ip() -> str | None:
    exe = shutil.which("tailscale") or "/usr/local/bin/tailscale"
    try:
        return subprocess.check_output([exe, "ip", "-4"], text=True, timeout=5, stderr=subprocess.DEVNULL).split()[0]
    except (OSError, subprocess.SubprocessError, IndexError):
        return None


def public_url() -> str | None:
    return _tunnel_url or PUBLIC_URL


def private_links() -> list[dict]:
    """Addresses that work on this computer's own networks. A container only knows its internal ones."""
    if IN_DOCKER or HOST in ("127.0.0.1", "localhost"):
        return []
    found = (("Same Wi-Fi", lan_ip()), ("Tailscale", tailscale_ip()))
    return [{"where": where, "url": f"http://{ip}:{PORT}"} for where, ip in found if ip]


def invite_links(is_host: bool) -> list[dict]:
    """Best first. Guests learn only the public address, never this computer's private ones."""
    url = public_url()
    public = [{"where": "Anywhere", "url": url}] if url else []
    return public + (private_links() if is_host else [])


def open_tunnel() -> subprocess.Popen:
    """Start a Cloudflare quick tunnel; its https address appears in the invite panel once it is up."""
    exe = shutil.which("cloudflared")
    if exe is None:
        raise SystemExit(CLOUDFLARED_HELP)
    proc = subprocess.Popen([exe, "tunnel", "--url", LOCAL], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

    def watch():
        global _tunnel_url
        for line in proc.stderr:
            found = _TUNNEL_URL.search(line)
            if found and _tunnel_url is None:
                _tunnel_url = found[0]
                print(f"\n  Anywhere:       {_tunnel_url}\n", flush=True)
        _tunnel_url = None
        print("The share link has closed. Restart with --share for a new one.", flush=True)

    threading.Thread(target=watch, daemon=True).start()
    return proc
