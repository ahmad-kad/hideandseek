"""python -m hideseek  -> serves the game on http://localhost:8000

HIDESEEK_ADMIN_PORT, when set to a different port, opens a second listener on the
same process. Docker publishes that port on this computer only, so map edits stay
on the host even though the container cannot see which caller is local.
"""
import copy
import os
import socket

import uvicorn
from uvicorn.config import LOGGING_CONFIG


def _port(name: str, default: str) -> int:
    return int(os.environ.get(name, default))


def _admin_port(public: int) -> int | None:
    raw = os.environ.get("HIDESEEK_ADMIN_PORT", "").strip()
    if not raw:
        return None
    port = int(raw)
    if port == public or not 1 <= port <= 65535:
        raise SystemExit("HIDESEEK_ADMIN_PORT must be a port other than PORT")
    return port


def _listen(host: str, port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((host, port))
    sock.set_inheritable(True)
    return sock


if __name__ == "__main__":
    # the game's own logger (startup timings, replay notes) prints alongside uvicorn's
    log_config = copy.deepcopy(LOGGING_CONFIG)
    log_config["loggers"]["hideseek"] = {"handlers": ["default"], "level": "INFO", "propagate": False}
    host = os.environ.get("HOST", "0.0.0.0")
    port = _port("PORT", "8000")
    admin = _admin_port(port)
    if admin is None:
        uvicorn.run("hideseek.server:app", host=host, port=port, log_level="info", log_config=log_config)
    else:
        # One process, two sockets: lobbies live in memory, so the host port cannot be a second server.
        config = uvicorn.Config("hideseek.server:app", host=host, port=port, log_level="info", log_config=log_config)
        uvicorn.Server(config).run(sockets=[_listen(host, port), _listen(host, admin)])
