"""Command log: quiet position runs keep one row per player, and the log stays replayable."""
from types import SimpleNamespace

from hideseek.hub import QuietMoves
from hideseek.store import Store

MOVE = {"type": "set_position", "lon": 0.0, "lat": 0.0}


def apply(game, quiet, pid, cmd, seq, logs=0, ticks=0):
    """Pretend the engine handled `cmd`: one version bump, plus any tick effects and log lines."""
    v0, n0 = game.version, len(game.log)
    game.version += 1 + ticks
    game.log.extend(["line"] * logs)
    return quiet.note(game, pid, cmd, v0, n0, seq)


def test_each_player_keeps_only_their_latest_quiet_move():
    g, q = SimpleNamespace(version=0, log=[]), QuietMoves()
    assert apply(g, q, "a", MOVE, 1) is None
    assert apply(g, q, "b", MOVE, 2) is None
    assert apply(g, q, "a", MOVE, 3) == 1          # interleaved players still collapse
    assert apply(g, q, "b", MOVE, 4) == 2


def test_anything_else_happening_ends_the_run():
    g, q = SimpleNamespace(version=0, log=[]), QuietMoves()
    apply(g, q, "a", MOVE, 1)
    assert apply(g, q, "a", {"type": "ask"}, 2) is None
    assert apply(g, q, "a", MOVE, 3) is None       # the ask sits between the moves: keep both
    g.version += 1                                 # a tick fired between rows
    assert apply(g, q, "a", MOVE, 4) is None
    assert apply(g, q, "a", MOVE, 5, logs=1) is None   # a zone warning is not quiet
    assert apply(g, q, "a", MOVE, 6) is None


def test_superseded_rows_are_replaced_in_one_commit(tmp_path):
    s = Store(tmp_path / "t.db")
    s.create_lobby("L", "n", "h", "tok", False, 1, 0.0)
    s.append("L", 1, 1.0, "a", MOVE)
    s.append("L", 2, 2.0, "a", {**MOVE, "lon": 1.0}, replaces=1)
    assert [(seq, cmd["lon"]) for seq, _, _, cmd in s.commands("L")] == [(2, 1.0)]
    s.drop("L", [2])
    assert s.commands("L") == []
