"""A command is either carried out or refused with nothing changed, and nothing a player sends can break the game for the table."""
import asyncio
import json

import pytest
from fastapi.testclient import TestClient

import hideseek.server as srv
from hideseek import access
from hideseek.engine import GameError
from hideseek.views import view_for

from .test_engine import hider_pid, new_game, to_seeking

BAD_POINTS = [["a", "b"], [1], "x", {"a": 1}, [500, 95], [1e300, 1], [float("nan"), 1], [True, 1]]
BAD_SHAPES = ["x", None, {"type": "Polygon"}, {"type": "Nope", "coordinates": []}, {"type": "Polygon", "coordinates": []},
              {"type": "Polygon", "coordinates": [[[1], ["a", "b"], [1, 2], [1]]]},
              {"type": "Polygon", "coordinates": [[[0, 0], [1e300, 0], [1, 1], [0, 0]]]},
              {"type": "Polygon", "coordinates": [[[-30, 40], [-29.9, 40.1], [-29.9, 40], [-30, 40.1], [-30, 40]]]}]     # a bow tie


@pytest.fixture
def seeking():
    g = new_game()
    now = to_seeking(g)
    r = g.round
    seeker = next(p.id for p in g.players.values() if p.team in r.matchups)
    return g, now, r, seeker, hider_pid(g)


def refused(g, pid, cmd, now):
    before = g.version
    with pytest.raises((GameError, ValueError, TypeError, KeyError, AttributeError)):
        g.handle(pid, cmd, now)
    assert g.version == before
    for p in g.players:
        json.dumps(view_for(g, p, now), allow_nan=False)


@pytest.mark.parametrize("pos", BAD_POINTS)
def test_bad_positions_never_reach_the_game(seeking, pos):
    g, now, r, seeker, _ = seeking
    held = dict(r.positions)
    qid = next(q["id"] for q in g.catalog() if q["category"] == "matching")
    refused(g, seeker, {"type": "ask", "qid": qid, "pos": pos}, now)
    refused(g, seeker, {"type": "thermo_start", "pos": pos}, now)
    if isinstance(pos, list) and len(pos) == 2:
        refused(g, seeker, {"type": "set_position", "lon": pos[0], "lat": pos[1]}, now)
    assert r.positions == held and not r.thermo
    with pytest.raises(GameError):
        g.preview(seeker, qid, pos)
    with pytest.raises(GameError):
        g.preview(seeker, qid, g.snap.raw["center"], {"before_ask": [1]})


@pytest.mark.parametrize("geometry", BAD_SHAPES)
def test_bad_shapes_never_reach_the_map(seeking, geometry):
    g, now, r, seeker, _ = seeking
    refused(g, seeker, {"type": "manual_carve", "polygon": geometry}, now)
    assert not any(r.carves.values())
    if geometry != BAD_SHAPES[-1]:                # a crossed outline is a fine drawing, just not a carve
        refused(g, seeker, {"type": "annotate", "op": "add", "feature": {"type": "Feature", "geometry": geometry}}, now)
        assert not any(r.notes.values())


def test_a_refused_ask_does_not_move_the_seekers(seeking):
    g, now, r, seeker, _ = seeking
    team = g.team_of(seeker)
    held, (lon, lat) = r.positions[team], g.snap.raw["center"]
    qid = next(q["id"] for q in g.catalog() if q["category"] == "thermometer")
    refused(g, seeker, {"type": "ask", "qid": qid, "pos": [lon + 0.01, lat]}, now)
    refused(g, seeker, {"type": "ask", "qid": "radar.custom", "pos": [lon + 0.01, lat], "distance": "0mi"}, now)
    assert r.positions[team] == held


def test_a_refused_card_choice_costs_nothing(seeking):
    g, now, r, _, hider = seeking
    hand, deck = next(iter(r.hands.values())), next(iter(r.decks.values()))
    ids = list(g.defs())
    bonus = [k for k in ids if g.defs()[k]["type"] == "time_bonus"]
    hand.cards = [{"uid": f"h{i}", "def": bonus[0]} for i in range(hand.limit - 1)] + [{"uid": "swap", "def": "discard1draw2"}]
    hand.pending = [{"id": "d1", "cards": [{"uid": f"n{i}", "def": bonus[0]} for i in range(3)], "keep": 1, "ask": "q"}]
    cards, discard = list(hand.cards), list(deck.discard)
    refused(g, hider, {"type": "keep", "draw": "d1", "uids": ["n0"]}, now)               # full hand, nothing named to replace
    refused(g, hider, {"type": "discard", "uids": ["h0", "h0"]}, now)
    refused(g, hider, {"type": "play", "uid": "swap", "uids": ["nope"]}, now)
    assert hand.cards == cards and deck.discard == discard and hand.pending
    g.handle(hider, {"type": "keep", "draw": "d1", "uids": ["n0"], "replace": ["h0"]}, now)
    assert len(deck.discard) == len(discard) + 3 and len(hand.cards) == hand.limit


def test_an_answer_label_must_be_words(seeking):
    g, now, r, seeker, hider = seeking
    g.handle(seeker, {"type": "ask", "qid": next(q["id"] for q in g.catalog() if q["category"] == "matching")}, now)
    ask = next(iter(r.asks))
    refused(g, hider, {"type": "answer", "ask": ask, "label": {"not": "text"}}, now)
    assert r.asks[ask]["status"] == "open"


@pytest.mark.parametrize("patch", [{"teams": 2.5}, {"teams": "3"}, {"teams": True}, {"custom_layers": 5}, {"zone_radius": "99999999mi"}])
def test_settings_the_table_could_not_use(patch):
    g = new_game(bots=False)
    refused(g, g.host_id, {"type": "update_settings", "settings": patch}, 0)


def test_bots_are_capped_per_team():
    g = new_game(bots=False)
    g.handle(g.host_id, {"type": "add_bots", "per_team": 10**9}, 0)
    assert max(len(t["players"]) for t in g.teams.values()) == 6


def test_a_slow_sign_in_is_not_a_refused_seat(monkeypatch):
    access._hits.clear()
    monkeypatch.setattr(srv, "AUTH_TIMEOUT_S", 0.05)
    client = TestClient(srv.app)
    seat = client.post("/api/lobbies", json={"host_name": "Ana"}).json()
    with client.websocket_connect(f"/ws/{seat['lobby']}") as ws:
        assert ws.receive()["code"] == srv.WS_TOO_SLOW != srv.WS_REFUSED


def test_one_broken_lobby_does_not_stop_the_others(monkeypatch):
    access._hits.clear()
    client = TestClient(srv.app)
    ids = [client.post("/api/lobbies", json={"host_name": "Ana"}).json()["lobby"] for _ in range(2)]
    seen = []

    async def beat(lobby, n):
        seen.append(lobby.game.id)
        if lobby.game.id == ids[0]:
            raise RuntimeError("broken")
        return []
    monkeypatch.setattr(srv.hub, "_beat", beat)
    real_sleep = asyncio.sleep
    monkeypatch.setattr("hideseek.hub.asyncio.sleep", lambda _: real_sleep(0.001))

    async def run():
        task = asyncio.create_task(srv.hub.loop())
        await real_sleep(0.1)
        alive = not task.done()
        task.cancel()
        return alive
    assert asyncio.run(run()) and seen.count(ids[1]) > 1
