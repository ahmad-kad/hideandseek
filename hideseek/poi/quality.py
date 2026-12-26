"""How good is a question? Expected information from each answer, over the area still in play.

For a question asked from a seeker spot, every possible answer keeps some share of the candidate
area. If the shares are p_i, the answer tells the seekers H = -sum p_i log2 p_i bits on average
(1 bit = halves the map, whichever way it goes). A question whose answer is almost certain from
where the seekers stand tells them almost nothing.

Used two ways: the card maker rates a new place layer across the whole map, and the question
advisor ranks what to ask right now from the seekers' position.
"""
from __future__ import annotations

import math

import numpy as np
from shapely.geometry import Point


def outcome_shares(snap, q: dict, seeker: Point, region, zone_radius: float, extra: dict | None = None) -> list[tuple[str, str, float]]:
    """[(value, label, share of `region` kept by that answer)], shares normalised to sum to 1."""
    extra = dict(extra or {})
    A = region.area
    if A <= 0:
        return []
    rows = []
    for value, label in snap.outcomes(q, seeker, extra):
        res = snap.constraint(q, value, seeker, extra, zone_radius, clip=snap.clip_box(region), focus=region)
        if res is None:
            kept = A
        else:
            g, mode = res
            kept = region.intersection(g).area if mode == "in" else region.difference(g).area
        rows.append((value, label, max(kept, 0.0)))
    tot = sum(r[2] for r in rows)
    return [(v, l, a / tot) for v, l, a in rows] if tot > 0 else []


def sampled_shares(snap, q: dict, seeker: Point, sample, extra: dict | None = None) -> list[tuple[str, str, float]] | None:
    """`outcome_shares` estimated from hider spots spread over the region (`snap.sample_points`):
    each spot gets its truthful answer, and a share is the fraction of spots giving it. ~1,500 spots
    put each share within about ±1.3 points, plenty to rank questions, at a fraction of a millisecond
    per question instead of a polygon carve per answer. None when the question has no vector form."""
    xs, ys, pts = sample
    if not len(xs):
        return []
    extra = dict(extra or {})
    values = snap.answer_many(q, xs, ys, pts, seeker, extra)
    if values is None:
        return None
    uniq, counts = np.unique(values.astype(str), return_counts=True)
    share = dict(zip(uniq.tolist(), (counts / len(xs)).tolist()))
    return [(v, l, share.get(v, 0.0)) for v, l in snap.outcomes(q, seeker, extra)]


def bits(shares: list[float]) -> float:
    return -sum(p * math.log2(p) for p in shares if p > 1e-9)


def verdict(mean_bits: float, category: str) -> str:
    scale = 1.6 if category == "tentacles" else 1.0
    b = mean_bits / scale
    return "great" if b >= 0.6 else "ok" if b >= 0.3 else "weak" if b >= 0.1 else "useless"


def rate_question(snap, q: dict, region, seekers: list[Point], zone_radius: float) -> dict:
    per = []
    for s in seekers:
        sh = outcome_shares(snap, q, s, region, zone_radius)
        if sh:
            per.append((bits([x[2] for x in sh]), max(x[2] for x in sh)))
    if not per:
        return {"bits": 0.0, "certain_share": 1.0, "verdict": "useless"}
    mb = sum(b for b, _ in per) / len(per)
    certain = sum(1 for _, m in per if m > 0.95) / len(per)
    return {"bits": round(mb, 2), "certain_share": round(certain, 2), "verdict": verdict(mb, q["category"])}


def sample_seekers(snap, n: int = 14) -> list[Point]:
    """Spread-out seeker spots: every k-th station in a stable order."""
    sids = sorted(snap.stations, key=lambda s: (snap.station_pt[s].y, snap.station_pt[s].x))
    if not sids:
        c = snap.boundary.representative_point()
        return [c]
    k = max(1, len(sids) // n)
    return [snap.station_pt[s] for s in sids[::k]][:n]
