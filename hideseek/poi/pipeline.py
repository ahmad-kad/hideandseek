"""Place ingestion: spec -> fetch -> normalise -> conflate -> coverage check -> rate -> freeze.

    layer = build_layer(snapshot, spec, {"osm": fetch_fn, "atp": fetch_fn}, log=print)
    save_layer(map_id, layer)

Stages
  1. resolve   spec (brand / category / OSM tags / file) -> label, wording, point-or-area
  2. fetch     each chosen source, over the map's bounding box plus a margin
  3. normalise one feature shape; clip; drop records without coordinates
  4. conflate  merge the same place seen by several sources (within CONFLATE_M, or inside the
               same area); keep the highest-priority source's name, every source's record id
  5. coverage  "nearest McDonald's" is only right if the true nearest one was fetched. For every
               sampled spot in the play area the nearest fetched place must be closer than the edge
               of the fetched box; if not, refetch with a wider margin (up to MAX_MARGIN_M)
  6. rate      expected information of the matching / measuring / tentacles questions over the
               map's hiding area, from spread-out station spots
  7. freeze    sorted, rounded features + provenance + coverage + ratings, ready for save_layer
"""
from __future__ import annotations

import datetime as dt
import math
from typing import Callable

import shapely
from shapely.geometry import Point, box, mapping, shape

from . import catalog, quality
from .sources import LICENSES

CONFLATE_M = 80.0
START_MARGIN_M = 15_000.0
MAX_MARGIN_M = 150_000.0
Fetch = Callable[[dict, list], list]


class IngestError(Exception):
    pass


def bbox_with_margin(snap, margin_m: float) -> list[float]:
    w, s, e, n = shapely.bounds(snap.proj.to_ll(snap.boundary)).tolist()
    lat = (s + n) / 2
    dlat = margin_m / 110_574
    dlon = margin_m / (111_320 * math.cos(math.radians(lat)))
    return [s - dlat, w - dlon, n + dlat, e + dlon]


def _geom_m(snap, f):
    return snap.proj.to_m(shape(f["geom"])).buffer(0) if f.get("geom") else Point(snap.proj.fwd(f["lon"], f["lat"]))


