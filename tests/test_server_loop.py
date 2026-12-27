"""Server loop tiers: watched or bot games tick every beat, unwatched games round-robin slowly."""
from types import SimpleNamespace

from hideseek.hub import SLOW_EVERY, Hub


def lobby(phase="playing", sockets=(), bots=False, slot=0):
    players = {"p1": SimpleNamespace(is_bot=False), "p2": SimpleNamespace(is_bot=bots)}
    return SimpleNamespace(game=SimpleNamespace(phase=phase, players=players), sockets=dict.fromkeys(sockets), slot=slot)


def test_watched_and_bot_games_tick_every_beat():
    assert all(Hub._due(lobby(sockets=["ws"]), b) for b in range(SLOW_EVERY))
    assert all(Hub._due(lobby(bots=True), b) for b in range(SLOW_EVERY))


def test_unwatched_games_tick_once_per_slow_cycle_on_their_own_beat():
    beats = [b for b in range(3 * SLOW_EVERY) if Hub._due(lobby(slot=4), b)]
    assert len(beats) == 3 and all((b + 4) % SLOW_EVERY == 0 for b in beats)
    other = [b for b in range(SLOW_EVERY) if Hub._due(lobby(slot=5), b)]
    assert other and other[0] not in beats


def test_games_that_are_not_running_never_tick():
    assert not any(Hub._due(lobby(phase="lobby", sockets=["ws"], bots=True), b) for b in range(SLOW_EVERY))
