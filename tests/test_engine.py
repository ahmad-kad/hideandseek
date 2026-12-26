import pytest

from hideseek.engine import Game, GameError
from hideseek.sim import Sim
from hideseek.units import MI, fmt, parse
from hideseek.views import view_for


def new_game(preset="coalition", units="us", bots=True, seed=3, **settings):
    settings.setdefault("map_id", "testville")
    settings.setdefault("travel_mode", "transit")  # these tests cover station play; the lobby default is car
    g = Game("abcdef12", "t", "Host", sandbox=True, seed=seed)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"preset": preset, "units": units, **settings}}, 0)
    if bots:
        g.handle(g.host_id, {"type": "add_bots", "per_team": 1}, 0)
        g.handle(g.host_id, {"type": "join_team", "team": None}, 0)
        g.handle(g.host_id, {"type": "start"}, 0)
    return g


def seeker_pid(g, team=None):
    r = g.round
    team = team or r.seekers[0]
    return g.teams[team]["players"][0]


def hider_pid(g):
    return g.teams[g.round.hider]["players"][0]


def to_seeking(g):
    t = g.round.hide_end_t + 1
    g.tick(t)
    assert g.round.state == "seeking"
    return t


# ---------------------------------------------------------------- units
def test_units_parse_and_format():
    assert parse("0.25mi") == pytest.approx(0.25 * MI)
    assert parse("750 m") == 750
    with pytest.raises(ValueError):
        parse(500)
    assert fmt(0.25 * MI, "us") == "¼ mi"
    assert fmt(3 * MI, "us") == "3 mi"
    assert fmt(500, "metric") == "500 m"
    assert fmt(15000, "metric") == "15 km"


def test_value_sets_differ():
    us = new_game(units="us", bots=False, travel_mode="transit_bus")
    me = new_game(units="metric", bots=False, travel_mode="transit_bus")
    assert us.zone_radius() == pytest.approx(0.25 * MI)
    assert me.zone_radius() == 500
    assert any(q["id"] == "radar.402" for q in us.catalog())
    assert any(q["id"] == "radar.500" for q in me.catalog())


def test_rail_zones_are_a_mile_but_old_games_keep_theirs():
    assert new_game(bots=False).zone_radius() == pytest.approx(MI)
    assert new_game(units="metric", bots=False).zone_radius() == 1500
    old = Game("abcdef12", "t", "Host", sandbox=True, seed=3, rules=2)
    old.handle(old.host_id, {"type": "update_settings", "settings": {"map_id": "testville"}}, 0)
    assert old.zone_radius() == pytest.approx(0.25 * MI)


def test_district_questions_are_matching_unless_house_rules_add_borders():
    g = new_game(bots=False)
    ids = {q["id"] for q in g.catalog()}
    admins = [i for i in ids if i.startswith("matching.admin.")]
    assert admins and not any(i.startswith("measuring.border.") for i in ids)
    assert all(q["label"].startswith("Same ") for q in g.catalog() if q["id"] in admins)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"extra_questions": True}}, 0)
    assert any(q["id"].startswith("measuring.border.") for q in g.catalog())


def test_advisor_is_off_unless_the_lobby_turns_it_on():
    g = new_game()
    to_seeking(g)
    pos = g.round.positions[g.round.seekers[0]]
    with pytest.raises(GameError, match="suggestions are off"):
        g.advise(seeker_pid(g), pos, limit=3, budget_s=2)


