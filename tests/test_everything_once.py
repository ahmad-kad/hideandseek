"""Every card, question and player command, used once the way a person would.

Bots never play most powerups, ask thermometer or photo questions, or press the lobby buttons, so
their games alone leave those untried."""
import json
import random
import re
from pathlib import Path

import pytest
from shapely.geometry import Point

from hideseek.data.cards import CURSES, EXPANSION_CURSES, EXPANSION_POWERUPS, POWERUPS
from hideseek.engine import Game
from hideseek.views import view_for

from .test_engine import hider_pid, new_game, seeker_pid, to_seeking
from .test_weather import east_warmer_grid

ALL_CURSES, ALL_POWERUPS = {**CURSES, **EXPANSION_CURSES}, {**POWERUPS, **EXPANSION_POWERUPS}
SETTINGS = {"packs": ["expansion_1"], "size": "large", "extra_questions": True, "weather_questions": True}
used: set[str] = set()


@pytest.fixture(autouse=True)
def note_commands(monkeypatch):
    real = Game.handle

    def handle(self, pid, cmd, now):
        real(self, pid, cmd, now)
        used.add(cmd["type"])
        sent.append((pid, cmd, now))
    sent: list = []
    monkeypatch.setattr(Game, "handle", handle)
    return sent


def everyone_can_look(g, now):
    for p in g.players:
        json.dumps(view_for(g, p, now), allow_nan=False)


def table(cards=(), **settings):  # also used by test_combinations
    """A round under way with these cards in the hider's hand, and the hand itself."""
    g = new_game(**{**SETTINGS, **settings})
    now = to_seeking(g)
    hand = next(iter(g.round.hands.values()))
    hand.cards = [{"uid": f"u{i}", "def": d} for i, d in enumerate(cards)]
    return g, now, hand


def ask(g, now, qid="radar.1609", **extra):
    g.handle(seeker_pid(g), {"type": "ask", "qid": qid, **extra}, now)
    return next(a for a in g.round.asks.values() if a["status"] == "open")


@pytest.mark.parametrize("kind", [k for k in ALL_POWERUPS if "draw" in ALL_POWERUPS[k]])
def test_draw_powerups(kind):
    d = ALL_POWERUPS[kind]
    g, now, hand = table([kind, "tb_red", "tb_red", "tb_red"])
    limit, n = hand.limit, d.get("discard", 0)
    g.handle(hider_pid(g), {"type": "play", "uid": "u0", "uids": [f"u{i + 1}" for i in range(n)]}, now)
    assert len(hand.cards) == 3 - n + d["draw"] and hand.limit == limit + d.get("expand", 0)
    everyone_can_look(g, now)


def test_veto_randomize_and_duplicate():
    g, now, hand = table(["veto", "randomize", "duplicate", "tb_blue"])
    first = ask(g, now)
    g.handle(hider_pid(g), {"type": "play", "uid": "u0", "ask": first["id"]}, now)
    assert first["status"] == "vetoed" and not g.round.locks
    second = ask(g, now, next(q["id"] for q in g.catalog() if q["category"] == "radar" and q["distance"] and q["id"] != "radar.1609"))
    g.handle(hider_pid(g), {"type": "play", "uid": "u1", "ask": second["id"]}, now)
    swapped = next(a for a in g.round.asks.values() if a["status"] == "open")
    assert second["status"] == "randomized" and swapped["q"]["category"] == "radar" and swapped["qid"] != second["qid"]
    g.handle(hider_pid(g), {"type": "answer", "ask": swapped["id"]}, now)
    g.handle(hider_pid(g), {"type": "play", "uid": "u2", "target": "u3"}, now)
    assert [c["def"] for c in hand.cards] == ["tb_blue", "tb_blue"]
    everyone_can_look(g, now)


def test_move_to_a_new_zone():
    g, now, hand = table(["move", "tb_red"])
    old = g.round.commit["station"]
    new = next(s for s in g.snap.stations if s != old)
    g.handle(hider_pid(g), {"type": "play", "uid": "u0"}, now)
    assert not hand.cards and g._global_pause(g.round) == "move"
    everyone_can_look(g, now)
    g.handle(hider_pid(g), {"type": "commit_station", "station": new}, now + 60)
    g.tick(g.round.move_until or now + 61)
    assert g.round.commit["station"] == new and not g._global_pause(g.round)


