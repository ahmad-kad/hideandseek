"""Previews and the advisor run on worker threads while commands and ticks change the game.

They share the carve caches with the views, so a preview racing a new answer must never leave a
cached map that disagrees with carving the team's answers from scratch."""
import random
import threading
import time

from hideseek.sim import Sim
from hideseek.views import view_for

from .test_engine import new_game

TICK_S = 30
MAX_GAME_S = 3600 * 2
AREA_TOLERANCE_KM2 = 0.01
WORKER_TURN_S = 0.02      # the game loop pauses between ticks, as the server's does, so the threads interleave


def _fresh_area_km2(g, r, key) -> float:
    return g.snap.carve(g.base_region(), r.carves[key], g.zone_radius()).area / 1e6


def test_previews_on_threads_never_corrupt_the_carve_cache():
    g = new_game(advisor=True)
    sim = Sim(g, seed=5, executor=lambda pid, cmd, now: g.handle(pid, cmd, now))
    stop = threading.Event()
    errors: list[BaseException] = []

    def hammer(kind: str):
        rng = random.Random(kind)
        while not stop.is_set():
            time.sleep(0.001)
            r = g.round
            if r is None or r.state != "seeking":
                time.sleep(0.01)
                continue
            seekers = [p for p in g.players.values() if p.team in r.seekers and not p.is_bot] or \
                      [g.players[g.teams[r.seekers[0]]["players"][0]]]
            pid = seekers[0].id
            here = r.positions.get(g.team_of(pid)) or list(g.snap.ll(g.snap.boundary.centroid))
            # a fresh spot each time, so previews compute instead of hitting their cache
            pos = [here[0] + rng.uniform(-0.01, 0.01), here[1] + rng.uniform(-0.01, 0.01)]
            try:
                if kind == "advise":
                    g.advise(pid, pos, limit=3, budget_s=2)
                else:
                    with g.lock:
                        past = [a for a in r.asks.values() if a["status"] == "answered"]
                    extra = {"before_ask": past[-1]["id"]} if past else {}
                    g.preview(pid, "radar.1609", pos, extra)
            except Exception as e:  # noqa: BLE001 - the point is to catch anything a race throws
                if type(e).__name__ != "GameError":
                    errors.append(e)
                    return

    workers = [threading.Thread(target=hammer, args=(k,), daemon=True) for k in ("preview", "preview", "advise")]
    for w in workers:
        w.start()
    t, checked = 0, 0
    try:
        while g.phase == "playing" and t < MAX_GAME_S and not errors:
            t += TICK_S
            with g.lock:
                g.tick(t)
                sim.step(t)
                r = g.round
                for p in list(g.players.values())[:2]:
                    view_for(g, p.id, t)
                seeking = r is not None and r.state == "seeking"
                if seeking:
                    for key in r.carves:
                        assert abs(g.region(r, key)["area_km2"] - _fresh_area_km2(g, r, key)) < AREA_TOLERANCE_KM2
                        checked += 1
            if seeking:
                time.sleep(WORKER_TURN_S)
    finally:
        stop.set()
        for w in workers:
            w.join(timeout=10)
    assert not errors, errors
    assert checked > 0
