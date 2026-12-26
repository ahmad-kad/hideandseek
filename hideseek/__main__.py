"""python -m hideseek  -> serves the game on http://localhost:8000 (settings: see config.py)"""
import copy
import socket

import uvicorn
from uvicorn.config import LOGGING_CONFIG

from .config import HOST, PORT, admin_port

WS_MAX_BYTES = 1024 * 1024


def _listen(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((HOST, port))
    sock.set_inheritable(True)
    return sock


def main() -> None:
    # the game's own logger (startup timings, replay notes) prints alongside uvicorn's
    log_config = copy.deepcopy(LOGGING_CONFIG)
    log_config["loggers"]["hideseek"] = {"handlers": ["default"], "level": "INFO", "propagate": False}
    server = uvicorn.Server(uvicorn.Config("hideseek.server:app", host=HOST, port=PORT, log_level="info",
                                           log_config=log_config, ws_max_size=WS_MAX_BYTES))
    # One process, one or two sockets: lobbies live in memory, so the host port cannot be a second server.
    server.run(sockets=[_listen(p) for p in (PORT, admin_port()) if p])


if __name__ == "__main__":
    main()
