"""Set up and run the game with one command:  python3 start.py

    python3 start.py --share      also open an https link that friends anywhere can use

"Start on Mac" and "Start on Windows" run this with a double-click. The first run makes .venv and
installs what the server needs; later runs start straight away. Needs only the standard library, and
parses on old Pythons so they get a clear message.
"""
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
VENV = os.path.join(ROOT, ".venv")
PYTHON = os.path.join(VENV, "Scripts", "python.exe") if os.name == "nt" else os.path.join(VENV, "bin", "python")
REQUIREMENTS = os.path.join(ROOT, "requirements-docker.txt")
STAMP = os.path.join(VENV, ".hideseek-installed")
OLDEST = (3, 11)
PORTS = range(8000, 8010)


def new_enough_python():
    """This Python, or a newer one installed beside it (macOS ships 3.9 as python3)."""
    if sys.version_info >= OLDEST:
        return sys.executable
    for minor in range(14, OLDEST[1] - 1, -1):
        found = shutil.which("python3.%d" % minor)
        if found:
            return found
    sys.exit("Hide X Hunt needs Python 3.11 or newer; this is %d.%d. Get it from https://www.python.org/downloads/"
             % sys.version_info[:2])


def install():
    """Create .venv and install, unless this exact requirements file is already installed."""
    with open(REQUIREMENTS, "rb") as f:
        wanted = hashlib.sha256(f.read()).hexdigest()
    if os.path.exists(STAMP) and os.path.exists(PYTHON):
        with open(STAMP) as f:
            if f.read() == wanted:
                return
    print("Setting up (first run or new requirements; takes a minute or two and needs the internet)...", flush=True)
    if not os.path.exists(PYTHON):
        subprocess.check_call([new_enough_python(), "-m", "venv", VENV])
    subprocess.check_call([PYTHON, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", REQUIREMENTS])
    with open(STAMP, "w") as f:
        f.write(wanted)


def is_our_game(port):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/health" % port, timeout=2) as res:
            return "lobbies" in json.load(res)
    except (OSError, ValueError, TypeError):
        return False


def is_free(port):
    with socket.socket() as s:
        s.settimeout(1)
        if s.connect_ex(("127.0.0.1", port)) == 0:       # Windows can let two programs bind one port
            return False
    with socket.socket() as s:
        try:
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def choose_port():
    """The usual port, or the next one when another program has it. A game already running is reopened."""
    if "PORT" not in os.environ:
        found = next((p for p in PORTS if is_our_game(p)), None) or next((p for p in PORTS if is_free(p)), PORTS[0])
        os.environ["PORT"] = str(found)


def main():
    try:
        install()
        choose_port()
        sys.exit(subprocess.call([PYTHON, "-m", "hideseek", "--open"] + sys.argv[1:], cwd=ROOT))
    except subprocess.CalledProcessError:
        sys.exit("Setup didn't finish. Check that this computer is online, then start again.\n"
                 "If it keeps failing, delete the .venv folder next to this file and try once more.")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
