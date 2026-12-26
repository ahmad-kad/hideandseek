"""Lobby bounds, deck counts and house-rule cards."""
import pytest
from shapely.geometry import Point, shape

from hideseek.data.cards import card_defs
from hideseek.engine import CALIFORNIA, SAN_JOSE_TO_PALO_ALTO, Game, GameError, normalize_play_bounds
from hideseek.geo import load_map
from tests.test_engine import _give, hider_pid, new_game, to_seeking


def test_bounds_keep_the_hider_inside_the_box():
    snap = load_map("testville")
    inside = next(iter(snap.stations.values()))
    outside = max(snap.stations.values(), key=lambda s: abs(s["lat"] - inside["lat"]) + abs(s["lon"] - inside["lon"]))
    pad = 0.01
    box = {"south": inside["lat"] - pad, "west": inside["lon"] - pad, "north": inside["lat"] + pad, "east": inside["lon"] + pad}
    g = new_game(play_bounds=box, travel_mode="transit")
    t = 1
    with pytest.raises(GameError, match="outside the play bounds"):
        g.handle(hider_pid(g), {"type": "commit_station", "station": outside["id"]}, t)
    g.handle(hider_pid(g), {"type": "commit_station", "station": inside["id"]}, t)
    assert g.play_geom().area < snap.boundary.area
    assert g.play_geom().covers(snap.station_pt[inside["id"]])


def test_empty_bounds_and_empty_deck_are_rejected():
    g = Game("abcdef12", "t", "Host", sandbox=True, seed=1)
    with pytest.raises(GameError, match="miss this map|empty"):
        g.handle(g.host_id, {"type": "update_settings", "settings": {"play_bounds": {"south": 0, "west": 0, "north": 0.1, "east": 0.1}}}, 0)
    with pytest.raises(GameError, match="no cards"):
        g.handle(g.host_id, {"type": "update_settings", "settings": {"deck_counts": {k: 0 for k in card_defs([])}}}, 0)


def test_custom_card_is_played_and_edits_rename_a_printed_card():
    card = {"id": "c_patio", "type": "curse", "name": "Curse of the Patio", "text": "Sit outside for five minutes.",
            "count": 1, "cost": {"kind": "none"}}
    g = new_game(custom_cards=[card], card_edits={"veto": {"name": "Hard no", "text": "The answer is no."}})
    assert g.defs()["veto"]["name"] == "Hard no"
    t = to_seeking(g)
    uid = _give(g, "shared", "c_patio")
    g.handle(hider_pid(g), {"type": "play", "uid": uid, "target": g.round.seekers[0]}, t)
    curse = next(iter(g.round.curses.values()))
    assert curse["name"] == "Curse of the Patio" and curse["text"].startswith("Sit outside")


def test_san_jose_preset_overlaps_the_real_map_and_reaches_toward_palo_alto():
    snap = load_map("san_jose")
    rail = snap.view(frozenset({"train", "light_rail", "subway"}))
    bounds = normalize_play_bounds(SAN_JOSE_TO_PALO_ALTO, rail, 400, False)
    poly = shape(bounds["polygon"])
    assert bounds["label"] == "San Jose to Palo Alto"
    assert poly.covers(Point(-122.164, 37.443))          # Palo Alto Caltrain
    assert poly.covers(Point(-121.90, 37.33))            # central San Jose
    assert snap.proj.to_m(poly).intersects(snap.boundary)


def test_california_box_is_the_default_and_covers_the_peninsula():
    snap = load_map("san_jose")
    rail = snap.view(frozenset({"train", "light_rail", "subway"}))
    bounds = normalize_play_bounds(CALIFORNIA, rail, 400, False)
    poly = shape(bounds["polygon"])
    assert bounds["label"] == "California"
    assert poly.covers(Point(-122.164, 37.443))
    assert poly.covers(Point(-121.90, 37.33))
    hit = snap.boundary.intersection(snap.proj.to_m(poly))
    assert hit.area > snap.boundary.area * 0.99
