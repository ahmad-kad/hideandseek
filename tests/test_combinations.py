"""Cards and rules together: every pair of curses, every powerup in every situation, and long random
rounds under every mix of lobby settings. After each move the table must still add up."""
import itertools
import json
import random
from dataclasses import asdict

import pytest

from hideseek.data.cards import CURSES, EXPANSION_CURSES, card_defs
from hideseek.engine import GameError
from hideseek.views import view_for

from .test_engine import hider_pid, new_game, to_seeking
from .test_everything_once import ALL_POWERUPS, ask, table
from .test_weather import east_warmer_grid

ALL_CURSES = {**CURSES, **EXPANSION_CURSES}


def state(g):
    return repr((asdict(g.round), g.rng.getstate(), g.phase, g.totals, len(g.log)))


def attempt(g, pid, cmd, now):
    """Play it if the rules allow. A refusal must leave no trace."""
    before = state(g)
    try:
        g.handle(pid, cmd, now)
        return True
    except GameError as e:
        assert state(g) == before, f"refused ({e}) but changed the game: {cmd}"
        return False


def check(g, now, cards=None):
    r = g.round
    for key, hand in r.hands.items():
        deck = r.decks[next(iter(r.decks)) if len(r.decks) == 1 else key]
        held = len(hand.cards) + sum(len(p["cards"]) for p in hand.pending)
        uids = [c["uid"] for c in hand.cards]
        assert len(uids) == len(set(uids))
        if cards and len(r.hands) == len(r.decks):
            assert held + len(deck.draw) + len(deck.discard) == cards[key], "a card appeared or vanished"
    for team in r.matchups:
        blocking = [c for c in r.curses.values() if c["target"] == team and c["blocks"] and c["status"] in ("active", "proof")]
        assert len(blocking) <= 1, [c["name"] for c in blocking]
    for lock, aid in r.locks.items():
        assert r.asks[aid]["status"] == "open" and r.asks[aid]["lock_key"] == lock
    for p in (g.host_id, hider_pid(g), *(g.teams[t]["players"][0] for t in r.matchups)):
        json.dumps(view_for(g, p, now), allow_nan=False)


def cast(g, card, target, defs, rng=random):
    """The command a person would send for this curse, paying from whatever is in hand."""
    hand = g.round.hands[g.round.matchups[target].hand_key]
    cost = defs[card["def"]]["cost"]
    others = [c for c in hand.cards if c["uid"] != card["uid"]]
    want = cost.get("type") or ("time_bonus" if cost["kind"] == "discard_bonus_minutes" else None)
    pays = [c["uid"] for c in others if not want or defs[c["def"]]["type"] == want]
    n = {"discard": cost.get("n"), "discard_type": 1, "discard_bonus_minutes": len(pays)}.get(cost["kind"], 0)
    by_cat = {q["category"]: q["id"] for q in g.catalog()}
    return {"type": "play", "uid": card["uid"], "target": target, "uids": pays[:n], "cost_confirmed": True,
            "bans": rng.sample(sorted(by_cat.values()), 3)}


@pytest.mark.parametrize("first", ALL_CURSES)
def test_every_pair_of_curses(first):
    g, now, hand = table()
    r, defs = g.round, g.defs()
    target = r.seekers[0]
    seeker, hider = g.teams[target]["players"][0], hider_pid(g)
    r.positions.pop(target, None)                      # position costs fall back to the hider's word
    for second in ALL_CURSES:
        r.curses.clear()
        for kind in (first, second):
            hand.cards = [{"uid": g._next("t"), "def": d} for d in (kind, "tb_blue", "tb_red", "veto", "veto")]
            blocked = any(c["blocks"] and c["status"] == "active" for c in r.curses.values())
            ok = attempt(g, hider, cast(g, hand.cards[0], target, defs), now)
            assert ok == (not (blocked and defs[kind]["blocks"])), (first, second)
            check(g, now)
        for c in list(r.curses.values()):
            if c["status"] == "active" and c["blocks"]:
                g.handle(seeker, {"type": "curse_proof", "curse": c["id"]}, now)
                g.handle(hider, {"type": "curse_resolve", "curse": c["id"], "accept": True}, now)
        assert not g._blocked(r, target, "questions") and not g._blocked(r, target, "transit")
        r.books[r.matchups[target].book_key]["banned"].clear()