# ---------------------------------------------------------------- full games
@pytest.mark.parametrize("preset", ["coalition", "shared_pressure", "three_hunts"])
def test_full_game_and_carving_invariant(preset):
    g = new_game(preset=preset)
    snap = g.snap
    violations = []

    def exec_(pid, cmd, now):
        g.handle(pid, cmd, now)
        if cmd["type"] == "answer":
            r = g.round
            a = r.asks[cmd["ask"]]
            hp = g.hider_point(r)
            region = snap.carve(snap.candidate_region(g.zone_radius()), r.carves[a["carve_key"]], g.zone_radius())
            start = snap.candidate_region(g.zone_radius())
            if start.buffer(1).contains(hp) and not region.buffer(1).contains(hp):
                violations.append((a["qid"], a["answer"]))

    sim = Sim(g, seed=5, executor=exec_)
    t = 0
    while g.phase == "playing" and t < 3600 * 40:
        t += 30
        g.tick(t)
        sim.step(t)
    assert g.phase == "finished"
    assert len(g.rounds) == 4
    assert not violations, violations
    for r in g.rounds:
        assert r.result and r.result["hide_s"] > 0


# ---------------------------------------------------------------- questions & rewards
def _ask(g, qid, t, team=None):
    pid = seeker_pid(g, team)
    g.handle(pid, {"type": "ask", "qid": qid}, t)
    return next(a for a in reversed(list(g.round.asks.values())) if a["qid"] == qid or a["status"] == "open")


def test_repeat_question_pays_multiple_draws():
    g = new_game()
    t = to_seeking(g)
    a = _ask(g, "radar.1609", t)
    g.handle(hider_pid(g), {"type": "answer", "ask": a["id"]}, t + 10)
    hand = g.round.hands["shared"]
    assert len(hand.pending) == 1 and len(hand.pending[0]["cards"]) == 2
    a2 = _ask(g, "radar.1609", t + 20)
    assert a2["times"] == 2
    g.handle(hider_pid(g), {"type": "answer", "ask": a2["id"]}, t + 30)
    assert len(hand.pending) == 3  # 1 from first ask + 2 separate draws


def test_hider_calling_it_ends_the_round():
    g = new_game()
    t = to_seeking(g)
    g.handle(hider_pid(g), {"type": "call"}, t + 5)
    assert g.round.state == "over" and g.round.result
    assert all(m.found for m in g.round.matchups.values())


def test_past_question_preview_keeps_hit_and_miss():
    g = new_game()
    t = to_seeking(g)
    pid = seeker_pid(g)
    a = _ask(g, "radar.1609", t)
    g.handle(hider_pid(g), {"type": "answer", "ask": a["id"], "value": "miss", "label": "Miss"}, t + 10)
    past = g.preview(pid, a["qid"], a["pos"], {"before_ask": a["id"]})
    again = g.preview(pid, a["qid"], a["pos"], {})
    sides = {o["value"]: o for o in past["outcomes"]}
    assert set(sides) == {"hit", "miss"}
    assert sides["hit"]["area_km2"] > 0 and sides["miss"]["area_km2"] > 0
    assert past["base"]["area_km2"] > again["base"]["area_km2"]


def test_preview_cut_spans_ruled_out_ground_but_counts_stay_live():
    from shapely.geometry import shape
    g = new_game()
    t = to_seeking(g)
    pid = seeker_pid(g)
    a = _ask(g, "radar.1609", t)
    g.handle(hider_pid(g), {"type": "answer", "ask": a["id"], "value": "miss", "label": "Miss"}, t + 10)
    pv = g.preview(pid, a["qid"], a["pos"], {})
    km2 = lambda gj: g.snap.proj.to_m(shape(gj)).area / 1e6
    full_km2 = g.base_region().area / 1e6
    sides = {o["value"]: o for o in pv["outcomes"]}
    # the live map already excludes the hit disc, so "hit" leaves nothing live but still cuts that disc
    assert sides["hit"]["area_km2"] == pytest.approx(0, abs=0.05)
    assert km2(sides["hit"]["cut"]) > 1
    for o in sides.values():
        assert km2(o["cut"]) >= km2(o["geojson"]) * 0.995      # both are simplified for drawing
        assert o["area_km2"] == pytest.approx(km2(o["geojson"]), rel=0.02, abs=0.05)
    assert km2(sides["hit"]["cut"]) + km2(sides["miss"]["cut"]) == pytest.approx(full_km2, rel=0.02)


