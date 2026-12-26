"""Soak playtest: run randomized all-bot games until a total of game hours is reached, and flag bugs.

Each seed picks its own scenario (map, mode, teams, size, travel, location, house rules), so a seed
alone reproduces a game. Only one compact line per game is kept; `repro` replays a seed with a full
log for `playtest verify` / `playtest render`. The run resumes where it stopped.

  python -m tools.soak run --name m1 --hours 1000000
  python -m tools.soak report --name m1
  python -m tools.soak repro --name m1 --seed 1234
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import random
import re
import signal
import statistics
import subprocess
import time
import traceback
from collections import Counter, defaultdict
from pathlib import Path

from hideseek.engine import GameError

from . import playtest as pt

OUT = Path("output/soak")
GAME_CPU_LIMIT_S = 180          # a game this slow is stuck or pathological: record it and move on
REPLAY_EVERY = 97               # replay ~1% of games from their command log to catch nondeterminism
CHUNK = 64
# macOS kills processes when memory runs out; below this free percentage the soak waits between batches
MIN_FREE_MEMORY_PCT = 18

MAPS = [("san_jose", 6), ("caltrain", 2), ("testville", 2)]
SIZES = [("small", 5), ("medium", 4), ("large", 1)]
TRAVEL = [("transit", 6), ("transit_bus", 2), ("car", 1), ("foot", 1)]


def _pick(rng: random.Random, weighted):
    return rng.choices([v for v, _ in weighted], [w for _, w in weighted])[0]


def scenario(seed: int) -> dict:
    """The game a seed plays. Pure function of the seed: never change it mid-run, or seeds stop reproducing."""
    rng = random.Random(seed * 1_000_003)
    extra = {"size": _pick(rng, SIZES), "travel_mode": _pick(rng, TRAVEL),
             "location_mode": "live" if rng.random() < 0.3 else "honor"}
    if rng.random() < 0.3:
        extra["extra_questions"] = True
    if rng.random() < 0.2:
        extra["scoring"] = rng.choice(["median", "max", "sum"])
    if rng.random() < 0.15:
        extra["income_multiplier"] = rng.choice([0.5, 1.5, 2.0])
    if rng.random() < 0.15:
        extra["shared_income"] = rng.choice(["full", "sqrt", "split"])
    mode = rng.choice(list(pt.MODES))
    return {"seed": seed, "name": f"soak{seed}", "map": _pick(rng, MAPS), "mode": mode,
            "teams": rng.choice([2, 3, 4]), "extra": extra, "out": ""}


# ---------------------------------------------------------------- checked play
def _norm(msg: str) -> str:
    return re.sub(r"\d+(\.\d+)?", "#", msg)[:90]


class CheckedRecorder(pt.Recorder):
    """Recorder that checks invariants after every command and counts what the engine rejected."""

    def __init__(self, game):
        super().__init__(game)
        self.rejected = Counter()
        self.anomalies: list[dict] = []
        self.seek_checked: set[int] = set()

    def __call__(self, pid, cmd, now):
        try:
            super().__call__(pid, cmd, now)
        except GameError as e:
            self.rejected[f"{cmd.get('type')}: {_norm(str(e))}"] += 1
            raise
        g, r = self.g, self.g.round
        if r is None:
            return
        if cmd["type"] == "answer":
            a = r.asks[cmd["ask"]]
            hp = g.hider_point(r)
            if hp is not None and g.base_region().distance(hp) <= 1 and g.carved(r, a["carve_key"]).distance(hp) > 1:
                self.flag("carve_excludes_hider", now, qid=a["qid"], answer=a.get("answer"))
        if r.state == "seeking" and r.idx not in self.seek_checked:
            self.seek_checked.add(r.idx)
            self._check_hider_in_zone(r, now)
        for h in r.hands.values():
            if len(h.cards) > h.limit and not h.pending:
                self.flag("hand_over_limit", now, hand=h.key, n=len(h.cards))

    def _check_hider_in_zone(self, r, now: float):
        """Rules 2 starts every hunt with the hider inside their zone (answers from outside it
        carve the whole map away). Rules 1 games replay with the old behaviour, so skip them."""
        g = self.g
        center = g.zone_center(r)
        if g.rules < 2 or center is None or not r.hider_pos:
            return
        gap = center.distance(g.snap.pt(*r.hider_pos)) - g.zone_radius()
        if gap > 1:
            self.flag("hider_outside_zone", now, round=r.idx, gap_m=round(gap))

    def flag(self, kind: str, now: float, **info):
        if len(self.anomalies) < 20:
            self.anomalies.append({"kind": kind, "t": now, **info})


def _alarm(signum, frame):
    raise TimeoutError(f"game used more than {GAME_CPU_LIMIT_S} s of CPU")


def _end_checks(g, t, rec: CheckedRecorder) -> None:
    if g.phase != "finished":
        rec.flag("unfinished", t, phase=g.phase, round=g.round.idx if g.round else None,
                 state=g.round.state if g.round else None)
    cap = g.cap_seconds()
    for r in g.rounds:
        if not r.result:
            continue
        for tid, m in r.result["matchups"].items():
            if m["elapsed_s"] > cap + pt.TICK_S + 1:
                rec.flag("over_cap", t, round=r.idx, team=tid, elapsed_min=round(m["elapsed_s"] / 60, 1))
            if m["elapsed_s"] < 0 or m["bonus_s"] < 0:
                rec.flag("negative_time", t, round=r.idx, team=tid)
            # first_find ends the other hunts with the round, unresolved by design
            if not m["found"] and not m["capped"] and g.settings["round_end"] == "each_team":
                rec.flag("matchup_unresolved", t, round=r.idx, team=tid)
        if not r.asks and r.result["hide_s"] > 0:
            rec.flag("round_without_questions", t, round=r.idx)


def play_checked(seed: int) -> dict:
    job = scenario(seed)
    t0 = time.process_time()
    out = {"seed": seed, "map": job["map"], "mode": job["mode"], "teams": job["teams"], **job["extra"]}
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(GAME_CPU_LIMIT_S)
    rec = None
    try:
        g, rec, t = pt.simulate(job, CheckedRecorder)
        signal.alarm(0)
        _end_checks(g, t, rec)
        metrics = pt.measure(g, rec)
        out.update(game_h=round(t / 3600, 3), finished=metrics["finished"],
                   rounds=[{k: (round(v, 2) if isinstance(v, float) else v) for k, v in r.items() if k != "hider"}
                           for r in metrics["rounds"]],
                   anomalies=rec.anomalies, rejected=dict(rec.rejected))
        if seed % REPLAY_EVERY == 0:
            got = pt.fingerprint(pt.replay_rows(pt.header_for(job), rec.rows, pt.fingerprint(g, t)), t)
            out["replayed"] = got == pt.fingerprint(g, t)
            if not out["replayed"]:
                rec.flag("replay_diverged", t, run=pt.fingerprint(g, t), replay=got)
                out["anomalies"] = rec.anomalies
    except GameError as e:                       # bots swallow their own rejections, so this is the lobby refusing setup
        signal.alarm(0)
        out.update(game_h=0.0, setup_rejected=_norm(str(e)))
    except Exception as e:                       # a crash is a finding, not a reason to stop the soak
        signal.alarm(0)
        out.update(game_h=0.0, anomalies=[{"kind": "crash", "error": f"{type(e).__name__}: {e}",
                                           "trace": traceback.format_exc(limit=12)}])
    out["cpu_s"] = round(time.process_time() - t0, 2)
    return out


# ---------------------------------------------------------------- driver
def _flawed(row: dict) -> bool:
    return bool(row.get("anomalies"))


def _done(path: Path, version: str) -> tuple[set[int], float]:
    """Seeds already played, and their game hours. A seed with anomalies under older code is
    played again: the fix is what that seed should now confirm."""
    latest: dict[int, dict] = {}
    if path.exists():
        for line in path.open():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:            # a line cut off when the run was stopped
                continue
            latest[row["seed"]] = row
    keep = {s: r for s, r in latest.items() if not (_flawed(r) and r.get("code") != version)}
    return set(keep), sum(r.get("game_h", 0.0) for r in keep.values())


def code_version() -> str:
    """Hash of the engine, bots and this harness: rows from before and after a fix stay apart."""
    import hashlib
    root = Path(__file__).resolve().parent.parent
    h = hashlib.sha1()
    for f in sorted([*root.glob("hideseek/**/*.py"), root / "tools/soak.py", root / "tools/playtest.py"]):
        h.update(f.read_bytes())
    for f in sorted(root.glob("hideseek/maps/*.json.xz")):
        h.update(str(f.stat().st_size).encode())
    return h.hexdigest()[:10]


def free_memory_pct() -> int | None:
    try:
        out = subprocess.run(["sysctl", "-n", "kern.memorystatus_level"], capture_output=True, text=True, timeout=5)
        return int(out.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None                                  # not macOS: no guard


def wait_for_memory() -> None:
    waited = 0
    while (pct := free_memory_pct()) is not None and pct < MIN_FREE_MEMORY_PCT and waited < 1800:
        if waited == 0:
            print(f"memory low ({pct}% free): pausing", flush=True)
        time.sleep(30)
        waited += 30


def _init_worker():
    os.nice(5)                                   # keep the machine usable while the soak runs


def run(args) -> None:
    out = OUT / args.name
    out.mkdir(parents=True, exist_ok=True)
    path = out / "results.jsonl"
    version = code_version()
    done, hours = _done(path, version)
    print(f"resuming with {len(done)} games, {hours:,.0f} game hours" if done else f"new soak -> {path}", flush=True)
    print(f"code {version}", flush=True)
    start, hours0, n_new = time.time(), hours, 0
    seed = args.first_seed
    with mp.get_context("forkserver").Pool(args.workers, initializer=_init_worker, maxtasksperchild=300) as pool, \
            path.open("a") as f:
        while hours < args.hours:
            wait_for_memory()
            batch = []
            while len(batch) < CHUNK * args.workers:
                if seed not in done:
                    batch.append(seed)
                seed += 1
            for row in pool.imap_unordered(play_checked, batch, chunksize=4):
                row["code"] = version
                f.write(json.dumps(row, separators=(",", ":")) + "\n")
                f.flush()                            # a killed run loses at most the games in flight
                hours += row.get("game_h", 0.0)
                n_new += 1
            el = time.time() - start
            rate = (hours - hours0) / el if el else 0.0      # game hours per wall second
            status = {"games": len(done) + n_new, "game_hours": round(hours), "target": args.hours,
                      "elapsed_min": round(el / 60, 1), "game_h_per_s": round(rate, 1),
                      "eta_h": round((args.hours - hours) / rate / 3600, 2) if rate else None, "next_seed": seed,
                      "free_memory_pct": free_memory_pct()}
            (out / "status.json").write_text(json.dumps(status))
            print(json.dumps(status), flush=True)
    print(f"done: {hours:,.0f} game hours in {(time.time() - start) / 3600:.2f} h", flush=True)


# ---------------------------------------------------------------- findings
def rows_of(name: str, history: bool = False):
    """Result rows; the latest per seed unless `history` (a seed re-run after a fix appears twice)."""
    latest: dict[int, dict] = {}
    with (OUT / name / "results.jsonl").open() as f:
        for line in f:
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if history:
                yield row
            latest[row["seed"]] = row
    if not history:
        yield from latest.values()


def _balance_table(title: str, keys: tuple[str, ...], cells: dict) -> list[str]:
    """Rounds grouped by `keys`. "Found" counts rounds where any team found the hider: in
    first_find modes the round ends at the first find, so per-seeker rates would halve there."""
    out = ["", f"## {title}", "",
           f"| {' | '.join(keys)} | rounds | hider score | bonus | found | every team found | nobody found |",
           "|" + "---|" * (len(keys) + 6)]
    for key, rs in sorted(cells.items()):
        se = statistics.stdev(r["hide_min"] for r in rs) / len(rs) ** 0.5 if len(rs) > 1 else float("nan")
        n = len(rs)
        out.append(f"| {' | '.join(map(str, key))} | {n:,} | {statistics.mean(r['hide_min'] for r in rs):.1f} ±{se:.1f} | "
                   f"{statistics.mean(r['bonus_min'] for r in rs):.1f} | {sum(r['found'] > 0 for r in rs) / n:.0%} | "
                   f"{sum(r['found'] == r['seekers'] for r in rs) / n:.0%} | {sum(r['found'] == 0 for r in rs) / n:.0%} |")
    return out


def report(args) -> None:
    games = hours = cpu = 0.0
    kinds, examples, rejected, setup = Counter(), defaultdict(list), Counter(), Counter()
    cells, by_place = defaultdict(list), defaultdict(list)
    replays = [0, 0]
    for row in rows_of(args.name):
        games += 1
        hours += row.get("game_h", 0.0)
        cpu += row.get("cpu_s", 0.0)
        if "setup_rejected" in row:
            setup[row["setup_rejected"]] += 1
        for a in row.get("anomalies", []):
            key = a["kind"] if a["kind"] != "crash" else f"crash: {a['error'][:80]}"
            kinds[key] += 1
            if len(examples[key]) < 5:
                examples[key].append(row["seed"])
        rejected.update(row.get("rejected", {}))
        if "replayed" in row:
            replays[0] += 1
            replays[1] += row["replayed"]
        for r in row.get("rounds", []):
            cells[(row["mode"], row["teams"])].append(r)
            by_place[(row["map"], row.get("travel_mode", "transit"), row.get("size", "small"))].append(r)
    latest_ok = {r["seed"] for r in rows_of(args.name) if not _flawed(r)}
    fixed = Counter()
    for row in rows_of(args.name, history=True):
        if _flawed(row) and row["seed"] in latest_ok:
            a = row["anomalies"][0]
            fixed[f"{a['kind']}: {a.get('error', a.get('qid', ''))[:80]}"] += 1
    lines = [f"# Soak {args.name}: {games:,.0f} games, {hours:,.0f} game hours, {cpu / 3600:,.1f} CPU hours", "",
             f"Replay spot checks: {replays[1]}/{replays[0]} identical.", "", "## Anomalies", ""]
    lines += [f"- {k}: {n} (seeds {', '.join(map(str, examples[k]))})" for k, n in kinds.most_common()] or ["- none"]
    if fixed:
        lines += ["", "## Anomalies fixed during the run (seed re-played clean on newer code)", ""]
        lines += [f"- {k}: {n}" for k, n in fixed.most_common()]
    lines += ["", "## Setups the lobby refused", ""]
    lines += [f"- {k}: {n}" for k, n in setup.most_common()] or ["- none"]
    lines += ["", "## Bot commands the engine rejected (top 25)", ""]
    lines += [f"- {k}: {n}" for k, n in rejected.most_common(25)] or ["- none"]
    lines += _balance_table("Balance by mode and teams (all scenarios pooled)", ("mode", "teams"), cells)
    lines += _balance_table("Balance by map, travel and size (all modes pooled)", ("map", "travel", "size"), by_place)
    text = "\n".join(lines) + "\n"
    (OUT / args.name / "report.md").write_text(text)
    print(text)


def repro(args) -> None:
    """Replay one seed with a full command log, ready for `playtest verify` or `playtest render`."""
    job = scenario(args.seed)
    print(json.dumps(job))
    g, rec, t = pt.simulate(job, CheckedRecorder)
    _end_checks(g, t, rec)
    path = OUT / args.name / f"seed{args.seed}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    pt.write_log(path, pt.header_for(job), rec.rows, pt.fingerprint(g, t))
    print(f"{len(rec.rows)} commands, game {t / 3600:.1f} h, phase {g.phase} -> {path}")
    for a in rec.anomalies:
        print("  ", a)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("--name", required=True)
    p.add_argument("--hours", type=float, default=1_000_000)
    p.add_argument("--first-seed", type=int, default=1)
    p.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    p = sub.add_parser("report")
    p.add_argument("--name", required=True)
    p = sub.add_parser("repro")
    p.add_argument("--name", required=True)
    p.add_argument("--seed", type=int, required=True)
    args = ap.parse_args()
    {"run": run, "report": report, "repro": repro}[args.cmd](args)


if __name__ == "__main__":
    main()
