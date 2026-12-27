"""Give the mounted game data to the unprivileged user, then start the server."""
import os
import sys

APP_UID = 10001
APP_GID = 10001


def _own(path: str) -> None:
    if not os.path.exists(path):
        return
    for root, dirs, files in os.walk(path):
        os.chown(root, APP_UID, APP_GID)
        for name in dirs + files:
            os.chown(os.path.join(root, name), APP_UID, APP_GID)


def main() -> None:
    if os.getuid() == 0:
        _own("/data")
        _own("/app/hideseek/maps")
        os.setgid(APP_GID)
        os.setuid(APP_UID)
    os.execvp(sys.executable, [sys.executable, "-m", "hideseek"])


if __name__ == "__main__":
    main()