def test_full_hand_replaces_a_card_instead_of_growing():
    g = new_game()
    t = to_seeking(g)
    hand = g.round.hands["shared"]
    held = [_give(g, "shared", "tb_red") for _ in range(hand.limit)]
    a = _ask(g, "radar.1609", t)
    g.handle(hider_pid(g), {"type": "answer", "ask": a["id"]}, t + 10)
    pend = hand.pending[0]
    keep = pend["cards"][0]["uid"]
    with pytest.raises(GameError, match="replace"):
        g.handle(hider_pid(g), {"type": "keep", "draw": pend["id"], "uids": [keep]}, t + 11)
    g.handle(hider_pid(g), {"type": "keep", "draw": pend["id"], "uids": [keep], "replace": [held[0]]}, t + 12)
    assert len(hand.cards) == hand.limit
    assert held[0] not in [c["uid"] for c in hand.cards]
    assert keep in [c["uid"] for c in hand.cards]


def test_one_open_question_per_lock():
    g = new_game()
    t = to_seeking(g)
    _ask(g, "radar.1609", t)
    with pytest.raises(GameError):
        g.handle(seeker_pid(g, g.round.seekers[1]), {"type": "ask", "qid": "radar.805"}, t + 1)


def test_per_team_locks_in_three_hunts():
    g = new_game(preset="three_hunts")
    t = to_seeking(g)
    _ask(g, "radar.1609", t, g.round.seekers[0])
    g.handle(seeker_pid(g, g.round.seekers[1]), {"type": "ask", "qid": "radar.805"}, t + 1)
    assert sum(1 for a in g.round.asks.values() if a["status"] == "open") == 2


def _give(g, hand_key, def_id):
    uid = g._next("c")
    g.round.hands[hand_key].cards.append({"uid": uid, "def": def_id})
    return uid


def test_veto_no_reward_but_counts_as_asked():
    g = new_game()
    t = to_seeking(g)
    a = _ask(g, "matching.museum", t)
    uid = _give(g, "shared", "veto")
    g.handle(hider_pid(g), {"type": "play", "uid": uid, "ask": a["id"]}, t + 5)
    assert a["status"] == "vetoed"
    assert not g.round.hands["shared"].pending
    assert g.round.books["shared"]["asked"]["matching.museum"] == 1


def test_randomize_replaces_question():
    g = new_game()
    t = to_seeking(g)
    a = _ask(g, "matching.museum", t)
    uid = _give(g, "shared", "randomize")
    g.handle(hider_pid(g), {"type": "play", "uid": uid, "ask": a["id"]}, t + 5)
    assert a["status"] == "randomized"
    new = [x for x in g.round.asks.values() if x["status"] == "open"]
    assert len(new) == 1 and new[0]["q"]["category"] == "matching" and new[0]["qid"] != "matching.museum"
    assert g.round.books["shared"]["asked"]["matching.museum"] == 0


def test_blocking_curse_and_proof():
    g = new_game()
    t = to_seeking(g)
    target = g.round.seekers[0]
    uid = _give(g, "shared", "labyrinth")
    g.handle(hider_pid(g), {"type": "play", "uid": uid, "target": target, "cost_confirmed": True}, t)
    with pytest.raises(GameError, match="Blocked"):
        g.handle(seeker_pid(g, target), {"type": "ask", "qid": "radar.805"}, t + 5)
    cid = next(iter(g.round.curses))
    g.handle(seeker_pid(g, target), {"type": "curse_proof", "curse": cid, "note": "solved"}, t + 10)
    g.handle(hider_pid(g), {"type": "curse_resolve", "curse": cid, "accept": True}, t + 20)
    g.handle(seeker_pid(g, target), {"type": "ask", "qid": "radar.805"}, t + 30)


