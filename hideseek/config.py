"""Every environment setting the server reads, in one place. All are optional.

`HIDESEEK_ADMIN_PORT` and `HIDESEEK_ADMIN` are read when used; the rest are read once at import.
"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB_DIST = ROOT / "web" / "dist"

HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8000"))
DB_PATH = os.environ.get("HIDESEEK_DB", str(ROOT / "hideseek.db"))
# Docker's published port hides each guest's address, so rate limits there cover all guests together.
IN_DOCKER = os.environ.get("HIDESEEK_DOCKER") == "1"

PUBLIC_URL = os.environ.get("HIDESEEK_PUBLIC_URL", "").rstrip("/") or None     # the address to put in invites

VAPID_KEY = os.environ.get("HIDESEEK_VAPID_KEY")          # Web Push key file; default: .vapid.pem beside the database
VAPID_SUBJECT = os.environ.get("HIDESEEK_VAPID_SUBJECT", "mailto:hideseek@localhost")

OSRM_URL = os.environ.get("HIDESEEK_OSRM", "https://router.project-osrm.org")    # bot road routes; "" turns them off
OVERPASS_URL = os.environ.get("HIDESEEK_OVERPASS")        # an OpenStreetMap mirror to try before the built-in list
ATP_ZIP = os.environ.get("HIDESEEK_ATP_ZIP")              # an All the Places output.zip, for the card maker


def admin_secret() -> str:
    """Lets a caller on another computer change maps, sent as the X-Hideseek-Admin header."""
    return os.environ.get("HIDESEEK_ADMIN", "")


def admin_port() -> int | None:
    """A second listener for the host only. Docker publishes it on localhost, because the container
    cannot see which caller is on this computer."""
    raw = os.environ.get("HIDESEEK_ADMIN_PORT", "").strip()
    if not raw:
        return None
    port = int(raw)
    if port == PORT or not 1 <= port <= 65535:
        raise SystemExit("HIDESEEK_ADMIN_PORT must be a port other than PORT")
    return port
