import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# hideseek.server opens its database at import; point it at a scratch file so test lobbies
# never land in (and replay from) the real hideseek.db.
_scratch = tempfile.mkdtemp(prefix="hideseek-tests-")
atexit.register(shutil.rmtree, _scratch, ignore_errors=True)
os.environ["HIDESEEK_DB"] = os.path.join(_scratch, "test.db")
# Bots on real maps would otherwise route through the public OSRM server: slow and not repeatable.
os.environ["HIDESEEK_OSRM"] = ""
