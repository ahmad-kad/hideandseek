"""Accelerated playtests: all-bot games run in-process, logged, measured, and replayed into timelapses.

No server, no browser, no real-time waiting: the game clock jumps 30 s per tick, so a five-hour
game takes seconds. Every command is written to a JSONL log, and the log alone rebuilds the game
(the same replay the server does on restart), so timelapses are rendered afterwards from the log.

  python -m tools.playtest run --map san_jose --games 6              # every mode x 2/3/4 teams
  python -m tools.playtest run --modes shared_pressure --teams 3 --set shared_income=split
  python -m tools.playtest verify output/playtests/run/shared_pressure_3t_s1.jsonl
  python -m tools.playtest render output/playtests/run/shared_pressure_3t_s1.jsonl
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import statistics
import subprocess
import tempfile
import warnings
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from hideseek.engine import RULES_VERSION, Game, GameError
from hideseek.sim import Sim

TICK_S = 30
MAX_GAME_S = 60 * 3600
OUT = Path("output/playtests")

# deck: who the hider draws for; info: who sees each answer on their map
MODES = {
    "coalition": [{"preset": "coalition"}],                                   # shared deck, shared info
    "shared_pressure": [{"preset": "shared_pressure"}],                       # shared deck, private info
    "three_hunts": [{"preset": "three_hunts"}],                               # deck per seeker, private info
    "open_book_split_deck": [{"preset": "coalition"}, {"deck_mode": "independent"}],  # deck per seeker, shared info
}
MODE_LABELS = {
    "coalition": "shared deck · shared info",
    "shared_pressure": "shared deck · private info",
    "three_hunts": "deck per seeker · private info",
    "open_book_split_deck": "deck per seeker · shared info",
}


# ---------------------------------------------------------------- play
class Recorder:
    """Executes commands like the server does and keeps the log plus per-hand card counts."""

    def __init__(self, game: Game):
        self.g, self.rows = game, []
        self.cards = defaultdict(lambda: {"offered": 0, "kept": 0})   # (round, hand_key) -> counts

    def __call__(self, pid: str, cmd: dict, now: float) -> None:
        g = self.g
        draw = None
        if cmd.get("type") == "keep" and g.round:
            for h in g.round.hands.values():
                for p in h.pending:
                    if p["id"] == cmd.get("draw"):
                        draw = (h.key, len(p["cards"]))
        g.handle(pid, cmd, now)                     # GameError propagates and nothing is logged
        self.rows.append([now, pid, cmd])
        if draw:
            c = self.cards[(g.round.idx, draw[0])]
            c["offered"] += draw[1]
            c["kept"] += len(cmd.get("uids", []))


def setup_commands(mode: str, teams: int, map_id: str, extra: dict) -> list[dict]:
    first, *more = MODES[mode]
    cmds = [{"type": "update_settings", "settings": {**first, "teams": teams, "map_id": map_id}}]
    cmds += [{"type": "update_settings", "settings": m} for m in more]
    if extra:
        cmds.append({"type": "update_settings", "settings": extra})
    return cmds + [{"type": "add_bots", "per_team": 1}, {"type": "join_team", "team": None}, {"type": "start"}]


def simulate(job: dict, rec_cls=None) -> tuple[Game, Recorder, float]:
    """Play one all-bot game to the end (or MAX_GAME_S). Returns the game, its recorder and the final clock."""
    warnings.filterwarnings("ignore")
    logging.disable(logging.WARNING)
    seed = job["seed"]
    g = Game(f"pt{seed:06d}", job["name"], "Host", sandbox=True, seed=seed)
    rec = (rec_cls or Recorder)(g)
    for cmd in setup_commands(job["mode"], job["teams"], job["map"], job["extra"]):
        rec(g.host_id, cmd, 0)
    sim = Sim(g, seed=seed * 7 + 1, executor=rec)
    t = 0
    while g.phase == "playing" and t < MAX_GAME_S:
        t += TICK_S
        g.tick(t)
        sim.step(t)
    return g, rec, t


def header_for(job: dict) -> dict:
    return {"game": {"id": f"pt{job['seed']:06d}", "name": job["name"], "host": "Host", "seed": job["seed"],
                     "rules": RULES_VERSION},
            "tick_s": TICK_S, "mode": job["mode"], "teams": job["teams"], "map": job["map"], "extra": job["extra"]}


def write_log(path: Path, header: dict, rows: list, end: dict) -> None:
    with path.open("w") as f:
        f.write(json.dumps({"header": header}) + "\n")
        for row in rows:
            f.write(json.dumps(row, separators=(",", ":")) + "\n")
        f.write(json.dumps({"end": end}) + "\n")


def play(job: dict) -> dict:
    g, rec, t = simulate(job)
    metrics = measure(g, rec)
    header = header_for(job)
    path = Path(job["out"]) / f"{job['name']}.jsonl"
    write_log(path, header, rec.rows, fingerprint(g, t))
    return {**header, "log": str(path), "metrics": metrics}


def fingerprint(g: Game, t: float) -> dict:
    return {"t": t, "phase": g.phase, "version": g.version, "log_lines": len(g.log),
            "totals": {k: round(v["hide_s"], 3) for k, v in g.totals.items()}}


def measure(g: Game, rec: Recorder) -> dict:
    rounds = []
    for r in g.rounds:
        if not r.result:
            continue
        mt = r.result["matchups"]
        asked = defaultdict(int)
        for a in r.asks.values():
            asked[a["team"]] += 1
        hands = {k: dict(v) for (ri, k), v in rec.cards.items() if ri == r.idx}
        seek_h = sum(m["elapsed_s"] for m in mt.values()) / 3600
        rounds.append({
            "hider": r.hider, "seekers": len(mt), "hide_min": r.result["hide_s"] / 60,
            "seek_min": statistics.mean(m["elapsed_s"] for m in mt.values()) / 60,
            "bonus_min": statistics.mean(m["bonus_s"] for m in mt.values()) / 60,
            "found": sum(m["found"] for m in mt.values()), "capped": sum(m["capped"] for m in mt.values()),
            "questions": len(r.asks), "per_seeker_q": statistics.mean(asked.get(t, 0) for t in mt),
            "kept": sum(h["kept"] for h in hands.values()), "offered": sum(h["offered"] for h in hands.values()),
            "kept_per_seek_h": sum(h["kept"] for h in hands.values()) / seek_h if seek_h else 0.0,
            "curses": len(r.curses),
        })
    return {"finished": g.phase == "finished", "rounds": rounds}


def _value(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def run(args) -> None:
    out = OUT / args.name
    out.mkdir(parents=True, exist_ok=True)
    extra = {k: _value(v) for k, v in (kv.split("=", 1) for kv in args.set)}
    jobs = [{"mode": m, "teams": n, "seed": s, "map": args.map, "extra": extra, "out": str(out),
             "name": f"{m}_{n}t_s{s}"}
            for m in args.modes for n in args.teams for s in range(1, args.games + 1)]
    print(f"{len(jobs)} games on {args.map} with {args.workers} workers -> {out}")
    with ProcessPoolExecutor(args.workers) as pool:
        results = list(pool.map(play, jobs))
    (out / "results.json").write_text(json.dumps(results, indent=1))
    report = summarize(results, args)
    (out / "report.md").write_text(report)
    print(report)


def summarize(results: list[dict], args) -> str:
    groups = defaultdict(list)
    for r in results:
        groups[(r["mode"], r["teams"])].extend(r["metrics"]["rounds"])
    mean = lambda rows, k: statistics.mean(x[k] for x in rows) if rows else float("nan")
    # standard error: a gap between two cells smaller than about twice this is noise from bot luck
    se = lambda rows, k: statistics.stdev(x[k] for x in rows) / len(rows) ** 0.5 if len(rows) > 1 else float("nan")
    lines = [f"# Playtest: {args.name} ({args.map}, {args.games} games per cell"
             + (f", {' '.join(args.set)}" if args.set else "") + ")", "",
             "| mode | teams | hider score | seek | bonus | bonus share | cards kept/round | kept per seek-hour | "
             "questions/seeker | curses/round | found | capped | finished |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for (mode, teams), rows in sorted(groups.items(), key=lambda x: (list(MODES).index(x[0][0]), x[0][1])):
        fin = sum(r["metrics"]["finished"] for r in results if r["mode"] == mode and r["teams"] == teams)
        n = sum(1 for r in results if r["mode"] == mode and r["teams"] == teams)
        matchups = sum(x["seekers"] for x in rows)
        lines.append(
            f"| {mode} ({MODE_LABELS[mode]}) | {teams} | {mean(rows, 'hide_min'):.0f} ±{se(rows, 'hide_min'):.0f} min | "
            f"{mean(rows, 'seek_min'):.0f} | {mean(rows, 'bonus_min'):.1f} ±{se(rows, 'bonus_min'):.1f} | {mean(rows, 'bonus_min') / mean(rows, 'hide_min'):.0%} | "
            f"{mean(rows, 'kept'):.1f} | {mean(rows, 'kept_per_seek_h'):.2f} | {mean(rows, 'per_seeker_q'):.1f} | "
            f"{mean(rows, 'curses'):.1f} | "
            f"{sum(x['found'] for x in rows) / matchups:.0%} | {sum(x['capped'] for x in rows) / matchups:.0%} | {fin}/{n} |")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- replay
def load(path: str):
    rows = [json.loads(line) for line in Path(path).read_text().splitlines()]
    return rows[0]["header"], [r for r in rows[1:-1]], rows[-1]["end"]


def replay(path: str, on_step=None) -> Game:
    return replay_rows(*load(path), on_step=on_step)


def replay_rows(header: dict, rows: list, end: dict, on_step=None) -> Game:
    """Rebuild a game from its log, ticking on the same 30 s grid the run used.

    Every command in the log sits on a tick boundary (bots act right after a tick), so replaying
    ticks and commands in that order reproduces the run exactly."""
    warnings.filterwarnings("ignore")
    logging.disable(logging.WARNING)
    h = header["game"]
    # logs written before rules were versioned were played under rules 1
    g = Game(h["id"], h["name"], h["host"], sandbox=True, seed=h["seed"], rules=h.get("rules", 1))
    i = 0
    while i < len(rows) and rows[i][0] == 0:
        g.handle(rows[i][1], rows[i][2], 0)
        i += 1
    t = 0
    while t < end["t"]:
        t += header["tick_s"]
        g.tick(t)
        while i < len(rows) and rows[i][0] <= t:
            try:
                g.handle(rows[i][1], rows[i][2], rows[i][0])
            except GameError as e:
                raise RuntimeError(f"replay diverged at row {i}: {e}") from e
            i += 1
        if on_step:
            on_step(g, t)
    return g


def verify(args) -> None:
    for path in args.logs:
        _, _, end = load(path)
        g = replay(path)
        got = fingerprint(g, end["t"])
        print(("OK  " if got == end else "DIFF"), path, "" if got == end else f"\n  run    {end}\n  replay {got}")


# ---------------------------------------------------------------- timelapse
def render(args) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import PathPatch
    from matplotlib.path import Path as MPath
    from shapely.geometry import MultiPolygon, Polygon

    header, _, end = load(args.log)
    frames = Path(tempfile.mkdtemp(prefix="pt_frames_"))
    paper, ink = "#f3ead7", "#3b2a20"

    def patch(geom, **kw):
        polys = list(geom.geoms) if isinstance(geom, MultiPolygon) else [geom] if isinstance(geom, Polygon) else []
        verts, codes = [], []
        for p in polys:
            for ring in [p.exterior, *p.interiors]:
                xy = list(ring.coords)
                verts += xy
                codes += [MPath.MOVETO] + [MPath.LINETO] * (len(xy) - 2) + [MPath.CLOSEPOLY]
        return PathPatch(MPath(verts, codes), **kw) if verts else None

    state = {"n": 0, "last_v": None, "last_t": -1e9, "base": None}
    fig = plt.figure(figsize=(14, 8.4), dpi=args.dpi, facecolor=paper)
    ax = fig.add_axes([0.0, 0.0, 0.64, 1.0])
    side = fig.add_axes([0.65, 0.02, 0.34, 0.96])

    def draw_base(g):
        snap = g.snap
        area = g.play_geom()
        ax.set_facecolor("#a8c4cc")
        ax.add_patch(patch(area, facecolor="#efe5cf", edgecolor=ink, lw=1.2, zorder=1))
        for line in snap.lines.values():
            pts = [snap.station_pt[s] for s in line["stations"] if s in snap.station_pt]
            if len(pts) > 1:
                ax.plot([p.x for p in pts], [p.y for p in pts], color=line.get("color") or "#888", lw=2, alpha=.8, zorder=2)
        x0, y0, x1, y1 = area.bounds
        pad = 0.04 * max(x1 - x0, y1 - y0)
        ax.set_xlim(x0 - pad, x1 + pad)
        ax.set_ylim(y0 - pad, y1 + pad)
        ax.set_aspect("equal")
        ax.axis("off")
        state["base"] = set(ax.patches) | set(ax.lines)

    def frame(g, t):
        r = g.round
        changed = g.version != state["last_v"]
        if not (changed and t - state["last_t"] >= args.min_gap * 60) and t - state["last_t"] < args.max_gap * 60:
            return
        state["last_v"], state["last_t"] = g.version, t
        if state["base"] is None:
            draw_base(g)
        for a in list(ax.patches) + list(ax.lines) + list(ax.collections) + list(ax.texts):
            if a not in state["base"]:
                a.remove()
        snap = g.snap
        color = {tid: g.teams[tid]["color"] for tid in g.teams}
        if r and r.state != "over":
            area = g.play_geom()
            shared = len(r.carves) == 1
            for key in r.carves:
                reg = g.carved(r, key)
                c = ink if shared else color.get(key, ink)
                ruled = area.difference(reg)
                p = patch(ruled, facecolor=c if not shared else "#3b2a20", alpha=.16 if shared else .08, edgecolor="none", zorder=3)
                if p:
                    ax.add_patch(p)
                p = patch(reg, facecolor="none", edgecolor=c, lw=2.2, zorder=4)
                if p:
                    ax.add_patch(p)
            for tid, pos in r.positions.items():
                q = snap.pt(*pos)
                ax.scatter([q.x], [q.y], s=110, color=color[tid], edgecolor="white", lw=1.6, zorder=6)
            if r.hider_pos:
                q = snap.pt(*r.hider_pos)
                ax.scatter([q.x], [q.y], s=260, marker="*", color=color[r.hider], edgecolor=ink, lw=1.2, zorder=7)
        side.clear()
        side.axis("off")
        side.set_xlim(0, 1)
        side.set_ylim(0, 1)
        hh, mm = divmod(int(t // 60), 60)
        side.text(0, .97, "HIDE X SEEK  playtest", color=ink, fontsize=15, weight="bold", va="top")
        side.text(0, .925, f"{header['mode']} ({MODE_LABELS.get(header['mode'], '')}), {header['teams']} teams",
                  color="#7a5a40", fontsize=9.5, va="top")
        side.text(0, .875, f"game time {hh:02d}:{mm:02d}", color=ink, fontsize=13, va="top", family="monospace")
        y = .82
        if r:
            side.text(0, y, f"Round {r.idx + 1}/{len(g.order)} · {g.teams[r.hider]['name']} hiding · {r.state}",
                      color=color[r.hider], fontsize=11.5, weight="bold", va="top")
            y -= .05
            for tid, m in r.matchups.items():
                el = g._matchup_elapsed(r, m, t) / 60
                n_q = sum(1 for a in r.asks.values() if a["team"] == tid)
                tag = "found" if m.found else "capped" if m.capped else "hunting"
                side.text(0, y, f"{g.teams[tid]['name']:<11} {el:5.0f} min  {n_q:2d} q  {tag}",
                          color=color[tid], fontsize=10.5, va="top", family="monospace")
                y -= .036
            y -= .012
            for key, h in r.hands.items():
                bonus = g._bonus_seconds(h) / 60
                who = "shared hand" if key == "shared" else f"hand vs {g.teams[key]['name']}"
                side.text(0, y, f"hider {who}: {len(h.cards)} cards, +{bonus:.0f} min", color=ink, fontsize=10, va="top")
                y -= .033
        y -= .02
        side.text(0, y, "Totals (hiding time)", color="#7a5a40", fontsize=9.5, va="top")
        y -= .035
        for tid, v in sorted(g.totals.items(), key=lambda x: -x[1]["hide_s"]):
            side.text(0, y, f"{g.teams[tid]['name']:<11} {v['hide_s'] / 60:6.1f} min", color=color[tid], fontsize=10.5,
                      va="top", family="monospace")
            y -= .033
        y -= .02
        for e in [e for e in g.log if e.get("kind") in ("answer", "found", "round_end", "phase", "endgame", "curse")][-7:]:
            side.text(0, y, e["text"][:58], color=ink, fontsize=8.6, va="top", wrap=True)
            y -= .03
        fig.savefig(frames / f"{state['n']:05d}.png", facecolor=paper)
        state["n"] += 1

    replay(args.log, on_step=frame)
    out = Path(args.out or Path(args.log).with_suffix(".mp4"))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(args.fps), "-i", str(frames / "%05d.png"),
                    "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-c:v", "libx264", "-crf", "23", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", str(out)], check=True)
    print(f"{state['n']} frames -> {out} ({state['n'] / args.fps:.1f} s at {args.fps} fps, game {end['t'] / 3600:.1f} h)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("--name", default="run")
    p.add_argument("--map", default="san_jose")
    p.add_argument("--modes", nargs="+", default=list(MODES), choices=list(MODES))
    p.add_argument("--teams", nargs="+", type=int, default=[2, 3, 4])
    p.add_argument("--games", type=int, default=6)
    p.add_argument("--set", nargs="*", default=[], help="extra settings, key=value (value parsed as JSON if it can be)")
    p.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    p = sub.add_parser("verify")
    p.add_argument("logs", nargs="+")
    p = sub.add_parser("render")
    p.add_argument("log")
    p.add_argument("--out")
    p.add_argument("--fps", type=int, default=12)
    p.add_argument("--dpi", type=int, default=100)
    p.add_argument("--min-gap", type=float, default=2, help="game minutes between frames when something changes")
    p.add_argument("--max-gap", type=float, default=20, help="game minutes between frames when nothing does")
    args = ap.parse_args()
    {"run": run, "verify": verify, "render": render}[args.cmd](args)


if __name__ == "__main__":
    main()