@pytest.mark.parametrize("kind", ALL_POWERUPS)
@pytest.mark.parametrize("situation", ["quiet", "question open", "clock ran out", "cursed", "hand full", "photo pause", "moving", "end game"])
def test_every_powerup_in_every_situation(kind, situation):
    g, now, hand = table([kind, "tb_red", "tb_blue", "veto"])
    r, hider = g.round, hider_pid(g)
    target = r.seekers[0]
    if situation in ("question open", "clock ran out"):
        now = ask(g, now)["deadline"] + 1 if situation == "clock ran out" else (ask(g, now) and now)
        g.tick(now)
    elif situation == "cursed":
        hand.cards += [{"uid": "k", "def": "overflowing_chalice"}, {"uid": "k2", "def": "tb_red"}]
        g.handle(hider, {"type": "play", "uid": "k", "target": target, "uids": ["k2"]}, now)
    elif situation == "hand full":
        hand.cards += [{"uid": f"f{i}", "def": "tb_red"} for i in range(hand.limit - len(hand.cards))]
    elif situation == "photo pause":
        g.handle(hider, {"type": "photo_pause"}, now)
    elif situation == "moving":
        hand.cards.append({"uid": "mv", "def": "move"})
        g.handle(hider, {"type": "play", "uid": "mv"}, now)
        hand.cards = [{"uid": f"u{i}", "def": d} for i, d in enumerate([kind, "tb_red", "tb_blue", "veto"])]
    elif situation == "end game":
        g.handle(hider, {"type": "enter_zone", "team": target}, now)
    open_ask = next((a["id"] for a in r.asks.values() if a["status"] == "open"), None)
    cmd = {"type": "play", "uid": "u0", "ask": open_ask, "target": "u1",
           "uids": ["u1", "u2", "u3"][:g.defs()[kind].get("discard", 0)]}
    ok = attempt(g, hider, cmd, now)
    allowed = {"veto": open_ask, "randomize": open_ask, "move": situation not in ("moving", "end game")}.get(kind, True)
    assert ok == bool(allowed)
    check(g, now)
    g.tick(now + 1)
    check(g, now + 1)


def test_randomize_never_carries_the_old_question_along():
    """Not a custom radar's distance, nor a weather question the server took no reading for."""
    for qid, extra in (("radar.custom", {"distance": "1km"}), ("measuring.rail_station", {})):
        for seed in range(8):
            g, now, _ = table(["randomize"], seed=seed)
            old = ask(g, now, qid, **extra)
            g.handle(hider_pid(g), {"type": "play", "uid": "u0", "ask": old["id"]}, now)
            new = next(a for a in g.round.asks.values() if a["status"] == "open")
            assert not new["extra"] and new["q"].get("source") != "weather"
            check(g, now)


def test_overlapping_pauses_stop_the_clock_once():
    g, now, hand = table(["move"])
    r, hider = g.round, hider_pid(g)
    clock = g._matchup_elapsed(r, r.matchups[r.seekers[0]], now)
    g.handle(hider, {"type": "photo_pause"}, now)
    g.handle(hider, {"type": "play", "uid": "u0"}, now + 60)
    end = r.move_until
    g.handle(hider, {"type": "photo_pause"}, now + 120)
    g.tick(end)
    assert g._matchup_elapsed(r, r.matchups[r.seekers[0]], end + 500) == pytest.approx(clock + 500)


MIXES = [dict(zip(("preset", "size", "units", "travel_mode", "scoring"), m)) for m in
         itertools.product(("coalition", "shared_pressure", "three_hunts"), ("small", "medium", "large"), ("us", "metric"),
                           ("transit", "car", "foot"), ("mean",))]