@pytest.mark.parametrize("kind", ALL_CURSES)
def test_every_curse_can_be_cast_proved_and_lifted(kind):
    cost = ALL_CURSES[kind]["cost"]
    g, now, hand = table([kind, "tb_red", "tb_red", "tb_blue", "veto", "tb_red"])
    r, defs, hider, seeker = g.round, g.defs(), hider_pid(g), seeker_pid(g)
    far = max((s for s in g.snap.stations.values()), key=lambda s: g.snap.pt(s["lon"], s["lat"]).distance(g.hider_point(r)))
    where = (far["lon"], far["lat"])
    if cost["kind"] == "seekers_far":
        where = (far["lon"] + 1.5, far["lat"])
    if cost["kind"] == "seekers_near_water":
        where = g.snap.ll((g.snap.water + g.snap.coastline)[0].representative_point())
    g.handle(seeker, {"type": "set_position", "lon": where[0], "lat": where[1]}, now)
    pays = [c["uid"] for c in hand.cards[1:] if cost["kind"] != "discard_type" or defs[c["def"]]["type"] == cost["type"]]
    if cost["kind"] == "discard_bonus_minutes":
        pays = [c["uid"] for c in hand.cards if defs[c["def"]]["type"] == "time_bonus"]
    elif cost["kind"] in ("discard", "discard_type"):
        pays = pays[:cost.get("n", 1)]
    g.handle(hider, {"type": "play", "uid": "u0", "target": g.team_of(seeker), "cost_confirmed": True, "uids": pays,
                     "bans": list({q["category"]: q["id"] for q in g.catalog()}.values())[:3], "note": "a drawing"}, now)
    assert "u0" not in [c["uid"] for c in hand.cards]
    everyone_can_look(g, now)
    for c in [c for c in r.curses.values() if c["status"] == "active"]:
        g.handle(seeker, {"type": "curse_proof", "curse": c["id"], "note": "done"}, now)
        g.handle(hider, {"type": "curse_resolve", "curse": c["id"], "accept": False}, now)
        g.handle(seeker, {"type": "curse_proof", "curse": c["id"], "note": "done properly"}, now)
        g.handle(hider, {"type": "curse_resolve", "curse": c["id"], "accept": True}, now)
        assert c["status"] == "cleared"
    for c in [c for c in r.curses.values() if c["bonus_min"]]:
        g.handle(hider, {"type": "curse_bonus", "curse": c["id"]}, now)
    if ALL_CURSES[kind].get("effect") != "ban3":
        off = next((c["category"] for c in r.curses.values() if c.get("category")), None)
        ask(g, now, next(q["id"] for q in g.catalog() if q["category"] in {"radar", "photo"} - {off} and q.get("distance", 1)))


@pytest.mark.parametrize("map_id,travel", [("testville", "transit"), ("testville", "foot"), ("caltrain", "transit"), ("san_jose", "transit")])
def test_every_question_can_be_asked_and_never_rules_out_the_hider(map_id, travel, note_commands):
    g, now, hand = table(map_id=map_id, travel_mode=travel)
    r, rng, seeker, hider = g.round, random.Random(4), seeker_pid(g), hider_pid(g)
    grid, area = east_warmer_grid(g.snap), g.base_region()
    minx, miny, maxx, maxy = area.bounds

    def somewhere():
        while True:
            p = Point(rng.uniform(minx, maxx), rng.uniform(miny, maxy))
            if area.contains(p):
                return list(g.snap.ll(p))
    for q in g.catalog():
        cmd = {"type": "ask", "qid": q["id"], "pos": somewhere()}
        if q["category"] == "thermometer":
            end = g.snap.pt(*cmd["pos"])
            start = Point(end.x - 1.1 * q["distance"], end.y)
            g.handle(seeker, {"type": "thermo_start", "pos": list(g.snap.ll(start))}, now)
        if q["id"] == "radar.custom":
            cmd["distance"] = "1.5mi"
        if q.get("source") == "weather":
            cmd["weather"] = grid
        g.handle(seeker, cmd, now)
        a = next(a for a in r.asks.values() if a["status"] == "open")
        g.handle(hider, {"type": "answer", "ask": a["id"]}, now)
        assert a["status"] == "answered" and not a.get("audit"), q["id"]
        for draw in list(hand.pending):
            room = hand.limit - len(hand.cards)
            keep = [c["uid"] for c in draw["cards"][:draw["keep"]]]
            g.handle(hider, {"type": "keep", "draw": draw["id"], "uids": keep,
                             "replace": [c["uid"] for c in hand.cards][:max(0, len(keep) - room)]}, now)
        left = g.carved(r, "shared", r.carves["shared"])
        assert left.buffer(30).contains(g.hider_point(r)), f"{q['id']} ruled out the hider"
        now += 1
    assert {q["category"] for q in g.catalog()} >= {"matching", "measuring", "radar", "thermometer", "photo"}
    everyone_can_look(g, now)

    again = Game(g.id, "t", "Host", sandbox=True, seed=3)         # as after a restart
    for pid, cmd, t in list(note_commands):
        again.handle(pid, cmd, t)
    for p in g.players:
        assert json.dumps(view_for(again, p, now)) == json.dumps(view_for(g, p, now))


