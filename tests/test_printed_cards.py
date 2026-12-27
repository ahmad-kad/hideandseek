"""The base deck against the printed cards: (small, medium, large) wherever they differ by size."""
import pytest

from hideseek.data.cards import CURSES, POWERUPS, build_deck, card_defs
from hideseek.engine import Game, GameError
from hideseek.units import MI

from .test_engine import hider_pid, seeker_pid
from .test_everything_once import ask, table

SIZES = ("small", "medium", "large")
COSTS = {
    "discard 1": {"overflowing_chalice", "right_turn"},
    "discard 2": {"egg_partner", "hidden_hangman", "jammed_door", "urban_explorer"},
    "discard_type time_bonus": {"spotty_memory"},
    "discard_type powerup": {"lemon_phylactery"},
    "discard_hand": {"drained_brain"},
    "roll 5,6": {"endless_tumble"},
    "roll 2,4,6": {"gamblers_feet"},
    "free_question": {"impressionable_consumer"},
    "seekers_far": {"bridge_troll"},
    "seekers_near_water": {"water_weight"},
}
MINUTES = {"jammed_door": (30, 60, 180), "gamblers_feet": (20, 40, 60), "right_turn": (20, 40, 60)}
BONUS = {"water_weight": (30, 30, 60), "egg_partner": (30, 45, 60), "lemon_phylactery": (30, 45, 60),
         "travel_agent": (30, 45, 60), "endless_tumble": (10, 20, 30)}


def cost_name(c):
    detail = c.get("n") or c.get("type") or ",".join(map(str, c.get("fail_on", [])))
    return f"{c['kind']} {detail}".strip()


def test_deck_is_55_time_bonuses_21_powerups_and_24_curses():
    assert build_deck([], [])[1]["composition"] == {"time_bonus": 55, "powerup": 21, "curse": 24}
    assert {k: v["count"] for k, v in POWERUPS.items()} == {
        "veto": 4, "randomize": 4, "duplicate": 2, "discard1draw2": 4, "discard2draw3": 4, "draw1expand1": 2, "move": 1}


@pytest.mark.parametrize("i,size", enumerate(SIZES))
def test_costs_lengths_and_bonuses(i, size):
    defs = card_defs([], size=size)
    for name, cards in COSTS.items():
        assert {k for k in CURSES if cost_name(defs[k]["cost"]) == name} == cards
    assert {k: defs[k]["duration_min"] for k in CURSES if defs[k]["duration_min"]} == {k: v[i] for k, v in MINUTES.items()}
    assert {k: defs[k]["bonus_min"] for k in CURSES if defs[k].get("bonus_min")} == {k: v[i] for k, v in BONUS.items()}
    assert defs["bridge_troll"]["cost"]["meters"][size] == (1, 5, 30)[i] * MI
    assert f"{(10, 20, 60)[i]} min" in defs["move"]["text"]
    assert not any("[" in d.get("text", "") for d in defs.values())


def test_a_slip_pays_the_hider_once():
    g, now, _ = table(["lemon_phylactery", "veto"], size="medium")
    r, hider, team = g.round, hider_pid(g), g.team_of(seeker_pid(g))
    g.handle(hider, {"type": "play", "uid": "u0", "target": team, "uids": ["u1"]}, now)
    cid = next(iter(r.curses))
    with pytest.raises(GameError):
        g.handle(seeker_pid(g), {"type": "curse_bonus", "curse": cid}, now)
    g.handle(hider, {"type": "curse_bonus", "curse": cid}, now)
    with pytest.raises(GameError):
        g.handle(hider, {"type": "curse_bonus", "curse": cid}, now)
    g.handle(seeker_pid(g), {"type": "found"}, now + 600)
    assert r.result["matchups"][team]["bonus_s"] == 45 * 60


def test_free_question_pays_nothing_and_only_once():
    g, now, hand = table(["impressionable_consumer"])
    r, hider, seeker = g.round, hider_pid(g), seeker_pid(g)
    g.handle(hider, {"type": "play", "uid": "u0", "target": g.team_of(seeker)}, now)
    cid = next(iter(r.curses))
    g.handle(seeker, {"type": "curse_proof", "curse": cid}, now)
    g.handle(hider, {"type": "curse_resolve", "curse": cid, "accept": True}, now)
    for qid, draws in (("radar.1609", 0), ("radar.402", 1)):
        g.handle(hider, {"type": "answer", "ask": ask(g, now, qid)["id"]}, now)
        assert len(hand.pending) == draws


def test_spotty_memory_switches_a_category_off_until_the_next_question():
    g, now, _ = table(["spotty_memory", "tb_red"])
    r, hider, seeker = g.round, hider_pid(g), seeker_pid(g)
    g.handle(hider, {"type": "play", "uid": "u0", "uids": ["u1"], "target": g.team_of(seeker)}, now)
    curse, seen = next(iter(r.curses.values())), set()
    for _ in range(12):
        off = curse["category"]
        seen.add(off)
        with pytest.raises(GameError, match="switched off"):
            ask(g, now, next(q["id"] for q in g.catalog() if q["category"] == off))
        g.handle(hider, {"type": "answer", "ask": ask(g, now, "radar.1609" if off != "radar" else "photo.sky")["id"]}, now)
    assert len(seen) > 2


@pytest.mark.parametrize("kind", ["egg_partner", "lemon_phylactery", "move"])
def test_not_in_the_end_game(kind):
    g, now, hand = table([kind, "veto", "veto"])
    hider, seeker = hider_pid(g), seeker_pid(g)
    g.handle(hider, {"type": "enter_zone", "team": g.team_of(seeker)}, now)
    with pytest.raises(GameError, match="end game"):
        g.handle(hider, {"type": "play", "uid": "u0", "target": g.team_of(seeker), "uids": ["u1"]}, now)
    assert len(hand.cards) == 3


@pytest.mark.parametrize("size,minutes", [("small", 10), ("medium", 20), ("large", 60)])
def test_move_time(size, minutes):
    g, now, _ = table(["move"], size=size)
    g.handle(hider_pid(g), {"type": "play", "uid": "u0"}, now)
    assert g.round.move_until == now + 60 * minutes


def test_games_saved_before_this_keep_their_cards():
    g = Game("abcdef12", "t", "Host", sandbox=True, seed=3, rules=4)
    d = g.defs()
    assert d["spotty_memory"]["duration_min"] == 60 and d["gamblers_feet"]["cost"]["fail_on"] == [4, 5, 6]
    assert d["lemon_phylactery"]["cost"] == {"kind": "discard", "n": 1} and not d["lemon_phylactery"]["blocks"]
