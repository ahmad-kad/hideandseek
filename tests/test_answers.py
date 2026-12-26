"""The hider's answer buttons must always include the answer the map itself would give."""
from shapely.geometry import Point

from hideseek.engine import Game
from hideseek.views import _options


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


def test_tentacles_options_list_places_in_reach_and_out_of_reach():
    g = _game()
    snap = g.snap
    a, layer = _tentacles_ask(g, None)
    p = snap.poi_pt[layer][0]
    a["pos"] = list(snap.ll(p))
    values = [o["value"] for o in _options(g, a)]
    assert "0" in values and values[-1] == "out"
    assert snap.answer(a["q"], p, p, {})["value"] in values
