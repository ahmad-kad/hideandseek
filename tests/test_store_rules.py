import sqlite3

from hideseek.engine import RULES_VERSION
from hideseek.store import Store


def test_lobbies_saved_before_rules_versions_replay_under_rules_1(tmp_path):
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE lobbies (id TEXT PRIMARY KEY, name TEXT, host_name TEXT, host_token TEXT, "
               "sandbox INTEGER, seed INTEGER, created REAL, clock_t REAL, speed REAL)")
    db.execute("INSERT INTO lobbies VALUES ('old00001','t','Host','tok',1,7,0.0,0.0,1.0)")
    db.commit()
    db.close()

    store = Store(path)
    store.create_lobby("new00001", "t", "Host", "tok", True, 8, 0.0, rules=RULES_VERSION)
    rules = {row[0]: row[-1] for row in store.lobbies()}
    assert rules == {"old00001": 1, "new00001": RULES_VERSION}
