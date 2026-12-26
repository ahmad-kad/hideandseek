"""Headless balance runs: play many all-bot games and report averages.

  python -m tools.simulate --preset three_hunts --units us --games 20
  python -m tools.simulate --preset coalition --size small --income 0.67
"""
from __future__ import annotations

import argparse
import statistics

from hideseek.engine import Game
from hideseek.sim import Sim


def play(seed: int, args) -> dict:
    g = Game(f"sim{seed:05d}", "sim", "Host", sandbox=True, seed=seed)
    settings = {"preset": args.preset, "units": args.units, "size": args.size, "teams": args.teams,
                "income_multiplier": args.income, "map_id": args.map}
    if args.profiles:
        settings["profiles"] = args.profiles.split(",")
    g.handle(g.host_id, {"type": "update_settings", "settings": settings}, 0)
    g.handle(g.host_id, {"type": "add_bots", "per_team": 1}, 0)
    g.handle(g.host_id, {"type": "join_team", "team": None}, 0)
    g.handle(g.host_id, {"type": "start"}, 0)
    sim = Sim(g, seed=seed * 7 + 1)
    t = 0
    while g.phase == "playing" and t < 3600 * 60:
        t += 30
        g.tick(t)
        sim.step(t)
    rounds = [r for r in g.rounds if r.result]
    return {
        "finished": g.phase == "finished",
        "hide_min": [r.result["hide_s"] / 60 for r in rounds],
        "seek_min": [m["elapsed_s"] / 60 for r in rounds for m in r.result["matchups"].values()],
        "bonus_min": [m["bonus_s"] / 60 for r in rounds for m in r.result["matchups"].values()],
        "questions": [len(r.asks) for r in rounds],
        "curses": [len(r.curses) for r in rounds],
        "capped": sum(m["capped"] for r in rounds for m in r.result["matchups"].values()),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preset", default="coalition")
    ap.add_argument("--units", default="us")
    ap.add_argument("--size", default="small")
    ap.add_argument("--teams", type=int, default=4)
    ap.add_argument("--map", default="testville")
    ap.add_argument("--income", type=float, default=1.0)
    ap.add_argument("--profiles", default="")
    ap.add_argument("--games", type=int, default=10)
    args = ap.parse_args()
    runs = [play(i + 1, args) for i in range(args.games)]

    def avg(key):
        vals = [v for r in runs for v in r[key]]
        return f"{statistics.mean(vals):6.1f} (median {statistics.median(vals):.1f})" if vals else "n/a"

    print(f"{args.games} games · preset {args.preset} · {args.size} · {args.units} · income ×{args.income}")
    print(f"  finished            {sum(r['finished'] for r in runs)}/{len(runs)}")
    print(f"  hider score (min)   {avg('hide_min')}")
    print(f"  seek time (min)     {avg('seek_min')}")
    print(f"  bonus held (min)    {avg('bonus_min')}")
    print(f"  questions / round   {avg('questions')}")
    print(f"  curses / round      {avg('curses')}")
    print(f"  capped matchups     {sum(r['capped'] for r in runs)}")


if __name__ == "__main__":
    main()
