"""Latency of the interactive paths on a real map, mid-game: what a tap, an answer or a push costs.

Plays a seeded bot game until the seekers have several answers on their map, then times each path
(median of repeated runs; "cold" clears the game's caches first, as after a new answer).

    python -m tools.bench                 # San José, coalition preset
    python -m tools.bench --map caltrain --answers 12
"""
from __future__ import annotations

import argparse
import json
import statistics
import time

from hideseek.engine import Game
from hideseek.geo import load_map
from hideseek.sim import Sim
from hideseek.views import view_for

TARGET_MS = 20.0


def timed(fn, reps: int = 5, setup=None) -> float:
    """Median wall time in ms."""
    out = []
    for _ in range(reps):
        if setup:
            setup()
        t0 = time.perf_counter()
        fn()
        out.append((time.perf_counter() - t0) * 1000)
    return statistics.median(out)


def mid_game(map_id: str, preset: str, answers: int, seed: int) -> Game:
    g = Game("bench001", "bench", "Host", sandbox=True, seed=seed)
    g.handle(g.host_id, {"type": "update_settings", "settings": {"map_id": map_id, "preset": preset}}, 0)
    g.handle(g.host_id, {"type": "add_bots", "per_team": 1}, 0)
    g.handle(g.host_id, {"type": "join_team", "team": None}, 0)
    g.handle(g.host_id, {"type": "start"}, 0)
    sim, t = Sim(g, seed=seed + 1), 0
    while g.phase == "playing" and t < 3600 * 20:
        t += 30
        g.tick(t)
        sim.step(t)
        r = g.round
        if r.state == "seeking" and max((sum(1 for c in v if not c.get("manual")) for v in r.carves.values()), default=0) >= answers:
            break
    g.bench_t = t
    return g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", default="san_jose")
    ap.add_argument("--preset", default="coalition")
    ap.add_argument("--answers", type=int, default=8)
    ap.add_argument("--seed", type=int, default=8)
    a = ap.parse_args()

    t0 = time.perf_counter()
    snap0 = load_map(a.map)
    print(f"load map          {(time.perf_counter() - t0) * 1000:8.0f} ms  (once per server start)")
    t0 = time.perf_counter()
    snap0.warm()
    print(f"warm lookups      {(time.perf_counter() - t0) * 1000:8.0f} ms  (background thread at server start)")
    t0 = time.perf_counter()
    g = mid_game(a.map, a.preset, a.answers, a.seed)
    print(f"set up mid-game   {(time.perf_counter() - t0):8.1f} s")
    r, snap, now = g.round, g.snap, g.bench_t
    key = max(r.carves, key=lambda k: len(r.carves[k]))
    seeker_pid = next(p for t, m in r.matchups.items() if m.carve_key == key for p in g.teams[t]["players"])
    hider_pid = g.teams[r.hider]["players"][0]
    pos = r.positions.get(g.players[seeker_pid].team) or list(snap.ll(snap.station_pt[next(iter(snap.stations))]))
    print(f"state             round {r.idx + 1}, {len(r.carves[key])} carves on {key}, {len(snap.stations)} stations\n")

    def clear():
        g._region_cache.clear()

    def new_answer():
        """As right after an answer: the last carve is new, everything before it is known."""
        g._region_cache.clear()
        steps = g.__dict__.get("_carve_states", {}).get(key)
        if steps and steps[1]:
            steps[1].pop()

    def forget_all():
        g._region_cache.clear()
        g.__dict__.pop("_carve_states", None)
        g.__dict__.pop("_base_cache", None)

    def new_spot():
        """A preview from a spot the player hasn't previewed from: no cached constraint."""
        snap.__dict__.pop("_cons", None)

    rows = [
        ("base_region", lambda: g.base_region()),
        ("carve all answers (restart)", lambda: g.carved(r, key), forget_all),
        ("push after a new answer", lambda: g.region(r, key), new_answer),
        ("push (nothing new)", lambda: g.region(r, key)),
        ("view seeker", lambda: view_for(g, seeker_pid, now)),
        ("view hider", lambda: view_for(g, hider_pid, now)),
        ("json seeker view", lambda: json.dumps(view_for(g, seeker_pid, now))),
    ]
    by_cat: dict = {}
    for q in g.catalog():
        by_cat.setdefault((q["category"], q.get("kind")), q)
    thermo = r.thermo.get(g.players[seeker_pid].team) or pos
    for (cat, kind), q in sorted(by_cat.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        if cat == "photo" or (cat == "radar" and q["distance"] is None):
            continue
        extra = {"start": [thermo[0] + 0.01, thermo[1]]} if cat == "thermometer" else {}
        try:
            g.preview(seeker_pid, q["id"], pos, dict(extra))     # first call fills the constraint caches
        except Exception as e:  # noqa: BLE001
            print(f"  preview {q['id']} failed: {e}")
            continue
        rows.append((f"preview {cat}/{kind or '-'}", lambda q=q, extra=extra: g.preview(seeker_pid, q["id"], pos, dict(extra)), new_spot))
    def fresh_advice(new_map: bool):
        g.__dict__.pop("_advise_last", None)
        if new_map:
            g.__dict__.pop("_advise_sample", None)
        new_spot()

    rows.append(("advise (new map)", lambda: g.advise(seeker_pid, pos), lambda: fresh_advice(True)))
    rows.append(("advise (same map, new spot)", lambda: g.advise(seeker_pid, pos), lambda: fresh_advice(False)))
    rows.append(("advise (repeat tap)", lambda: g.advise(seeker_pid, pos)))

    worst = 0.0
    for row in rows:
        name, fn, setup = row[0], row[1], (row[2] if len(row) > 2 else None)
        reps = 3 if name.startswith(("advise", "carve all")) else 5
        ms = timed(fn, reps, setup)
        worst = max(worst, ms)
        flag = "" if ms <= TARGET_MS else "  <-- over"
        print(f"{name:34s} {ms:8.1f} ms{flag}")
    view_kb = len(json.dumps(view_for(g, seeker_pid, now))) / 1024
    print(f"\nseeker view size  {view_kb:8.0f} KB per push")
    print(f"worst             {worst:8.1f} ms (target {TARGET_MS:.0f} ms)")


if __name__ == "__main__":
    main()