def test_honor_cost_needs_confirmation_and_discard_cost_is_paid():
    g = new_game()
    t = to_seeking(g)
    target = g.round.seekers[0]
    uid = _give(g, "shared", "luxury_car")
    with pytest.raises(GameError, match="Confirm"):
        g.handle(hider_pid(g), {"type": "play", "uid": uid, "target": target}, t)
    hand = g.round.hands["shared"]
    c1, c2 = _give(g, "shared", "tb_red"), _give(g, "shared", "tb_red")
    k = _give(g, "shared", "hidden_hangman")
    g.handle(hider_pid(g), {"type": "play", "uid": k, "target": g.round.seekers[1], "uids": [c1, c2]}, t + 1)
    assert not any(c["uid"] in (c1, c2, k) for c in hand.cards)


def test_fast_sandbox_clock_keeps_a_real_answer_window():
    g = new_game()
    t = to_seeking(g)
    g.note_speed(10, t)
    a = _ask(g, "radar.1609", t)
    assert a["deadline"] - a["t"] == pytest.approx(5 * 60 * 10)
    g.tick(t + 5 * 60 + 1)
    assert a["status"] == "open" and not a.get("overdue")
    g.tick(a["deadline"] + 1)
    assert a["overdue"] and a["status"] == "answered"
    assert not g.round.hands["shared"].pending


def test_overdue_question_is_answered_by_the_map():
    g = new_game()
    t = to_seeking(g)
    a = _ask(g, "radar.1609", t)
    g.tick(t + 600)                       # 10 min: 5 min past due
    assert a["overdue"] and a["status"] == "answered"
    assert a["answer"]["value"] not in (None, "error")
    m = g.round.matchups[g.round.seekers[0]]
    el = g._matchup_elapsed(g.round, m, t + 900)
    paused = a["answered_t"] - a["deadline"]
    assert el == pytest.approx(900 - paused, abs=1)
    assert not g.round.hands["shared"].pending
    with pytest.raises(GameError, match="No such open"):
        g.handle(hider_pid(g), {"type": "answer", "ask": a["id"]}, t + 900)


def test_private_answers_hidden_from_other_teams():
    g = new_game(preset="three_hunts")
    t = to_seeking(g)
    a_team, b_team = g.round.seekers[0], g.round.seekers[1]
    a = _ask(g, "radar.1609", t, a_team)
    g.handle(hider_pid(g), {"type": "answer", "ask": a["id"]}, t + 5)
    va = view_for(g, seeker_pid(g, a_team), t + 6)
    vb = view_for(g, seeker_pid(g, b_team), t + 6)
    assert any(x["id"] == a["id"] for x in va["round"]["asks"])
    assert not any(x["id"] == a["id"] for x in vb["round"]["asks"])
    assert "hands" not in vb["round"] and "commit" not in vb["round"]


def test_found_first_find_ends_round_in_coalition():
    g = new_game()
    t = to_seeking(g)
    g.handle(seeker_pid(g), {"type": "found"}, t + 100)
    assert all(m.end_t is not None for m in g.round.matchups.values())
    assert g.round.state == "over"


def test_replay_is_deterministic():
    g = new_game(preset="three_hunts", bots=False)
    log = []
    g.handle(g.host_id, {"type": "add_bots", "per_team": 1}, 0)
    log.append((g.host_id, {"type": "add_bots", "per_team": 1}, 0))
    for cmd in ({"type": "join_team", "team": None}, {"type": "start"}):
        g.handle(g.host_id, cmd, 0)
        log.append((g.host_id, cmd, 0))

    def exec_(pid, cmd, now):
        g.handle(pid, cmd, now)
        log.append((pid, cmd, now))

    sim = Sim(g, seed=9, executor=exec_)
    t = 0
    while g.phase == "playing" and t < 3600 * 40:
        t += 30
        g.tick(t)
        sim.step(t)
    h = Game("abcdef12", "t", "Host", sandbox=True, seed=3)
    h.handle(h.host_id, {"type": "update_settings", "settings": {"preset": "three_hunts", "units": "us", "map_id": "testville", "travel_mode": "transit"}}, 0)
    for pid, cmd, now in log:
        h.handle(pid, cmd, now)
    h.tick(t)
    assert h.phase == g.phase == "finished"
    assert {k: round(v["hide_s"]) for k, v in h.totals.items()} == {k: round(v["hide_s"]) for k, v in g.totals.items()}
    assert [r.commit["hash"] for r in h.rounds] == [r.commit["hash"] for r in g.rounds]


