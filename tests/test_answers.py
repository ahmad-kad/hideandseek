"""The hider's answer buttons must always include the answer the map itself would give."""
import numpy as np
from shapely.geometry import Point

from hideseek.engine import Game
from hideseek.geo import load_map
from hideseek.views import _options

from .test_engine import new_game, to_seeking


def _tentacles_ask(g: Game, pos):
    snap = g.snap
    layer = next(k for k, v in snap.pois.items() if len(v) >= 2)
    q = {"id": f"tentacles.{layer}", "category": "tentacles", "layer": layer, "reach": 1609.0}
    return {"q": q, "pos": pos, "extra": {}}, layer


def _game() -> Game:
    g = Game("abcdef12", "t", "Host", sandbox=True, seed=1)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"map_id": "testville"}}, 0)
    return g


def test_tentacles_with_nothing_near_the_seekers_offers_the_void_answer():
    g = _game()
    snap = g.snap
    minx, miny = snap.boundary.bounds[:2]
    far = list(snap.ll(Point(minx - 20_000, miny - 20_000)))     # 20 km outside the map's corner
    a, layer = _tentacles_ask(g, far)
    spot = snap.pt(*far)
    assert not snap.within_reach(layer, spot, a["q"]["reach"])
    assert snap.answer(a["q"], spot, spot, {})["value"] == "null"
    # a hider beyond the reach answers "out of reach" whatever the seekers have nearby
    assert [o["value"] for o in _options(g, a)] == ["null", "out"]
    assert [v for v, _ in snap.outcomes(a["q"], spot, {})] == ["null", "out"]


def test_tentacles_options_list_places_in_reach_and_out_of_reach():
    g = _game()
    snap = g.snap
    a, layer = _tentacles_ask(g, None)
    p = snap.poi_pt[layer][0]
    a["pos"] = list(snap.ll(p))
    values = [o["value"] for o in _options(g, a)]
    assert "0" in values and values[-1] == "out"
    assert snap.answer(a["q"], p, p, {})["value"] in values


def _many(snap, q, p, seeker, extra=None):
    return str(snap.answer_many(q, np.array([p.x]), np.array([p.y]), np.array([p]), seeker, extra or {})[0])


def test_batch_answers_match_the_single_answer_on_edges_ties_and_a_committed_station():
    snap = load_map("testville")
    level = "county"
    poly = snap.admin[level][0][2]
    seeker = poly.representative_point()
    edge = Point(*poly.exterior.coords[0])
    q = {"category": "matching", "kind": "admin", "layer": level}
    assert snap.answer(q, edge, seeker, {})["value"] == _many(snap, q, edge, seeker)

    # Equal distance to two stations keeps the earlier station, the same one a single answer uses.
    a, b = snap.station_pt["g5"], snap.station_pt["g55"]
    mid = Point((a.x + b.x) / 2, (a.y + b.y) / 2)
    seeker = snap.station_pt[next(iter(snap.station_pt))]
    for kind in ("transit_line", "station_name_length"):
        q = {"category": "matching", "kind": kind}
        assert snap.answer(q, mid, seeker, {})["value"] == _many(snap, q, mid, seeker)

    # A committed station answers for the hider, even away from that station.
    away = snap.station_pt["g1"]
    extra = {"hider_station": "g12"}
    q = {"category": "matching", "kind": "transit_line"}
    assert snap.answer(q, away, seeker, extra)["value"] == _many(snap, q, away, seeker, extra)
    assert snap.answer(q, away, seeker, extra)["value"] != snap.answer(q, away, seeker, {})["value"]

    # Standing the same distance from the target is "further", not "closer".
    spot = Point(seeker.x + 180, seeker.y + 90)
    q = {"category": "measuring", "kind": "rail_station"}
    assert snap.measure_distance("rail_station", None, spot) > 0
    assert snap.answer(q, spot, spot, {})["value"] == "further"
    assert _many(snap, q, spot, spot) == "further"


def test_looking_back_at_a_custom_radar_uses_the_distance_asked():
    g = new_game()
    now = to_seeking(g)
    seeker = next(p.id for p in g.players.values() if p.team in g.round.matchups)
    g.handle(seeker, {"type": "ask", "qid": "radar.custom", "distance": "2mi"}, now)
    ask = next(iter(g.round.asks.values()))
    back = g.preview(seeker, "radar.custom", ask["pos"], {**ask["extra"], "before_ask": ask["id"]})
    assert back["shape"] == g.preview(seeker, "radar.custom", ask["pos"], {"distance": "2mi"})["shape"]


def test_a_rival_hunts_question_stays_private():
    g = new_game("three_hunts")
    now = to_seeking(g)
    a, b = [next(p.id for p in g.players.values() if p.team == t) for t in list(g.round.matchups)[:2]]
    g.handle(a, {"type": "ask", "qid": "radar.custom", "distance": "2mi"}, now)
    ask = next(iter(g.round.asks))
    assert g._past_ask(a, ask, "radar.custom") and g._past_ask(b, ask, "radar.custom") is None