@pytest.mark.parametrize("i", range(len(MIXES)))
def test_long_random_rounds_under_every_mix_of_settings(i):
    rng = random.Random(i)
    extra = {"packs": rng.choice([[], ["expansion_1"]]), "weather_questions": rng.random() < .5,
             "extra_questions": rng.random() < .5, "infra_questions": rng.random() < .5, "teams": rng.choice([2, 3, 4]),
             "repeat_limit": rng.choice([None, 1, 2])}
    g = new_game(seed=i, **MIXES[i], **extra)
    now = to_seeking(g)
    r, defs, hider = g.round, g.defs(), hider_pid(g)
    grid = east_warmer_grid(g.snap)
    everything = list(card_defs(extra["packs"]))
    for h in r.hands.values():                         # a rich hand, so cards meet each other often
        h.cards = [{"uid": g._next("t"), "def": d} for d in rng.sample(everything, 6)]
    cards = {k: len(h.cards) + sum(len(p["cards"]) for p in h.pending) + len(d.draw) + len(d.discard)
             for k, h in r.hands.items() for d in [r.decks[k if k in r.decks else next(iter(r.decks))]]}
    stations = list(g.snap.stations.values())
    done = 0
    for _ in range(140):
        now += rng.choice([1, 20, 90, 400])
        g.tick(now)
        if r.state != "seeking" or g.round is not r:
            break
        team = rng.choice(list(r.matchups))
        seeker, hand = g.teams[team]["players"][0], r.hands[r.matchups[team].hand_key]
        move = rng.random()
        if move < .15:
            s = rng.choice(stations)
            done += attempt(g, seeker, {"type": "set_position", "lon": s["lon"], "lat": s["lat"]}, now)
        elif move < .40:
            q = rng.choice(g.catalog())
            if q["category"] == "thermometer":
                attempt(g, seeker, {"type": "thermo_start"}, now)
            done += attempt(g, seeker, {"type": "ask", "qid": q["id"], "distance": "2km",
                                        **({"weather": grid} if q.get("source") == "weather" else {})}, now)
        elif move < .55:
            for a in [a for a in r.asks.values() if a["status"] == "open"][:1]:
                done += attempt(g, hider, {"type": "answer", "ask": a["id"]}, now)
        elif move < .65:
            for p in hand.pending[:1]:
                keep = [c["uid"] for c in p["cards"][:p["keep"]]]
                over = max(0, len(keep) - (hand.limit - len(hand.cards)))
                done += attempt(g, hider, {"type": "keep", "draw": p["id"], "uids": keep, "replace": [c["uid"] for c in hand.cards][:over]}, now)
        elif move < .92 and hand.cards:
            c = rng.choice(hand.cards)
            others = [x["uid"] for x in hand.cards if x is not c]
            cmd = (cast(g, c, team, defs, rng) if defs[c["def"]]["type"] == "curse" else
                   {"type": "play", "uid": c["uid"], "ask": next((a["id"] for a in r.asks.values() if a["status"] == "open"), None),
                    "target": others[0] if others else None, "uids": others[:defs[c["def"]].get("discard", 0)]})
            done += attempt(g, hider, cmd, now)
        else:
            for c in [c for c in r.curses.values() if c["status"] in ("active", "proof")][:1]:
                who = g.teams[c["target"]]["players"][0]
                attempt(g, who, {"type": "curse_proof", "curse": c["id"]}, now)
                attempt(g, hider, {"type": "curse_resolve", "curse": c["id"], "accept": rng.random() < .8}, now)
            for c in [c for c in r.curses.values() if c["bonus_min"]][:1]:
                attempt(g, hider, {"type": "curse_bonus", "curse": c["id"]}, now)
        check(g, now, cards)
    assert done > 15
    for key, carves in r.carves.items():               # honest answers never rule the hider out
        if r.state == "seeking" and not r.old_commits and not r.move_until:
            assert g.carved(r, key, carves).buffer(60).contains(g.hider_point(r))