def test_the_buttons_no_bot_presses():
    g = new_game(bots=False, teams=2)
    host = g.host_id
    guest = g.add_player("Bo").id
    a, b = g.active_teams()
    g.handle(host, {"type": "join_team", "team": a}, 0)
    g.handle(guest, {"type": "join_team", "team": b}, 0)
    g.handle(guest, {"type": "rename_team", "name": "Night Owls"}, 0)
    for p in (host, guest):
        g.handle(p, {"type": "approve", "hash": g.settings_hash()}, 0)
        g.handle(p, {"type": "ready", "value": True}, 0)
    g.handle(host, {"type": "start"}, 0)                              # no force: the lobby really is ready
    g.handle(host, {"type": "admin_skip"}, 1)
    g.tick(2)
    r, hider, seeker = g.round, hider_pid(g), seeker_pid(g)
    assert r.state == "seeking" and g.teams[b]["name"] == "Night Owls"
    lon, lat = g.snap.raw["center"]
    g.handle(seeker, {"type": "set_position", "lon": lon, "lat": lat}, 3)
    box = [[lon, lat], [lon + .01, lat], [lon + .01, lat + .01], [lon, lat + .01], [lon, lat]]
    whole = g.region(r, "shared")["area_km2"]
    g.handle(seeker, {"type": "manual_carve", "polygon": {"type": "Polygon", "coordinates": [box]}}, 4)
    assert g.region(r, "shared")["area_km2"] < whole
    g.handle(seeker, {"type": "undo_carve"}, 5)
    assert g.region(r, "shared")["area_km2"] == whole
    g.handle(seeker, {"type": "annotate", "op": "add", "feature": {"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]}}}, 6)
    g.handle(hider, {"type": "photo_pause"}, 7)
    assert g._global_pause(r) == "photo"
    g.handle(hider, {"type": "photo_pause"}, 8)
    assert not g._global_pause(r)
    hand = next(iter(r.hands.values()))
    hand.cards = [{"uid": "x", "def": "veto"}]
    g.handle(hider, {"type": "discard", "uids": ["x"]}, 9)
    g.handle(host, {"type": "set_speed", "speed": 10}, 9)
    g.handle(hider, {"type": "enter_zone", "team": g.team_of(seeker)}, 10)
    g.handle(hider, {"type": "call", "team": g.team_of(seeker)}, 11)
    assert r.state == "over" and r.matchups[g.team_of(seeker)].found
    everyone_can_look(g, 12)
    g.handle(host, {"type": "end_game"}, 13)
    assert g.phase == "finished"
    everyone_can_look(g, 14)


def test_a_seeker_can_call_the_find():
    g, now, _ = table()
    g.handle(seeker_pid(g), {"type": "found"}, now)
    assert g.round.matchups[g.team_of(seeker_pid(g))].found


def test_nothing_was_left_out():
    """A new command fails here until something above uses it. Needs the whole file to have run."""
    source = "".join(p.read_text() for p in [Path("hideseek/engine.py"), *Path("hideseek/rules").glob("*.py")])
    assert set(re.findall(r"def cmd_(\w+)", source)) - used == set()
