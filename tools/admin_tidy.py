"""Make a map's boundary sets a true partition: one region per real place, no overlaps.

"Are you in the same X as me?" needs every point in exactly one X. A map extended in pieces
(tools.extend_palo_alto) gets a second copy of each region that crosses the seam, clipped to a
strip that overlaps the first: inside the strip a point is in both, and either side of it the
same district counts as two. This merges copies of one place and trims what still overlaps.

  python -m tools.admin_tidy san_jose          # rewrites maps/san_jose.json.xz, keeps a .bak
"""
from __future__ import annotations

import re
import sys

import shapely
from shapely.geometry import MultiPolygon, mapping, shape
from shapely.ops import unary_union

GRID = 1e-6                 # degrees (~0.1 m), the precision maps are stored at
MIN_PART = 1e-9             # degrees² (~10 m²): smaller leftovers of a trim are slivers
NUMBERED = {"congressional": "Congressional District", "state_senate": "State Senate District",
            "state_assembly": "State Assembly District"}


def identity(level: str, name: str) -> str:
    """Which real place a region is. Districts are numbered (sources name them "19" or
    "Congressional District 19"); everything else goes by its name."""
    if level in NUMBERED:
        m = re.search(r"\d+", name)
        if m:
            return str(int(m.group()))
    return " ".join(name.lower().split())


def _polygonal(g):
    parts = [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > MIN_PART]
    return None if not parts else parts[0] if len(parts) == 1 else MultiPolygon(parts)


def tidy_level(level: str, regions: list[dict]) -> list[dict]:
    """Merge regions of the same place (keeping the first one's id), then trim each region by
    those before it so no point is in two. Order is kept, so earlier ids keep their land."""
    merged: dict[str, dict] = {}
    for reg in regions:
        key = identity(level, reg["name"])
        g = shape(reg["polygon"]).buffer(0)
        if key in merged:
            merged[key]["geoms"].append(g)
        else:
            merged[key] = {"id": reg["id"], "name": reg["name"], "geoms": [g]}
    out, taken = [], []
    for key, m in merged.items():
        g = shapely.set_precision(unary_union(m["geoms"]), GRID)
        if taken:
            tree = shapely.STRtree(taken)
            near = [taken[i] for i in tree.query(g, predicate="intersects")]
            if near:
                g = shapely.difference(g, unary_union(near), grid_size=GRID)
        g = _polygonal(g)
        if g is None:
            continue
        name = m["name"]
        if level in NUMBERED and key.isdigit():
            name = f"{NUMBERED[level]} {key}"
        out.append({"id": m["id"], "name": name, "polygon": mapping(g)})
        taken.append(g)
    return out


def tidy_admin(admin: dict) -> dict:
    return {level: tidy_level(level, regions) for level, regions in admin.items()}


def overlaps(regions: list[dict], depth_m: float = 0.5) -> list[tuple[str, str, float]]:
    """Pairs of regions whose shared area is still there after shrinking it by `depth_m`.

    Depth, not area: storing at GRID leaves millimetre slivers along every shared border, which no
    player can stand in, while a strip a few metres wide is a real place answering both ways."""
    geoms = [shape(r["polygon"]) for r in regions]
    tree = shapely.STRtree(geoms)
    a, b = tree.query(geoms, predicate="intersects")
    deg = depth_m / 111_320
    found = []
    for i, j in zip(a, b):
        if i < j:
            inner = geoms[i].intersection(geoms[j]).buffer(-deg)
            if not inner.is_empty:
                found.append((regions[i]["name"], regions[j]["name"], inner.area * 111_320 ** 2 * 0.79))
    return found


def main() -> None:
    from hideseek.geo import read_map, write_map

    for map_id in sys.argv[1:] or ["san_jose"]:
        data = read_map(map_id)
        before = {k: (len(v), len(overlaps(v))) for k, v in data.get("admin", {}).items()}
        data["admin"] = tidy_admin(data.get("admin", {}))
        after = {k: (len(v), len(overlaps(v))) for k, v in data["admin"].items()}
        for k in after:
            print(f"{map_id} {k:22} regions {before[k][0]:4} -> {after[k][0]:4}   overlapping pairs {before[k][1]:4} -> {after[k][1]:4}")
        out = write_map(map_id, data, backup=True)
        print(f"wrote {out}")


if __name__ == "__main__":
    main()
