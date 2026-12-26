"""Rules 4: the seeker race, hider-side end game and find controls, the repeat limit, area bounds,
and the census density question."""
import pytest

from hideseek import population
from hideseek.engine import GameError
from hideseek.geo import map_exists
from hideseek.views import view_for
from tests.test_engine import hider_pid, new_game, seeker_pid, to_seeking


def radar_qid(g):
    return next(q["id"] for q in g.catalog() if q["category"] == "radar" and q["distance"])


@pytest.mark.parametrize("preset", ["coalition", "three_hunts", "shared_pressure"])
def test_first_find_ends_every_hunt_and_sends_the_rest_to_the_hider(preset):
    g = new_game(preset=preset)
    t = to_seeking(g)
    r = g.round
    winner, *losers = r.seekers
    g.handle(seeker_pid(g, winner), {"type": "call"}, t + 60)
    assert r.state == "over"
    assert r.matchups[winner].found
    assert all(r.matchups[x].end_t == t + 60 and not r.matchups[x].found for x in losers)
    race = [e for e in g.log if "won the race" in e["text"]]
    assert race and race[-1]["data"]["spot"] == list(r.hider_spot or r.hider_pos)
    loser_view = view_for(g, seeker_pid(g, losers[0]), t + 61)["round"]
    assert loser_view["hider_spot"] == list(r.hider_spot or r.hider_pos)


def test_hider_names_the_team_that_found_them():
    g = new_game()
    t = to_seeking(g)
    r = g.round
    team = r.seekers[1]
    g.handle(hider_pid(g), {"type": "call", "team": team}, t + 30)
    assert r.matchups[team].found and r.state == "over"
    assert sum(m.found for m in r.matchups.values()) == 1


def test_hider_declares_the_end_game_for_a_team():
    g = new_game()
    t = to_seeking(g)
    g.handle(hider_pid(g), {"type": "enter_zone", "team": g.round.seekers[0]}, t + 10)
    assert g.round.endgame_t == t + 10
    with pytest.raises(GameError, match="still hunting"):
        g.handle(hider_pid(g), {"type": "call", "team": "nobody"}, t + 20)


def test_repeat_limit_counts_every_ask():
    g = new_game(repeat_limit=1)
    t = to_seeking(g)
    qid = radar_qid(g)
    g.handle(seeker_pid(g), {"type": "ask", "qid": qid}, t)
    a = next(a for a in g.round.asks.values() if a["status"] == "open")
    g.handle(hider_pid(g), {"type": "answer", "ask": a["id"]}, t + 5)
    with pytest.raises(GameError, match="asked 1"):
        g.handle(seeker_pid(g), {"type": "ask", "qid": qid}, t + 10)


def test_repeat_limit_off_by_default_and_validated():
    g = new_game(bots=False)
    assert g.settings["repeat_limit"] is None
    with pytest.raises(GameError, match="Repeat limit"):
        g.handle(g.host_id, {"type": "update_settings", "settings": {"repeat_limit": 0}}, 0)


def test_bounds_from_picked_areas():
    g = new_game(bots=False, travel_mode="car")
    g.handle(g.host_id, {"type": "update_settings", "settings": {
        "play_bounds": {"regions": {"set": "district", "ids": ["old_town", "highfield"]}}}}, 0)
    area = g.play_area_public()
    assert area["custom"] and area["regions"]["ids"] == ["highfield", "old_town"]
    assert area["km2"] == pytest.approx(14.6 + 14.9, abs=1.5)
    assert area["outline"]["type"] in ("Polygon", "MultiPolygon")
    with pytest.raises(GameError, match="aren't in that boundary set"):
        g.handle(g.host_id, {"type": "update_settings", "settings": {
            "play_bounds": {"regions": {"set": "district", "ids": ["atlantis"]}}}}, 0)


def test_play_area_reports_what_is_in_play():
    g = new_game(bots=False)
    area = g.play_area_public()
    assert area["stations"] == len(g.snap.stations) and area["lines"] >= 1


def test_census_densities_match_tracts_by_name_and_point():
    square = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}
    far = {"type": "Polygon", "coordinates": [[[5, 5], [6, 5], [6, 6], [5, 6], [5, 5]]]}
    tracts = [{"id": "t0", "name": "Census Tract 1", "polygon": square},
              {"id": "t1", "name": "Census Tract 1", "polygon": far}]
    census = [{"NAME": "Census Tract 1", "POP100": 2000, "AREALAND": 1e6, "INTPTLAT": "0.5", "INTPTLON": "0.5"},
              {"NAME": "Census Tract 1", "POP100": 50, "AREALAND": 2e6, "INTPTLAT": "5.5", "INTPTLON": "5.5"}]
    assert population.densities(tracts, census) == {"t0": 2000.0, "t1": 25.0}


@pytest.mark.skipif(not map_exists("san_jose"), reason="needs the San Jose snapshot")
def test_density_answers_agree_with_the_carve():
    from hideseek.geo import load_map
    snap = load_map("san_jose")
    if snap.density is None:
        pytest.skip("no baked densities")
    q = {"category": "measuring", "source": "population", "kind": "density"}
    seeker = snap.station_pt[next(iter(snap.station_pt))]
    xs, ys, pts = snap.sample_points(snap.boundary, n=200, seed=2)
    vals = snap.answer_many(q, xs, ys, pts, seeker, {})
    for value in ("denser", "sparser"):
        region, mode = snap.constraint(q, value, seeker, {}, 1609.344)
        assert mode == "in"
        for p, v in zip(pts, vals):
            if v == value:
                assert region.buffer(1).contains(p)
