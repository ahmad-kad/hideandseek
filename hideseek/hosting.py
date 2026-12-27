"""Where friends can reach this server: the addresses for the invite panel, and an optional public tunnel."""
from __future__ import annotations

import hashlib
import io
import platform
import re
import shutil
import socket
import subprocess
import tarfile
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx

from .config import HOST, IN_DOCKER, PORT, PUBLIC_URL, ROOT

LOCAL = f"http://127.0.0.1:{PORT}"
TOOLS = ROOT / ".tools"
DNS_TIMEOUT_S = 45
# Cloudflare's own releases, pinned with the checksums GitHub lists for them.
CLOUDFLARED_VERSION = "2026.12.2"
CLOUDFLARED = {
    ("darwin", "amd64"): ("cloudflared-darwin-amd64.tgz", "f64432dc7b116f78f70853900cc2bb2fd8bc2d9b38acd704b23dcdce2cacfa97"),
    ("darwin", "arm64"): ("cloudflared-darwin-arm64.tgz", "9a01239dc2fbdb1af4b7ea7230db612069ae2e6a2ca4466ee70e18b04b7156e3"),
    ("linux", "amd64"): ("cloudflared-linux-amd64", "758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2"),
    ("linux", "arm64"): ("cloudflared-linux-arm64", "4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947"),
    ("windows", "amd64"): ("cloudflared-windows-amd64.exe", "6957105acaf646bd45a85f651057bde93738a7124dc41d6324f8abfe530a7264"),
}
_TUNNEL_URL = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")


class ShareError(Exception):
    """Why there is no share link, in words for the host."""


@dataclass
class Share:
    state: str = "off"               # off, starting, on or failed
    url: str | None = None
    error: str | None = None
    proc: subprocess.Popen | None = None
    stopped: bool = False


_share = Share()
_share_lock = threading.Lock()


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
    return _share.url or PUBLIC_URL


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


# ---------------------------------------------------------------- the share link
def _asset() -> tuple[str, str] | None:
    machine = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())
    system = platform.system().lower()
    return CLOUDFLARED.get((system, "amd64" if system == "windows" else machine))


def _cloudflared() -> str:
    """The tunnel program: one already installed, else Cloudflare's own release, checked and kept in .tools."""
    installed = shutil.which("cloudflared")
    if installed:
        return installed
    asset = _asset()
    if asset is None:
        raise ShareError("This computer needs cloudflared installed first: https://developers.cloudflare.com/cloudflare-one/"
                         "networks/connectors/cloudflare-tunnel/downloads/")
    name, digest = asset
    exe = TOOLS / f"cloudflared-{CLOUDFLARED_VERSION}{'.exe' if name.endswith('.exe') else ''}"
    if exe.exists():
        return str(exe)
    try:
        res = httpx.get(f"https://github.com/cloudflare/cloudflared/releases/download/{CLOUDFLARED_VERSION}/{name}",
                        follow_redirects=True, timeout=60)
        res.raise_for_status()
    except httpx.HTTPError as e:
        raise ShareError("Couldn't download the sharing tool. Check this computer's internet connection and try again.") from e
    data = res.content
    if hashlib.sha256(data).hexdigest() != digest:
        raise ShareError("The sharing tool's download was damaged. Try again.")
    if name.endswith(".tgz"):
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            data = tar.extractfile("cloudflared").read()
    TOOLS.mkdir(exist_ok=True)
    part = exe.with_suffix(".part")
    part.write_bytes(data)
    part.chmod(0o755)
    part.replace(exe)
    return str(exe)


def share_status() -> dict:
    return {"available": not IN_DOCKER, "state": _share.state, "error": _share.error}


def start_sharing() -> None:
    """Open a Cloudflare quick tunnel in the background; its https address joins the invites once it works."""
    global _share
    with _share_lock:
        if IN_DOCKER or _share.state in ("starting", "on"):
            return
        _share = Share(state="starting")
        threading.Thread(target=_run_tunnel, args=(_share,), daemon=True, name="share").start()


def stop_sharing() -> None:
    global _share
    with _share_lock:
        old, _share = _share, Share()
        old.stopped = True
        if old.proc:
            old.proc.terminate()


def _wait_until_findable(url: str) -> None:
    """A new address takes a few seconds to reach DNS. Asks Cloudflare's resolver over https, because a too-early
    lookup through this computer's own would be remembered as "no such site" for minutes."""
    deadline = time.monotonic() + DNS_TIMEOUT_S
    while time.monotonic() < deadline:
        try:
            found = httpx.get("https://cloudflare-dns.com/dns-query", params={"name": urlsplit(url).hostname, "type": "A"},
                              headers={"accept": "application/dns-json"}, timeout=5).json().get("Answer")
        except (httpx.HTTPError, ValueError):
            found = None
        if found:
            return
        time.sleep(1)


def _offer(share: Share, url: str) -> None:
    _wait_until_findable(url)
    with _share_lock:
        if share.stopped or share.state != "starting":
            return
        share.url, share.state = url, "on"
    print(f"\n  Anywhere:       {url}\n", flush=True)


def _run_tunnel(share: Share) -> None:
    try:
        exe = _cloudflared()
        with _share_lock:
            if share.stopped:
                return
            share.proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", LOCAL], stdout=subprocess.DEVNULL,
                                          stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
        url, offered = None, False
        for line in share.proc.stderr:
            found = _TUNNEL_URL.search(line)
            url = url or (found and found[0])
            # the address is printed before it works; a friend who opened it then would get an error page
            if url and "Registered tunnel connection" in line and not offered:
                offered = True
                threading.Thread(target=_offer, args=(share, url), daemon=True, name="share-dns").start()
        if not share.stopped:
            raise ShareError("The share link closed. Check the internet connection, then make a new one." if share.url else
                             "Cloudflare didn't give out a link. Check the internet connection and try again.")
    except (ShareError, OSError) as e:
        share.url, share.error, share.state = None, str(e), "failed"
        print(f"\n  Sharing: {e}\n", flush=True)
