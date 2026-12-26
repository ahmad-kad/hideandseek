import pytest

from hideseek.engine import GameError

from .test_engine import _ask, hider_pid, new_game, to_seeking


def _answer_each_seeker(g, t):
    """One radar question per seeker team, answered in turn. Returns pending draws after each answer."""
    hand = g.round.hands["shared"]
    seen = []
    for i, team in enumerate(g.round.seekers):
        a = _ask(g, "radar.1609", t + 10 * i, team)
        g.handle(hider_pid(g), {"type": "answer", "ask": a["id"]}, t + 10 * i + 5)
        seen.append(len(hand.pending))
    return seen


def test_split_pays_one_hunts_worth_across_parallel_hunts():
    g = new_game(preset="shared_pressure")
    assert g.settings["shared_income"] == "split"
    assert len(g.round.seekers) == 3
    assert _answer_each_seeker(g, to_seeking(g)) == [0, 0, 1]


def test_full_pays_every_answer():
    g = new_game(preset="shared_pressure", bots=False)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"shared_income": "full"}}, 0)
    g.handle(g.host_id, {"type": "add_bots", "per_team": 1}, 0)
    g.handle(g.host_id, {"type": "join_team", "team": None}, 0)
    g.handle(g.host_id, {"type": "start"}, 0)
    assert _answer_each_seeker(g, to_seeking(g)) == [1, 2, 3]


def test_global_lock_ignores_split():
    """One question at a time already limits what a coalition's shared hand earns."""
    g = new_game(bots=False)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"shared_income": "split"}}, 0)
    g.handle(g.host_id, {"type": "add_bots", "per_team": 1}, 0)
    g.handle(g.host_id, {"type": "join_team", "team": None}, 0)
    g.handle(g.host_id, {"type": "start"}, 0)
    t = to_seeking(g)
    a = _ask(g, "radar.1609", t)
    g.handle(hider_pid(g), {"type": "answer", "ask": a["id"]}, t + 5)
    assert len(g.round.hands["shared"].pending) == 1


def test_bad_shared_income_rejected():
    g = new_game(bots=False)
    with pytest.raises(GameError):
        g.handle(g.host_id, {"type": "update_settings", "settings": {"shared_income": "half"}}, 0)