def conflate(snap, by_source: list[tuple[str, list[dict]]]) -> list[dict]:
    """Merge duplicates across (and within) sources. Earlier sources win names and shapes."""
    kept: list[dict] = []
    geoms: list = []
    for src, feats in by_source:
        tree = shapely.STRtree(geoms) if geoms else None
        new = []
        grid: dict[tuple, list[int]] = {}       # places added from this same source, bucketed
        cellsz = CONFLATE_M * 4
        for f in feats:
            g = _geom_m(snap, f)
            hit = None
            if tree is not None:
                for j in tree.query(g, predicate="dwithin", distance=CONFLATE_M):
                    hit = int(j)
                    break
            if hit is None:
                x0, y0, x1, y1 = g.bounds
                cand = {k for cx in range(int((x0 - CONFLATE_M) // cellsz), int((x1 + CONFLATE_M) // cellsz) + 1)
                        for cy in range(int((y0 - CONFLATE_M) // cellsz), int((y1 + CONFLATE_M) // cellsz) + 1)
                        for k in grid.get((cx, cy), [])}
                for k in sorted(cand):
                    if new[k][0].distance(g) <= CONFLATE_M:
                        hit = len(kept) + k
                        break
            if hit is None:
                new.append((g, {**f, "srcs": [f["src"]]}))
                x0, y0, x1, y1 = g.bounds
                for cx in range(int(x0 // cellsz), int(x1 // cellsz) + 1):
                    for cy in range(int(y0 // cellsz), int(y1 // cellsz) + 1):
                        grid.setdefault((cx, cy), []).append(len(new) - 1)
            else:
                target = kept[hit] if hit < len(kept) else new[hit - len(kept)][1]
                if f["src"] not in target["srcs"]:
                    target["srcs"].append(f["src"])
                if not target.get("geom") and f.get("geom"):
                    target["geom"], target["lon"], target["lat"] = f["geom"], f["lon"], f["lat"]
                    if hit < len(kept):
                        geoms[hit] = g
                    else:
                        new[hit - len(kept)] = (g, target)
                if not target.get("addr") and f.get("addr"):
                    target["addr"] = f["addr"]
        for g, f in new:
            kept.append(f)
            geoms.append(g)
    for f in kept:
        f.pop("src", None)
    return kept


def coverage(snap, feats: list[dict], fetched_bbox: list[float]) -> dict:
    """Is the nearest fetched place always closer than the unfetched world? Checked on a grid
    over the play area plus its outline (seekers and hiders are both inside it)."""
    if not feats:
        return {"complete": False, "worst_gap_m": None, "max_nearest_m": None}
    s, w, n, e = fetched_bbox
    edge = snap.proj.to_m(box(w, s, e, n)).exterior
    geoms = [_geom_m(snap, f) for f in feats]
    tree = shapely.STRtree(geoms)
    B = snap.boundary
    step = max(500.0, math.sqrt(B.area) / 30)
    x0, y0, x1, y1 = B.bounds
    pts = [Point(x, y) for x in _frange(x0, x1, step) for y in _frange(y0, y1, step)]
    pts = [p for p in pts if B.covers(p)]
    pts += [Point(c) for poly in getattr(B, "geoms", [B]) for c in shapely.segmentize(poly.exterior, step).coords]
    worst, maxnn = 0.0, 0.0
    for p in pts:
        dn = geoms[int(tree.nearest(p))].distance(p)
        maxnn = max(maxnn, dn)
        worst = max(worst, dn - edge.distance(p))
    return {"complete": worst <= 0, "worst_gap_m": round(worst, 1), "max_nearest_m": round(maxnn, 1)}


def _frange(a, b, step):
    x = a + step / 2
    while x < b:
        yield x
        x += step


def build_layer(snap, spec: dict, sources: dict[str, Fetch], log: Callable[[str], None] = print,
                margin_m: float = START_MARGIN_M, zone_radius: float = 402.336) -> dict:
    if not sources:
        raise IngestError("Pick at least one source")
    key = catalog.layer_key(spec)
    desc = catalog.describe(spec)
    log(f"Layer '{desc['label']}' ({key}) from {', '.join(sources)}")
    rounds = 0
    while True:
        rounds += 1
        bbox = bbox_with_margin(snap, margin_m)
        by_source, prov = [], []
        for name, fetch in sources.items():
            try:
                feats = [f for f in fetch(spec, bbox) if f.get("lon") is not None and f.get("lat") is not None]
            except Exception as ex:  # noqa: BLE001 - one failing source shouldn't sink the others
                log(f"  ! {name} failed: {ex}")
                prov.append({"source": name, "error": str(ex)})
                continue
            log(f"  {name}: {len(feats)} places within {margin_m / 1000:.0f} km of the map")
            by_source.append((name, feats))
            prov.append({"source": name, "raw": len(feats), "license": LICENSES.get(name, "see source"),
                         "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")})
        if not by_source:
            raise IngestError("Every source failed")
        feats = conflate(snap, by_source)
        cov = coverage(snap, feats, bbox)
        if cov["complete"] or not feats or rounds >= 3 or margin_m >= MAX_MARGIN_M:
            break
        margin_m = min(MAX_MARGIN_M, max(margin_m * 2, cov["max_nearest_m"] * 1.25 + 2000))
        log(f"  nearest place can be {cov['max_nearest_m'] / 1000:.1f} km away: widening the search to {margin_m / 1000:.0f} km")
    if not feats:
        raise IngestError(f"No {desc['plural']} found within {margin_m / 1000:.0f} km of this map")
    for p in prov:
        if "raw" in p:
            p["kept"] = sum(1 for f in feats if any(s.split(":")[0] == p["source"] for s in f["srcs"]))

    # stable order (tentacles answers refer to places by index)
    feats.sort(key=lambda f: (round(f["lat"], 5), round(f["lon"], 5), f["name"]))
    out_feats = []
    for f in feats:
        o = {"name": f["name"], "lon": round(f["lon"], 6), "lat": round(f["lat"], 6), "srcs": f["srcs"][:6]}
        if f.get("addr"):
            o["addr"] = f["addr"]
        if f.get("geom"):
            o["geom"] = mapping(shapely.set_precision(shape(f["geom"]), 1e-6))
        out_feats.append(o)
    inside = sum(1 for f in feats if snap.boundary.covers(_geom_m(snap, f).representative_point()))
    multi = sum(1 for f in feats if len({x.split(":")[0] for x in f["srcs"]}) > 1)
    log(f"  {len(out_feats)} after merging ({inside} inside the play area, {multi} confirmed by 2+ sources)")
    if not cov["complete"]:
        log(f"  ! coverage incomplete: some spots may have a nearer {desc['singular']} outside the data "
            f"(by up to {cov['worst_gap_m']:.0f} m)")

    layer = {"key": key, "spec": spec, "label": desc["label"], "singular": desc["singular"], "plural": desc["plural"],
             "area": desc["area"], "features": out_feats, "provenance": prov,
             "coverage": cov | {"margin_m": margin_m, "bbox": [round(x, 5) for x in bbox]},
             "counts": {"total": len(out_feats), "inside": inside, "multi_source": multi},
             "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
             "questions": {"matching": True, "measuring": True, "tentacles": {"enabled": False, "reach_m": desc["reach"]}}}
    layer["quality"] = rate_layer(snap, layer, zone_radius)
    t = layer["quality"].get("tentacles", {})
    layer["questions"]["tentacles"]["enabled"] = t.get("verdict") in ("great", "ok")
    for cat in ("matching", "measuring"):
        if layer["quality"][cat]["verdict"] == "useless":
            layer["questions"][cat] = False
    log("  ratings: " + ", ".join(f"{c} {v['verdict']} ({v['bits']} bits)" for c, v in layer["quality"].items() if isinstance(v, dict) and "bits" in v))
    return layer


def rate_layer(snap, layer: dict, zone_radius: float) -> dict:
    """Rate each question type for this layer over the map's hiding area."""
    from ..geo import Snapshot

    raw = dict(snap.raw)
    raw["pois"] = dict(raw.get("pois") or {}) | {layer["key"]: layer["features"]}
    tmp = Snapshot(raw)
    region = tmp.candidate_region(zone_radius) if tmp.stations else tmp.boundary
    seekers = quality.sample_seekers(tmp)
    k = layer["key"]
    out = {}
    for cat in ("matching", "measuring"):
        q = {"id": f"{cat}.{k}", "category": cat, "kind": "poi", "layer": k}
        out[cat] = quality.rate_question(tmp, q, region, seekers, zone_radius)
    reach = (layer.get("questions", {}).get("tentacles") or {}).get("reach_m") or catalog.MILE
    q = {"id": f"tentacles.{k}", "category": "tentacles", "kind": "poi", "layer": k, "reach": reach}
    rt = quality.rate_question(tmp, q, region, seekers, zone_radius)
    reachable = [len(tmp.within_reach(k, s, reach)) for s in seekers]
    rt["two_plus_share"] = round(sum(1 for n in reachable if n >= 2) / max(1, len(reachable)), 2)
    if rt["two_plus_share"] < 0.3:
        rt["verdict"] = "weak" if rt["verdict"] in ("great", "ok") else rt["verdict"]
    out["tentacles"] = rt
    notes = []
    if layer["counts"]["inside"] <= 1:
        notes.append(f"Only {layer['counts']['inside']} inside the play area: matching is nearly always 'yes'.")
    if rt["two_plus_share"] < 0.3:
        notes.append(f"Fewer than 2 within {reach / catalog.MILE:.1f} mi of most stations: tentacles would rarely have a choice.")
    if not layer["coverage"]["complete"]:
        notes.append("The data may miss a nearer one just outside the search area; widen the margin or add a source.")
    out["notes"] = notes
    return out