@pytest.mark.parametrize("mode", ["foot", "car"])
def test_free_anchor_modes_play_through(mode):
    g = new_game(travel_mode=mode)
    assert g.free_anchor
    assert not any(q["id"] in ("matching.transit_line", "matching.station_name_length") for q in g.catalog())
    sim = Sim(g, seed=4)
    t = 0
    while g.phase == "playing" and t < 3600 * 60:
        t += 30
        g.tick(t)
        sim.step(t)
    assert g.phase == "finished"
    assert all(r.commit and r.commit["point"] for r in g.rounds)


def test_admin_layer_selection_and_extra_questions():
    g = new_game(bots=False)
    ids = {q["id"] for q in g.catalog()}
    assert "matching.admin.district" in ids
    g.handle(g.host_id, {"type": "update_settings", "settings": {"admin_layers": []}}, 0)
    ids = {q["id"] for q in g.catalog()}
    assert "matching.admin.district" not in ids


# ---------------------------------------------------------------- late hider
def _late_hider(rules):
    g = Game("abcdef12", "t", "Host", sandbox=True, seed=3, rules=rules)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"preset": "coalition", "map_id": "testville", "travel_mode": "transit"}}, 0)
    g.handle(g.host_id, {"type": "add_bots", "per_team": 1}, 0)
    g.handle(g.host_id, {"type": "join_team", "team": None}, 0)
    g.handle(g.host_id, {"type": "start"}, 0)
    r, snap = g.round, g.snap
    start = snap.pt(*r.hider_pos)
    far = max(snap.stations, key=lambda s: snap.station_pt[s].distance(start))
    g.handle(hider_pid(g), {"type": "commit_station", "station": far}, 1)
    to_seeking(g)
    return g, r, snap.pt(*r.hider_pos).distance(g.zone_center(r))


def test_late_hider_starts_seeking_inside_their_zone():
    """Answers come from the hider's spot; from outside the zone they carve the whole map away."""
    g, r, d = _late_hider(rules=2)
    assert d <= g.zone_radius()
    assert g.base_region().distance(g.hider_point(r)) <= 1
    assert any(e.get("kind") == "warn" and "zone" in e["text"] for e in g.log)


def test_games_saved_under_rules_1_keep_the_late_hider_where_they_were():
    g, r, d = _late_hider(rules=1)
    assert d > g.zone_radius()


# ---------------------------------------------------------------- thermometer aiming
def test_thermo_aims_score_every_heading_and_ride():
    g = new_game(size="medium", advisor=True)
    to_seeking(g)
    pid = seeker_pid(g)
    q = next(q for q in g.catalog() if q["category"] == "thermometer")
    start = g.round.positions[g.round.seekers[0]]
    res = g.thermo_aims(pid, q["id"], start)
    assert [h["bearing"] for h in res["headings"]] == [i * 22.5 for i in range(16)]
    a = g.snap.pt(*start)
    for ride in res["rides"]:
        assert g.snap.station_pt[ride["station"]].distance(a) >= q["distance"]
    assert res["best"]["bits"] == max(x["bits"] for x in res["headings"] + res["rides"] if x["in_play"])
    # the sampled split agrees with the exact carve the preview draws
    best = res["best"]
    pv = g.preview(pid, q["id"], best["end"], {"start": start})
    exact = {o["value"]: o["area_km2"] for o in pv["outcomes"]}
    assert abs(exact["hotter"] / sum(exact.values()) - best["hotter"]) < 0.1


def test_thermo_aims_refuse_other_cards():
    g = new_game(advisor=True)
    to_seeking(g)
    q = next(q for q in g.catalog() if q["category"] == "radar")
    with pytest.raises(GameError):
        g.thermo_aims(seeker_pid(g), q["id"], g.round.positions[g.round.seekers[0]])
