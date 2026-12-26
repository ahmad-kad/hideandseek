"""Frozen map snapshot, answer computation and carving.

The snapshot is the single map of record. Geometry is done in a local
equirectangular projection in metres around the map centre, which is accurate
to well under 1% at city and region scale.
"""
from __future__ import annotations

import hashlib
import json
import lzma
import math
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import shapely
from scipy.spatial import cKDTree
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box, mapping, shape
from shapely.ops import unary_union

from .units import fmt
from .elevation import ElevationGrid
from . import weather as wx


def fmt_elev(m: float, units: str) -> str:
    return f"{round(m * 3.28084):,} ft" if units == "us" else f"{round(m):,} m"


MAPS_DIR = Path(__file__).parent / "maps"
_ELEV: dict[str, "ElevationGrid | None"] = {}
_POP: dict[str, dict | None] = {}
SEA_LEVEL_SLACK_M = 1.0   # answers within this many metres of each other count for both sides
DENSITY_ANSWERS = {"more": ("denser", "More crowded"), "less": ("sparser", "Same or emptier")}
WEATHER_SLACK = 0.05      # weather readings this close count for both sides (contours aren't exact)
WEATHER_PAD_M = 60.0      # and the carved side is widened by this, for the same reason
WEATHER_BOUNDS_PAD = 0.02 # degrees past the map box, so edge spots still read inside the grid
ZONE_QUAD_SEGS = 32       # hiding-zone discs: 128-gons, within 1 m of the true circle at game radii
ZONE_INRADIUS = math.cos(math.pi / (4 * ZONE_QUAD_SEGS))   # inner radius of that polygon / its radius


# GEOS releases the GIL, so a big buffer union split over a few threads finishes 1.5-2.5x sooner.
GEOS_THREADS = 4
_GEOS_POOL = ThreadPoolExecutor(max_workers=GEOS_THREADS, thread_name_prefix="geos")
PARALLEL_MIN_PARTS = 24
WARM_THREADS = 3
RULING_ONLY_LAYERS = {"bridge", "restaurant"}   # kept for curse rulings; no question uses their cells
LINE_TARGETS = {"coastline", "water", "river", "admin_border", "infra_line"}   # measured to lines only, never to an inside
VERTEX_GAP_M = 40.0
# Drawn boundary sets only (answers keep the exact polygons): clipping slivers and tiny
# unincorporated pockets otherwise read as stray dashes scattered over the map.
DISPLAY_MIN_PART_M2 = 20_000     # 2 ha
DISPLAY_MIN_HOLE_M2 = 250_000    # 0.25 km2, about a 500 m block
# Requests run on server threads; the constraint cache's LRU shuffle must not interleave.
_CONS_LOCK = threading.Lock()
# GEOS 3.11 prepared geometries are not thread-safe: preparing writes an index into the geometry in
# place, and predicates build more of it lazily, so two threads testing one geometry crash the
# process. Map features stay prepared (the speed-up is large) and their tests take this lock;
# carved maps, which views and previews share, are only ever prepared as private copies.
_PREPARED_LOCK = threading.Lock()


def prepared_copy(geom):
    """A prepared copy of `geom` that no other thread can see (WKB keeps every coordinate exact)."""
    own = shapely.from_wkb(shapely.to_wkb(geom))
    shapely.prepare(own)
    return own


# Unions here are snap-rounded to this grid. GEOS 3.11's floating union can drop a hole when it
# merges big overlapping rings (soak seed 2029: a ward border's buffer lost its 5 km² middle, and a
# "further" answer then carved the hider out); the fixed-precision overlay is robust to that.
UNION_GRID_M = 0.01


def buffer_union(parts, r: float, quad_segs: int = 16):
    """Union of every part buffered by `r`."""
    def one(chunk):
        return shapely.union_all(shapely.buffer(chunk, r, quad_segs=quad_segs), grid_size=UNION_GRID_M)
    if len(parts) < PARALLEL_MIN_PARTS:
        return one(parts)
    return shapely.union_all(list(_GEOS_POOL.map(one, np.array_split(parts, GEOS_THREADS))), grid_size=UNION_GRID_M)


def clip_rect(g, x0: float, y0: float, x1: float, y1: float):
    """`g` cut to a box. GEOS's fast rectangle clip throws on zero-area slivers that overlays leave
    behind (soak seed 485: a triangle 3e-13 m wide, "Invalid number of points in LinearRing"), and
    can return a self-crossing ring that a later difference reads inside out (soak seed 14546: a
    valid border buffer came back invalid and carving it away kept the strip instead). The general
    intersection handles both."""
    try:
        out = shapely.clip_by_rect(g, x0, y0, x1, y1)
        if shapely.is_valid(out):
            return out
    except shapely.errors.GEOSException:
        pass
    return polygonal(shapely.intersection(g, box(x0, y0, x1, y1), grid_size=UNION_GRID_M))


def polygonal(g):
    """Only the area parts of `g`. Overlays of touching shapes leave zero-area lines and points
    behind; a hiding region is an area, and those leftovers would count as reaching a zone."""
    if g.geom_type in ("Polygon", "MultiPolygon"):
        return g
    polys = [p for p in shapely.get_parts(shapely.get_parts(g)) if p.geom_type == "Polygon" and not p.is_empty]
    if not polys:
        return Polygon()
    return polys[0] if len(polys) == 1 else shapely.MultiPolygon(polys)


def _display_shape(g):
    """`g` (metres) without slivers or pinhole gaps, for drawing. The largest part always stays,
    so a region clipped down to a scrap by the play edge still shows."""
    parts = sorted((p for p in shapely.get_parts(polygonal(g)) if not p.is_empty), key=lambda p: -p.area)
    if not parts:
        return g
    kept = [Polygon(p.exterior, [h for h in p.interiors if Polygon(h).area >= DISPLAY_MIN_HOLE_M2])
            for i, p in enumerate(parts) if i == 0 or p.area >= DISPLAY_MIN_PART_M2]
    return kept[0] if len(kept) == 1 else shapely.MultiPolygon(kept)


def overlay(a, b, op: str):
    """a ∩ b ("in") or a − b ("out"), area parts only. GEOS can throw on nearly-coincident edges
    after many carves (non-noded intersections); repair both sides and, failing that, snap to a
    1 cm grid."""
    fn = shapely.intersection if op == "in" else shapely.difference
    try:
        return polygonal(fn(a, b))
    except shapely.errors.GEOSException:
        a, b = shapely.make_valid(a), shapely.make_valid(b)
        try:
            return polygonal(fn(a, b))
        except shapely.errors.GEOSException:
            return polygonal(fn(a, b, grid_size=0.01))


def elevation_for(map_id: str) -> "ElevationGrid | None":
    if map_id not in _ELEV:
        _ELEV[map_id] = ElevationGrid.load(MAPS_DIR / f"{map_id}.elev.npz")
    return _ELEV[map_id]


def population_for(map_id: str) -> dict | None:
    """Tract id -> people per km², baked by `hideseek.population`; None when the map has none."""
    if map_id not in _POP:
        path = MAPS_DIR / f"{map_id}.pop.json"
        _POP[map_id] = json.loads(path.read_text()) if path.exists() else None
    return _POP[map_id]


@dataclass
class Proj:
    lon0: float
    lat0: float

    def __post_init__(self):
        self.kx = math.cos(math.radians(self.lat0)) * 111_320.0
        self.ky = 110_574.0

    def fwd(self, lon, lat):
        return ((lon - self.lon0) * self.kx, (lat - self.lat0) * self.ky)

    def inv(self, x, y):
        return (x / self.kx + self.lon0, y / self.ky + self.lat0)

    def to_m(self, geom):
        return shapely.transform(geom, lambda c: np.column_stack(((c[:, 0] - self.lon0) * self.kx,
                                                                  (c[:, 1] - self.lat0) * self.ky)))

    def to_ll(self, geom):
        return shapely.transform(geom, lambda c: np.column_stack((c[:, 0] / self.kx + self.lon0,
                                                                  c[:, 1] / self.ky + self.lat0)))


@dataclass
class Snapshot:
    raw: dict
    # A mode filter (rail only, and so on) shares the heavy polygons with the full map
    # instead of projecting every district a second time.
    share: Snapshot | None = None
    proj: Proj = field(init=False)

    def __post_init__(self):
        r = self.raw
        self._views: dict = {}
        self._near: dict = {}
        self._vor: dict[str, list] = {}
        self._admin_disp: dict = {}
        self._disp: dict | None = None
        self.id = r["id"]
        self.name = r["name"]
        parent = self.share
        if parent is not None:
            self.proj = parent.proj
            self.boundary = parent.boundary
            self.water = parent.water
            self.coastline = parent.coastline
            self.rivers = parent.rivers
            self.infra_lines = parent.infra_lines
            self.pois = parent.pois
            self.poi_pt = parent.poi_pt
            self.poi_geom = parent.poi_geom
            self.poi_meta = parent.poi_meta
            self.admin = parent.admin
            self.world = parent.world
            self._elev_regions = parent._elev_regions
            self._index_transit()
            return
        for st in r["stations"]:
            st.setdefault("modes", [st.get("mode") or "train"])
        self.proj = Proj(*r["center"])
        P = self.proj
        self.boundary = P.to_m(shape(r["boundary"])).buffer(0)
        self.water = [P.to_m(shape(w)).buffer(0) for w in r.get("water", [])]
        self.coastline = [P.to_m(shape(c)) for c in r.get("coastline", [])]
        self.rivers = [P.to_m(shape(c)) for c in r.get("rivers", [])]
        # infrastructure lines (freeways, power lines): kind -> line pieces, measured to like rivers
        self.infra_lines = {k: [P.to_m(shape(c)) for c in v] for k, v in (r.get("infra_lines") or {}).items() if v}
        self._index_transit()
        self.pois = {k: v for k, v in r.get("pois", {}).items() if v}
        self.poi_pt = {k: [Point(P.fwd(p["lon"], p["lat"])) for p in v] for k, v in self.pois.items()}
        # areas (parks, campuses) keep their outline; distance to them is measured to the edge
        self.poi_geom = {k: [P.to_m(shape(p["geom"])).buffer(0) if p.get("geom") else self.poi_pt[k][i]
                             for i, p in enumerate(v)] for k, v in self.pois.items()}
        self.poi_meta = dict(r.get("poi_meta") or {})
        self.admin = {}
        for level, regions in r.get("admin", {}).items():
            self.admin[level] = [(reg["id"], reg["name"], P.to_m(shape(reg["polygon"])).buffer(0)) for reg in regions]
        bx = self.boundary.bounds
        pad = 200_000
        self.world = box(bx[0] - pad, bx[1] - pad, bx[2] + pad, bx[3] + pad)
        self._elev_regions: dict = {}

    def _index_transit(self):
        r = self.raw
        P = self.proj
        for st in r["stations"]:
            st.setdefault("modes", [st.get("mode") or "train"])
        self.stations = {s["id"]: s for s in r["stations"]}
        self.station_pt = {s["id"]: Point(P.fwd(s["lon"], s["lat"])) for s in r["stations"]}
        self.lines = {l["id"]: l for l in r["lines"]}
        self.station_lines = {sid: set() for sid in self.stations}
        for l in r["lines"]:
            for sid in l["stations"]:
                self.station_lines.setdefault(sid, set()).add(l["id"])

    @property
    def elev(self) -> "ElevationGrid | None":
        return elevation_for(self.id)

    def elevation_at(self, p: Point) -> float | None:
        if self.elev is None:
            return None
        return self.elev.at(*self.ll(p))

    def elevation_region(self, level: float, below: bool):
        """Area at or below (or at or above) `level`, in projected metres, widened by
        one grid cell so rounding never carves out the true answer."""
        key = (round(level, 1), below)
        if key not in self._elev_regions:
            g = self.elev
            cell = max((g.e - g.w) / (g.wd - 1) * self.proj.kx, (g.n - g.s) / (g.h - 1) * self.proj.ky)
            lvl = level + SEA_LEVEL_SLACK_M if below else level - SEA_LEVEL_SLACK_M
            reg = g.region(lvl, below, self.proj.to_m)
            self._elev_regions[key] = reg.buffer(cell, 8) if not reg.is_empty else reg
        return self._elev_regions[key]

    @property
    def density(self) -> dict | None:
        return population_for(self.id) if "tract" in self.admin else None

    def density_at(self, p: Point) -> float:
        """People per km² in the tract holding p; outside every tract counts as empty."""
        rid = self.admin_at("tract", p)[0]
        return float((self.density or {}).get(rid, 0.0))

    def density_many(self, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        if "_tract_tree" not in self.__dict__:
            dens = self.density or {}
            tracts = self.admin["tract"]
            self._tract_tree = (shapely.STRtree([poly for _, _, poly in tracts]),
                                np.array([float(dens.get(rid, 0.0)) for rid, _, _ in tracts]))
        tree, vals = self._tract_tree
        out = np.zeros(len(xs))
        pt_i, poly_i = tree.query(shapely.points(xs, ys), predicate="within")
        out[pt_i] = vals[poly_i]
        return out

    def density_region(self, mine: float, more: bool):
        """Tracts denser than `mine` (the "more" answer), or the rest of the map, in metres."""
        key = ("density", mine, more)
        cache = self.__dict__.setdefault("_wx_regions", {})
        if key not in cache:
            dens = self.density or {}
            polys = [poly for rid, _, poly in self.admin["tract"] if (dens.get(rid, 0.0) > mine) == more]
            if not more:
                polys.append(self.outside("tract"))
            cache[key] = unary_union(polys) if polys else Polygon()
        return cache[key]

    def weather_bounds(self) -> tuple[float, float, float, float]:
        """The lon/lat box a weather grid must cover for this map."""
        x0, y0, x1, y1 = self.boundary.bounds
        w, s = self.proj.inv(x0, y0)
        e, n = self.proj.inv(x1, y1)
        pad = WEATHER_BOUNDS_PAD
        return (round(float(w) - pad, 4), round(float(s) - pad, 4), round(float(e) + pad, 4), round(float(n) + pad, 4))

    def weather_region(self, grid: dict, metric: str, seeker: Point, value: str):
        """Where the reading is at least (the "more" answer) or at most the seekers' own, in metres."""
        more = value == wx.METRICS[metric]["more"][0]
        f = wx.field(grid, metric)
        mine = f.at(*self.ll(seeker))
        key = (grid.get("t"), json.dumps(grid["bounds"]), metric, round(mine, 3), more)
        cache = self.__dict__.setdefault("_wx_regions", {})
        if key not in cache:
            slack = wx.METRICS[metric].get("slack", WEATHER_SLACK)
            level = mine - slack if more else mine + slack
            reg = wx.upsampled(grid, metric).region(level, below=not more, to_m=self.proj.to_m)
            if len(cache) > 64:
                cache.clear()
            cache[key] = reg.buffer(WEATHER_PAD_M, 4) if not reg.is_empty else reg
        return cache[key]

    def view(self, modes: frozenset) -> "Snapshot":
        """The same map with only the stations/lines of these travel modes."""
        if not modes:
            return self
        if modes not in self._views:
            raw = dict(self.raw)
            raw["stations"] = [st for st in self.raw["stations"] if set(st["modes"]) & modes]
            keep = {st["id"] for st in raw["stations"]}
            raw["lines"] = [l for l in self.raw["lines"] if l.get("mode", "train") in modes or not l.get("mode")]
            raw["lines"] = [{**l, "stations": [x for x in l["stations"] if x in keep]} for l in raw["lines"]]
            v = Snapshot(raw, share=self)
            v._full = self
            self._views[modes] = v
        return self._views[modes]

    @property
    def admin_meta(self) -> dict:
        meta = dict(self.raw.get("admin_meta") or {})
        for k, v in self.admin.items():
            meta.setdefault(k, {"label": k.replace("_", " ").title(), "source": "map", "color": "#7a5c2e"})
            meta[k]["count"] = len(v)
        return meta

    def features(self) -> dict:
        """What the map contains, for filtering cards that need bridges, water, etc."""
        return {"bridges": len(self.pois.get("bridge", [])) if "bridge" in self.raw.get("pois", {}) else None,
                "water": bool(self.water or self.coastline)}

    # ---------- identity ----------
    @property
    def hash(self) -> str:
        # Dumping the whole map (the district polygons alone are ~11 MB) on every
        # game view was the expensive part of each websocket push.
        cached = self.__dict__.get("_hash")
        if cached:
            return cached
        if self.share is not None:
            body = f"{self.share.hash}|{','.join(sorted(self.stations))}|{','.join(sorted(self.lines))}"
            digest = hashlib.sha256(body.encode()).hexdigest()[:16]
        else:
            digest = hashlib.sha256(json.dumps(self.raw, sort_keys=True).encode()).hexdigest()[:16]
        self._hash = digest
        return digest

    def layers_summary(self) -> dict:
        """What the map offers (a snapshot never changes after loading, so this is built once)."""
        cached = self.__dict__.get("_summary")
        if cached is None:
            cached = self._summary = self._layers_summary()
        return cached

    def _layers_summary(self) -> dict:
        return {
            "poi": {k: len(v) for k, v in self.pois.items()},
            "poi_meta": {k: {x: m[x] for x in ("label", "singular", "plural", "questions", "area", "custom", "spec") if x in m}
                         for k, m in self.poi_meta.items()},
            "admin_meta": self.admin_meta,
            "admin": list(self.admin.keys()),
            "coastline": bool(self.coastline),
            "water": bool(self.water),
            "rivers": bool(self.rivers),
            "infra_lines": {k: len(v) for k, v in self.infra_lines.items()},
            "stations": len(self.stations),
            "area_km2": round(self.boundary.area / 1e6, 1),
            "elevation": self.elev.stats() if self.elev is not None else None,
            "density": self.density is not None,
        }

    def suggest_size(self) -> str:
        n = len(self.stations)
        return "small" if n <= 100 else "medium" if n <= 500 else "large"

    # ---------- helpers ----------
    def pt(self, lon: float, lat: float) -> Point:
        return Point(self.proj.fwd(lon, lat))

    def ll(self, p: Point) -> tuple[float, float]:
        return self.proj.inv(p.x, p.y)

    # ---------- "nearest X" ----------
    # Canonical rule, shared by answers and carving so they can never disagree:
    #   * standing inside an area feature (a park) -> that feature (lowest index if areas overlap);
    #   * otherwise the feature with the nearest *sample*: a point feature is its own sample, an area
    #     feature is sampled every SAMPLE_M metres along its outline (within SAMPLE_M/2 of the true edge).
    # The cells below are exactly the sets of points for which each feature is the canonical nearest.
    SAMPLE_M = 25.0

    @property
    def _map_cache(self) -> dict:
        """Cache for things that don't depend on the stations (places, borders, water): a mode
        view shares its parent's, so a rail-only game doesn't rebuild the Voronoi cells."""
        return self.share._map_cache if self.share is not None else self._near

    def _samples(self, layer: str, subset: tuple | None):
        key = ("samples", layer, subset)
        cache = self._map_cache
        if key not in cache:
            geoms = self.poi_geom[layer]
            idxs = subset if subset is not None else tuple(range(len(geoms)))
            pts, owner, seen = [], [], set()
            for i in idxs:
                g = geoms[i]
                if g.geom_type == "Point":
                    coords = [(g.x, g.y)]
                else:
                    rings = [poly.exterior for poly in getattr(g.simplify(5), "geoms", [g.simplify(5)])
                             if poly.geom_type == "Polygon"]
                    coords = [c for ring in rings for c in shapely.segmentize(ring, self.SAMPLE_M).coords]
                for c in coords:
                    k = (round(c[0], 2), round(c[1], 2))
                    if k not in seen:
                        seen.add(k)
                        pts.append(Point(c))
                        owner.append(i)
            areas = [(i, geoms[i]) for i in idxs if geoms[i].geom_type != "Point"]
            with _PREPARED_LOCK:
                shapely.prepare([g for _, g in areas])
            # A k-d tree answers nearest-sample queries ~10x faster than an STRtree of points
            # (GEOS pays ~6 us per query, which the advisor's 600-point samples multiply).
            kd = cKDTree(shapely.get_coordinates(np.asarray(pts, dtype=object)))
            cache[key] = (pts, np.asarray(owner), kd, areas,
                          shapely.STRtree([g for _, g in areas]) if areas else None)
        return cache[key]

    def nearest(self, layer: str, p: Point, subset: tuple | None = None) -> tuple[int, float]:
        """(feature index, distance in metres) under the canonical rule."""
        pts, owner, kd, areas, atree = self._samples(layer, subset)
        if atree is not None:
            inside = [areas[j][0] for j in atree.query(p, predicate="intersects")]
            if inside:
                return min(inside), 0.0
        d, j = kd.query((p.x, p.y))
        return int(owner[j]), float(d)

    def cells(self, layer: str, subset: tuple | None = None) -> dict:
        """{feature index: region where it is the canonical nearest}, partitioning the world."""
        key = ("cells", layer, subset)
        cache = self._map_cache
        if key in cache:
            return cache[key]
        pts, owner, _, areas, _ = self._samples(layer, subset)
        owner = owner.tolist()
        idxs = sorted(set(owner) | {i for i, _ in areas})
        if len(idxs) == 1:
            out = {idxs[0]: self.world}
        else:
            # Shapely 2.1 returns cells in input order. 2.0 does not, so each cell is
            # matched to the sample it contains (a Voronoi cell holds exactly one site).
            vor = shapely.voronoi_polygons(MultiPoint(pts), extend_to=self.world)
            locator = shapely.STRtree(pts)
            parts: dict[int, list] = {}
            for cell in vor.geoms:
                j = int(locator.nearest(cell.representative_point()))
                parts.setdefault(owner[j], []).append(cell)
            out = {i: shapely.union_all(parts.get(i, [])).intersection(self.world) for i in idxs}
            # standing inside an area wins; overlapping areas go to the lowest index (processed last).
            # A cell only ever grows by its own area, so the cells an area can touch are those whose
            # first shape or own area meets it: two tree lookups instead of testing every cell.
            cell_tree = shapely.STRtree([out[k] for k in idxs])
            area_tree = shapely.STRtree([g for _, g in areas])
            for i, g in sorted(areas, key=lambda a: -a[0]):
                near = {idxs[j] for j in cell_tree.query(g)} | {areas[j][0] for j in area_tree.query(g)}
                for k in near:
                    if k != i and out[k].intersects(g):
                        out[k] = out[k].difference(g)
                out[i] = out[i].union(g)
        cache[key] = out
        return out

    def voronoi(self, layer: str) -> list:
        """Cells in feature order (kept for older callers)."""
        c = self.cells(layer)
        return [c[i] for i in range(len(self.poi_geom[layer]))]

    def within_reach(self, layer: str, seeker: Point, reach: float) -> tuple:
        """Features whose canonical distance from the seekers is within `reach` (tentacles)."""
        out = []
        for i, g in enumerate(self.poi_geom[layer]):
            if g.distance(seeker) > reach + self.SAMPLE_M:
                continue
            if g.geom_type == "Point" or g.covers(seeker):
                d = g.distance(seeker)
            else:
                d = self.nearest(layer, seeker, (i,))[1]
            if d <= reach:
                out.append(i)
        return tuple(out)

    def nearest_station(self, p: Point) -> str:
        sids, _ = self._station_index()
        return sids[int(self._nearest_station_indexes([p])[0])]

    def _hider_station(self, p: Point, extra: dict) -> str:
        """Committed station when the hider has one, otherwise the station nearest `p`."""
        hs = extra.get("hider_station")
        return hs if hs in self.stations else self.nearest_station(p)

    def admin_at(self, level: str, p: Point):
        for rid, name, poly in self.admin[level]:
            if poly.covers(p):
                return rid, name, poly
        # Outside every region (a boundary set that covers only part of the map):
        # "outside" is its own region, so it matches other places outside.
        return None, "outside any", self.outside(level)

    def outside(self, level: str):
        key = ("outside", level)
        if key not in self._vor:
            self._vor[key] = self.world.difference(unary_union([poly for _, _, poly in self.admin[level]]))
        return self._vor[key]

    def measure_geom(self, kind: str, layer: str | None):
        key = ("measure", kind, layer)
        if key not in self._vor:
            self._vor[key] = self._measure_geom(kind, layer)
        return self._vor[key]

    def measure_distance(self, kind: str, layer: str | None, p: Point) -> float:
        """Distance from `p` to a measuring target; the same value as measure_geom(...).distance(p),
        found through the piece index instead of scanning every vertex of the merged shape."""
        return float(self.measure_distance_many(kind, layer, [p])[0])

    def measure_distance_many(self, kind: str, layer: str | None, pts) -> np.ndarray:
        """`measure_distance` for each point. Missing targets read as infinite."""
        pts = np.asarray(pts)
        out = np.full(len(pts), np.inf)
        if not len(pts):
            return out
        tree = self._distance_index(kind, layer)
        if not len(tree.geometries):
            return out
        # Array queries return shape (2, n): input index, then tree index.
        idx, dist = tree.query_nearest(pts, all_matches=False, return_distance=True)
        out[np.asarray(idx[0], dtype=int)] = dist
        return out

    def _line_source(self, kind: str, layer: str | None):
        """Raw line pieces a measuring question measures to. Borders keep each outline separate."""
        if kind == "coastline":
            return self.coastline
        if kind == "water":
            return [w.boundary for w in self.water]
        if kind == "river":
            return self.rivers
        if kind == "infra_line":
            return self.infra_lines[layer]
        if kind == "admin_border":
            lvl = layer if layer in self.admin else next(iter(self.admin))
            return [poly.boundary for _, _, poly in self.admin[lvl]]
        raise ValueError(kind)

    def _measure_geom(self, kind: str, layer: str | None):
        if kind == "poi":
            return unary_union(self.poi_geom[layer])
        if kind == "rail_station":
            return unary_union(list(self.station_pt.values()))
        src = self._line_source(kind, layer)
        if kind == "admin_border":
            from shapely.ops import linemerge
            edges = unary_union(src)
            return linemerge(edges) if edges.geom_type == "MultiLineString" else edges
        return unary_union(src)

    def _zone_set(self, radius: float):
        """(station ids, zone discs, STRtree over the discs) for one zone radius."""
        key = ("zones", round(radius, 3))
        if key not in self._near:
            sids = list(self.station_pt)
            discs = shapely.buffer(shapely.points([(p.x, p.y) for p in self.station_pt.values()]), radius, quad_segs=ZONE_QUAD_SEGS) \
                if sids else np.array([], dtype=object)
            self._near[key] = (sids, {s: i for i, s in enumerate(sids)}, discs, shapely.STRtree(discs))
        return self._near[key]

    def _inner_zones(self, radius: float):
        """Discs strictly inside each zone polygon (in _zone_set order): the polygon holds the open
        circle of radius r * ZONE_INRADIUS, and these stop half a metre short of it."""
        key = ("inner_zones", round(radius, 3))
        if key not in self._near:
            sids, _, discs, _ = self._zone_set(radius)
            self._near[key] = shapely.buffer(shapely.points([(p.x, p.y) for p in self.station_pt.values()]),
                                             radius * ZONE_INRADIUS - 0.5, quad_segs=ZONE_QUAD_SEGS) \
                if sids else np.array([], dtype=object)
        return self._near[key]

    def inner_boundary(self, radius: float):
        """The play boundary shrunk by `radius` (prepared): where a whole hiding zone fits."""
        key = ("inner_boundary", round(radius, 3))
        if key not in self._map_cache:
            g = self.boundary.buffer(-radius)
            shapely.prepare(g)          # a new geometry, not yet visible to other threads
            self._map_cache[key] = g
        return self._map_cache[key]

    def _zones_near(self, station_ids, radius: float, focus=None):
        """Union of the stations' zones, or only of those touching `focus` when the result will
        just be overlaid on it: fewer discs to merge and a smaller shape to overlay."""
        if focus is not None and station_ids:
            sids, index, discs, tree = self._zone_set(radius)
            near = {sids[i] for i in tree.query(focus, predicate="intersects")}
            station_ids = [s for s in station_ids if s in near]
        return self.zones(station_ids, radius) if station_ids else Polygon()

    def zones(self, station_ids, radius: float):
        sids = frozenset(station_ids)
        key = ("zone_union", round(radius, 3), sids)
        cache = self._near.setdefault("zone_unions", {})
        if key not in cache:
            _, index, discs, _ = self._zone_set(radius)
            cache[key] = shapely.union_all(discs[[index[s] for s in sids]]) if sids else Polygon()
            if len(cache) > 256:
                cache.pop(next(iter(cache)))
        return cache[key]

    def candidate_region(self, radius: float):
        key = ("candidate", round(radius, 3))
        if key not in self._near:
            self._near[key] = self.zones(self.stations.keys(), radius).intersection(self.boundary)
        return self._near[key]

    # ---------- answers ----------
    def answer(self, q: dict, hider: Point, seeker: Point, extra: dict) -> dict:
        """Truthful answer for a question given the hider's real position.
        Returns {"value": ..., "label": ...}."""
        cat = q["category"]
        if cat == "radar":
            d = extra.get("distance") or q["distance"]
            hit = hider.distance(seeker) <= d
            return {"value": "hit" if hit else "miss", "label": "Hit" if hit else "Miss"}
        if cat == "thermometer":
            start = self.pt(*extra["start"])
            hotter = hider.distance(seeker) < hider.distance(start)
            return {"value": "hotter" if hotter else "colder", "label": "Hotter" if hotter else "Colder"}
        if cat == "matching":
            kind = q["kind"]
            if kind == "poi":
                same = self.nearest(q["layer"], hider)[0] == self.nearest(q["layer"], seeker)[0]
            elif kind == "admin":
                same = self.admin_at(q["layer"], hider)[0] == self.admin_at(q["layer"], seeker)[0]
            elif kind == "transit_line":
                hs = self._hider_station(hider, extra)
                ss = self.nearest_station(seeker)
                same = bool(self.station_lines[hs] & self.station_lines[ss])
            elif kind == "station_name_length":
                hs = self._hider_station(hider, extra)
                ss = self.nearest_station(seeker)
                a, b = len(self.stations[hs]["name"]), len(self.stations[ss]["name"])
                return {"value": "same" if a == b else ("longer" if a > b else "shorter"),
                        "label": "Same length" if a == b else ("No, longer" if a > b else "No, shorter")}
            else:
                raise ValueError(kind)
            return {"value": "yes" if same else "no", "label": "Yes" if same else "No"}
        if q.get("source") == "weather" or cat == "weather":
            f = wx.field(extra["weather"], q["kind"])
            more = f.at(*self.ll(hider)) > f.at(*self.ll(seeker))
            label = wx.METRICS[q["kind"]]["more" if more else "less"]
            return {"value": label[0], "label": label[1]}
        if q.get("source") == "population":
            more = self.density_at(hider) > self.density_at(seeker)
            label = DENSITY_ANSWERS["more" if more else "less"]
            return {"value": label[0], "label": label[1]}
        if cat == "measuring" and q["kind"] == "sea_level":
            closer = self.elevation_at(hider) < self.elevation_at(seeker)
            return {"value": "closer" if closer else "further",
                    "label": "Closer (lower)" if closer else "Further (higher)"}
        if cat == "measuring":
            kind, layer = q["kind"], q.get("layer")
            closer = self.measure_distance(kind, layer, hider) < self.measure_distance(kind, layer, seeker)
            return {"value": "closer" if closer else "further", "label": "Closer" if closer else "Further"}
        if cat == "tentacles":
            reach = q["reach"]
            if hider.distance(seeker) > reach:
                return {"value": "out", "label": "Out of reach"}
            idxs = self.within_reach(q["layer"], seeker, reach)
            if not idxs:
                return {"value": "null", "label": "Nothing in reach of the seekers"}
            best = self.nearest(q["layer"], hider, idxs)[0]
            return {"value": str(best), "label": self.pois[q["layer"]][best]["name"]}
        if cat == "photo":
            return {"value": "photo", "label": "Photo sent"}
        raise ValueError(cat)

    # ---------- answers for many hider spots at once (question advisor) ----------
    def nearest_many(self, layer: str, pts, subset: tuple | None = None) -> np.ndarray:
        """`nearest(...)[0]` for an array of points: inside an area wins (lowest index), else nearest sample."""
        spts, owner, kd, areas, atree = self._samples(layer, subset)
        _, idx = kd.query(shapely.get_coordinates(np.asarray(pts)))
        out = owner[idx].astype(int)
        if atree is not None:
            # bbox candidates, then a prepared point-in-area test (the tree's own "intersects"
            # predicate re-scans each outline for every point: ~10x slower on park outlines)
            pi, ai = atree.query(pts)
            with _PREPARED_LOCK:
                hit = shapely.intersects(atree.geometries[ai], np.asarray(pts)[pi])
            pi, ai = pi[hit], ai[hit]
            if len(pi):
                area_idx = np.array([i for i, _ in areas])[ai]
                order = np.lexsort((area_idx, pi))
                pi, area_idx = pi[order], area_idx[order]
                first = np.r_[True, pi[1:] != pi[:-1]]
                out[pi[first]] = area_idx[first]
        return out

    def _station_index(self):
        if "station_tree" not in self._near:
            sids = list(self.station_pt)
            self._near["station_tree"] = (sids, shapely.STRtree(list(self.station_pt.values())))
        return self._near["station_tree"]

    def _nearest_station_indexes(self, pts) -> np.ndarray:
        """Index into `_station_index` of the nearest station. Equal distances keep the earlier station,
        the same station `min(..., key=distance)` returns."""
        sids, tree = self._station_index()
        pts = np.asarray(pts)
        out = np.full(len(pts), -1, dtype=int)
        if not len(pts) or not sids:
            return out
        inp, idx = tree.query_nearest(pts, all_matches=True)
        order = np.lexsort((idx, inp))
        inp, idx = inp[order], idx[order]
        first = np.r_[True, inp[1:] != inp[:-1]]
        out[inp[first]] = idx[first]
        return out

    def _distance_index(self, kind: str, layer: str | None):
        """STRtree over small pieces of a measuring target, so distances from many points are cheap."""
        key = ("dist_tree", kind, layer)
        cache = self._near if kind == "rail_station" else self._map_cache
        if key not in cache:
            if kind == "poi":
                parts = list(self.poi_geom[layer])
            elif kind == "rail_station":
                parts = list(self.station_pt.values())
            else:
                # raw outlines, not the merged measure_geom: a shared border listed twice changes no
                # distance or buffer, and skipping the union saves seconds on district maps
                src = self._line_source(kind, layer)
                parts = []
                for part in shapely.get_parts(shapely.get_parts(np.array(src, dtype=object))):
                    c = shapely.get_coordinates(part)
                    if len(c) < 2:
                        parts.append(part)
                        continue
                    # Pieces of up to 33 points sharing their end points. A small closed outline must
                    # still come out as two open pieces: GEOS buffers a closed line with a false hole.
                    step = 32
                    if len(c) > 2 and np.array_equal(c[0], c[-1]):
                        step = min(step, max(1, (len(c) - 1) // 2))
                    for s in range(0, len(c) - 1, step):
                        parts.append(LineString(c[s:s + step + 1]))
            cache[key] = shapely.STRtree(parts)
        return cache[key]

    def _vertex_index(self, kind: str, layer: str | None) -> cKDTree:
        """k-d tree over a line target's vertices, densified to VERTEX_GAP_M apart: the nearest
        vertex is never more than VERTEX_GAP_M / 2 further away than the line itself."""
        key = ("dist_kd", kind, layer)
        cache = self._map_cache
        if key not in cache:
            lines = self._distance_index(kind, layer).geometries
            cache[key] = cKDTree(shapely.get_coordinates(shapely.segmentize(lines, VERTEX_GAP_M)))
        return cache[key]

    def within_many(self, kind: str, layer: str | None, xs: np.ndarray, ys: np.ndarray, pts, d: float) -> np.ndarray:
        """Is each point within `d` metres of the target (same as an STRtree dwithin query)?"""
        tree = self._distance_index(kind, layer)
        if kind not in LINE_TARGETS:
            out = np.zeros(len(xs), dtype=bool)
            hit, _ = tree.query(pts, predicate="dwithin", distance=d)
            out[hit] = True
            return out
        near, _ = self._vertex_index(kind, layer).query(np.column_stack([xs, ys]),
                                                        distance_upper_bound=d + VERTEX_GAP_M)
        out = near <= d
        # only spots within half a gap of the threshold can be decided wrongly by the vertices
        unsure = np.flatnonzero(~out & (near - VERTEX_GAP_M / 2 <= d))
        if len(unsure):
            hit, _ = tree.query(np.asarray(pts)[unsure], predicate="dwithin", distance=d)
            out[unsure[hit]] = True
        return out

    def warm(self, log=None) -> None:
        """Build the lookup structures questions use (place cells, distance indexes), so the first
        preview or answer in a game doesn't pay for them. Safe to run in a background thread: a
        request racing it at worst builds the same entry twice."""
        import time
        t0 = time.monotonic()
        self._station_index()

        def warm_layer(layer: str) -> None:
            self._distance_index("poi", layer)
            if layer not in RULING_ONLY_LAYERS:
                self.cells(layer)

        # Its own pool: warming takes seconds and must not queue ahead of previews on _GEOS_POOL.
        # Biggest layers first, so no worker is left on one long build at the end.
        layers = sorted(self.poi_geom, key=lambda k: -len(self.poi_geom[k]))
        with ThreadPoolExecutor(max_workers=WARM_THREADS, thread_name_prefix="warm") as pool:
            list(pool.map(warm_layer, layers))
        for kind, present in (("coastline", self.coastline), ("water", self.water), ("river", self.rivers)):
            if present:
                self._vertex_index(kind, None)
        for key in self.infra_lines:
            self._vertex_index("infra_line", key)
        for level in self.admin:
            self._vertex_index("admin_border", level)
            self.outside(level)
        if self.elev is not None:
            # the first contour also pays matplotlib's import and font setup (~0.5 s)
            self.elevation_region(0.0, True)
        if log:
            log(f"warmed {self.id} in {time.monotonic() - t0:.1f} s")

    def answer_many(self, q: dict, xs: np.ndarray, ys: np.ndarray, pts, seeker: Point, extra: dict) -> np.ndarray | None:
        """The truthful answer value for a hider at each (xs[i], ys[i]); same rules as `answer`."""
        cat, kind = q["category"], q.get("kind")
        if cat == "radar":
            d = extra.get("distance") or q["distance"]
            return np.where(np.hypot(xs - seeker.x, ys - seeker.y) <= d, "hit", "miss")
        if cat == "thermometer":
            a = self.pt(*extra["start"])
            closer = np.hypot(xs - seeker.x, ys - seeker.y) < np.hypot(xs - a.x, ys - a.y)
            return np.where(closer, "hotter", "colder")
        if cat == "matching":
            if kind == "poi":
                mine = self.nearest(q["layer"], seeker)[0]
                return np.where(self.nearest_many(q["layer"], pts) == mine, "yes", "no")
            if kind == "admin":
                # A prepared polygon answers from its own edge index; districts have tens of thousands
                # of vertices, so this is ~100x faster than testing each pair.
                # `covers` matches `admin_at`: a point on the boundary belongs to the region.
                # (Overlapping districts, where `admin_at` takes the first, are rare enough to ignore.)
                _, _, poly = self.admin_at(q["layer"], seeker)
                with _PREPARED_LOCK:
                    shapely.prepare(poly)
                    inside = np.asarray(shapely.covers(poly, np.asarray(pts)), dtype=bool)
                return np.where(inside, "yes", "no")
            if kind in ("transit_line", "station_name_length"):
                sids, _ = self._station_index()
                forced = extra.get("hider_station")
                if forced in self.stations:
                    hs = np.full(len(pts), sids.index(forced), dtype=int)
                else:
                    hs = self._nearest_station_indexes(pts)
                ss = self.nearest_station(seeker)
                if kind == "transit_line":
                    share = self.station_lines[ss]
                    fits = np.array([bool(self.station_lines[s] & share) for s in sids])
                    return np.where(fits[hs], "yes", "no")
                L = len(self.stations[ss]["name"])
                lens = np.array([len(self.stations[s]["name"]) for s in sids])[hs]
                return np.where(lens == L, "same", np.where(lens > L, "longer", "shorter"))
            return None
        if q.get("source") == "weather" or cat == "weather":
            f = wx.field(extra["weather"], kind)
            lon, lat = self.proj.inv(xs, ys)
            m = wx.METRICS[kind]
            return np.where(f.at_many(lon, lat) > f.at(*self.ll(seeker)), m["more"][0], m["less"][0])
        if q.get("source") == "population":
            more = self.density_many(xs, ys) > self.density_at(seeker)
            return np.where(more, DENSITY_ANSWERS["more"][0], DENSITY_ANSWERS["less"][0])
        if cat == "measuring" and kind == "sea_level":
            if self.elev is None:
                return None
            lon, lat = self.proj.inv(xs, ys)
            mine = self.elevation_at(seeker)
            return np.where(self.elev.at_many(lon, lat) < mine, "closer", "further")
        if cat == "measuring":
            # "closer" means strictly nearer than the seekers. The same distance is "further".
            mine = self.measure_distance(kind, q.get("layer"), seeker)
            if mine <= 0:
                return np.full(len(pts), "further")
            closer = self.measure_distance_many(kind, q.get("layer"), pts) < mine
            return np.where(closer, "closer", "further")
        if cat == "tentacles":
            reach = q["reach"]
            out = np.full(len(pts), "out", dtype=object)
            near = np.hypot(xs - seeker.x, ys - seeker.y) <= reach
            idxs = self.within_reach(q["layer"], seeker, reach)
            if not near.any():
                return out
            if not idxs:
                out[near] = "null"
                return out
            best = self.nearest_many(q["layer"], pts[near], idxs)
            out[near] = best.astype(str)
            return out
        return None

    def sample_points(self, region, n: int = 1500, seed: int = 0):
        """(xs, ys, points) spread uniformly over `region`, for share estimates."""
        if region is None or region.is_empty:
            return np.array([]), np.array([]), np.array([], dtype=object)
        rng = np.random.default_rng(seed)
        minx, miny, maxx, maxy = region.bounds
        region = prepared_copy(region)
        keep_x, keep_y, have, rate = [], [], 0, max(region.area / max((maxx - minx) * (maxy - miny), 1.0), 0.002)
        for _ in range(12):
            m = int(min(400_000, max(2 * n, (n - have) / rate * 1.3)))
            x, y = rng.uniform(minx, maxx, m), rng.uniform(miny, maxy, m)
            ok = shapely.contains_xy(region, x, y)
            keep_x.append(x[ok])
            keep_y.append(y[ok])
            have += int(ok.sum())
            if have >= n:
                break
        xs, ys = np.concatenate(keep_x)[:n], np.concatenate(keep_y)[:n]
        return xs, ys, shapely.points(xs, ys)

    # ---------- carving ----------
    CLIP_MIN_COORDS = 400

    def constraint(self, q: dict, value: str, seeker: Point, extra: dict, zone_radius: float,
                   clip: tuple | None = None, focus=None):
        """Return (geom, mode) where mode is 'in' (intersect) or 'out' (subtract), or None.

        `clip` (minx, miny, maxx, maxy) promises the result is only overlaid on regions inside that
        box. Big shapes (districts, long shorelines, Voronoi cells) are then cut to the box first,
        which makes the overlay exact and many times cheaper. `focus`, a region inside the box,
        promises more: the result is only overlaid on that region, so a measuring buffer needs only
        the target pieces within reach of it. A carved map is often a scatter of small pieces whose
        box is 30x their area. Results are cached per clip box and focus: a game re-carves from its
        list of answers many times."""
        if clip is not None:
            clip = tuple(round(v) for v in clip)
        # area and vertex count tell carved regions apart without hashing their coordinates
        focus_key = None if focus is None else (round(focus.area), int(shapely.get_num_coordinates(focus)))
        key = (q.get("category"), q.get("kind"), q.get("layer"), q.get("distance"), q.get("reach"), value,
               round(seeker.x, 2), round(seeker.y, 2), json.dumps(extra, sort_keys=True, default=str), round(zone_radius, 2),
               clip, focus_key)
        cache = self.__dict__.setdefault("_cons", {})
        with _CONS_LOCK:
            if key in cache:
                cache[key] = cache.pop(key)          # most recently used goes last
                return cache[key]
        res = self._constraint(q, value, seeker, extra, zone_radius, clip, focus)
        if res is not None and clip is not None and shapely.get_num_coordinates(res[0]) > self.CLIP_MIN_COORDS:
            res = (clip_rect(res[0], *clip), res[1])
        with _CONS_LOCK:
            cache[key] = res
            if len(cache) > 600:
                cache.pop(next(iter(cache)))
        return res

    @staticmethod
    def clip_box(geom, pad: float = 1.0) -> tuple | None:
        if geom is None or geom.is_empty:
            return None
        x0, y0, x1, y1 = geom.bounds
        return (x0 - pad, y0 - pad, x1 + pad, y1 + pad)

    def _constraint(self, q: dict, value: str, seeker: Point, extra: dict, zone_radius: float,
                    clip: tuple | None = None, focus=None):
        cat = q["category"]
        if cat == "radar":
            d = extra.get("distance") or q["distance"]
            # polygon circles sit inside the true circle; pad a hit by the chord error so it stays sound
            return (seeker.buffer(d * 1.0005 + 1, 64), "in") if value == "hit" else (seeker.buffer(d, 64), "out")
        if cat == "thermometer":
            a = self.pt(*extra["start"])
            b = seeker
            # half-plane of points closer to b than a
            mx, my = (a.x + b.x) / 2, (a.y + b.y) / 2
            dx, dy = b.x - a.x, b.y - a.y
            n = math.hypot(dx, dy) or 1
            ux, uy = dx / n, dy / n
            px, py = -uy, ux
            R = 1e7
            hp = Polygon([(mx + px * R, my + py * R), (mx + px * R + ux * R, my + py * R + uy * R),
                          (mx - px * R + ux * R, my - py * R + uy * R), (mx - px * R, my - py * R)])
            return hp, "in" if value == "hotter" else "out"
        if cat == "matching":
            kind = q["kind"]
            if kind == "poi":
                i, _ = self.nearest(q["layer"], seeker)
                return self.cells(q["layer"])[i], "in" if value == "yes" else "out"
            if kind == "admin":
                _, _, poly = self.admin_at(q["layer"], seeker)
                return poly, "in" if value == "yes" else "out"
            if kind == "transit_line":
                ss = self.nearest_station(seeker)
                share = self.station_lines[ss]
                # Keep the zones of the stations that fit the answer. (Removing the other kind's zones
                # would also remove overlapping zones of fitting stations, where nearby stations crowd.)
                sids = [s for s, ls in self.station_lines.items() if bool(ls & share) == (value == "yes")]
                return self._zones_near(sids, zone_radius, focus), "in"
            if kind == "station_name_length":
                ss = self.nearest_station(seeker)
                L = len(self.stations[ss]["name"])
                pred = {"same": lambda n: n == L, "longer": lambda n: n > L, "shorter": lambda n: n < L}[value]
                sids = [s for s in self.stations if pred(len(self.stations[s]["name"]))]
                return self._zones_near(sids, zone_radius, focus), "in"
        if q.get("source") == "weather" or cat == "weather":
            return self.weather_region(extra["weather"], q["kind"], seeker, value), "in"
        if q.get("source") == "population":
            return self.density_region(self.density_at(seeker), value == DENSITY_ANSWERS["more"][0]), "in"
        if cat == "measuring" and q["kind"] == "sea_level":
            level = self.elevation_at(seeker)
            return self.elevation_region(level, below=(value == "closer")), "in"
        if cat == "measuring":
            d = self.measure_distance(q["kind"], q.get("layer"), seeker)
            if d < 1.0:
                # The seekers are at (or inside) one: nobody can be closer, and "further" rules nothing out.
                return (Polygon(), "in") if value == "closer" else None
            # Buffering long, detailed lines by many km is costly; simplify first and pad the
            # radius by the simplification tolerance so the carve stays on the safe side.
            tol = max(2.0, d / 150)
            r = d + tol if value == "closer" else max(d - tol, 0.5)
            # The target is kept as short pieces (see _distance_index): buffering pieces and unioning is
            # ~50x faster than one GEOS buffer of a big multi-line, open pieces avoid Shapely 2.0's
            # annulus-with-a-hole buffer of a closed lake outline, and only pieces within reach of the
            # focus region (or clip box) can touch what it is overlaid on, so the rest are skipped.
            tree = self._distance_index(q["kind"], q.get("layer"))
            parts = tree.geometries
            if focus is not None:
                # Within reach of a box around each piece of the region: a few spare pieces, but no
                # distance tests against a polygon with thousands of vertices (30x slower).
                boxes = shapely.box(*shapely.bounds(shapely.get_parts(focus)).T)
                parts = parts[np.unique(tree.query(boxes, predicate="dwithin", distance=r)[1])]
            elif clip is not None:
                parts = parts[tree.query(box(*clip), predicate="dwithin", distance=r)]
            if not len(parts):
                return (Polygon(), "in") if value == "closer" else None
            # lines and points can't break topology, so the plain (several times faster) simplifier is safe
            parts = shapely.simplify(parts, tol, preserve_topology=q["kind"] == "poi")
            region = buffer_union(parts, r)
            return region, "in" if value == "closer" else "out"
        if cat == "tentacles":
            reach = q["reach"]
            circle = seeker.buffer(reach, 64)
            if value == "out":
                return circle, "out"
            circle = seeker.buffer(reach * 1.0005 + 1, 64)
            if value == "null":
                return None
            idxs = self.within_reach(q["layer"], seeker, reach)
            if int(value) not in idxs:
                return Polygon(), "in"
            return self.cells(q["layer"], idxs)[int(value)].intersection(circle), "in"
        return None

    def outcomes(self, q: dict, seeker: Point, extra: dict) -> list[tuple[str, str]]:
        """Every answer the hider could give, for previews."""
        cat = q["category"]
        if q.get("source") == "weather" or cat == "weather":
            m = wx.METRICS[q["kind"]]
            return [m["more"], m["less"]]
        if q.get("source") == "population":
            return [DENSITY_ANSWERS["more"], DENSITY_ANSWERS["less"]]
        if cat == "radar":
            return [("hit", "Hit"), ("miss", "Miss")]
        if cat == "thermometer":
            return [("hotter", "Hotter"), ("colder", "Colder")]
        if cat == "measuring":
            return [("closer", "Closer"), ("further", "Further")]
        if cat == "matching":
            if q["kind"] == "station_name_length":
                return [("same", "Same length"), ("longer", "No, longer"), ("shorter", "No, shorter")]
            return [("yes", "Yes"), ("no", "No")]
        if cat == "tentacles":
            idxs = self.within_reach(q["layer"], seeker, q["reach"])
            out = [(str(i), self.pois[q["layer"]][i]["name"]) for i in idxs]
            if not idxs:
                # a hider within reach has nothing to name: the question is void (answer agrees)
                out.append(("null", "Nothing in reach of the seekers"))
            return out + [("out", "Out of reach")]
        if cat == "photo":
            return [("photo", "Photo sent"), ("cannot", "I cannot answer")]
        return []

    def describe_seeker_side(self, q: dict, seeker: Point, units: str = "metric", extra: dict | None = None) -> str | None:
        """What the seekers' own answer would be (their nearest X), shown in previews."""
        kind = q.get("kind")
        try:
            if kind == "poi" and q["category"] in ("matching", "measuring"):
                i, d = self.nearest(q["layer"], seeker)
                return f"Your nearest: {self.pois[q['layer']][i]['name']} ({fmt(d, units)})"
            if kind == "admin":
                return f"You are in {self.admin_at(q['layer'], seeker)[1]}"
            if kind in ("transit_line", "station_name_length"):
                sid = self.nearest_station(seeker)
                st = self.stations[sid]
                lines = ", ".join(self.lines[l]["name"] for l in self.station_lines[sid])
                return f"Your station: {st['name']} ({len(st['name'])} letters; {lines})"
            if q.get("source") == "population":
                return f"Where you stand: {self.density_at(seeker):,.0f} people per km² (2020 census tract)"
            if q.get("source") == "weather" or q["category"] == "weather":
                grid = (extra or {}).get("weather")
                if not grid:
                    return None
                v = wx.field(grid, kind).at(*self.ll(seeker))
                return f"Where you stand: {wx.fmt_value(kind, v, units)} (reading from {grid.get('t') or 'now'} UTC)"
            if kind == "sea_level":
                z = self.elevation_at(seeker)
                return None if z is None else f"Your elevation: {fmt_elev(z, units)}"
            if q["category"] == "measuring":
                return f"Your distance: {fmt(self.measure_distance(q['kind'], q.get('layer'), seeker), units)}"
        except Exception:  # noqa: BLE001
            return None
        return None

    def carve(self, region, constraints: list[dict], zone_radius: float):
        """Apply stored constraints. Each: {q, value, seeker:[lon,lat], extra} or manual {polygon}."""
        for c in constraints:
            if c.get("undone"):
                continue
            if c.get("manual"):
                region = region.difference(self.proj.to_m(shape(c["manual"])))
                continue
            if region.is_empty:
                break
            res = self.constraint(c["q"], c["value"], self.pt(*c["seeker"]), c.get("extra", {}), zone_radius,
                                  clip=self.clip_box(region), focus=region)
            if res is None:
                continue
            g, mode = res
            region = overlay(region, g, mode)
        return region

    def surviving_stations(self, region, radius: float, within: list[str] | None = None) -> list[str]:
        """Stations whose zone still shares some area with the region.

        `within` is a list known to hold every survivor (those of a larger region this one was
        carved from); only they are tested. On a bus map most stations fall out early, so later
        answers test a few dozen zones instead of every one in the region's box."""
        if region is None or region.is_empty or not self.station_pt:
            return []
        region = polygonal(region)
        sids, index, discs, tree = self._zone_set(radius)
        cand = tree.query(region)
        if within is not None:
            cand = np.intersect1d(cand, np.fromiter((index[s] for s in within if s in index), dtype=cand.dtype))
        if not len(cand):
            return []
        # Two polygon tests settle most stations: meeting a disc that sits strictly inside the zone
        # means a shared area, not meeting the zone at all means none. Unlike a distance test (a
        # scan of every vertex), intersects on a prepared region is indexed: a carved bus map can
        # have 75k vertices.
        region = prepared_copy(region)
        near = shapely.intersects(region, discs[cand])
        ok = near & shapely.intersects(region, self._inner_zones(radius)[cand])
        edge = near & ~ok
        if edge.any():
            # Only the thin ring between the two radii needs the exact test: cut the region to the
            # disc's box and ask GEOS whether the interiors overlap in an area (DE-9IM "2********").
            ed = discs[cand[edge]]
            pieces = np.array([clip_rect(region, *bb) for bb in shapely.bounds(ed)], dtype=object)
            try:
                ok[edge] = shapely.relate_pattern(pieces, ed, "2********")
            except shapely.errors.GEOSException:
                ok[edge] = [overlay(p, d, "in").area > 0 for p, d in zip(pieces, ed)]
        return [sids[i] for i in sorted(cand[ok].tolist())]

    # ---------- output ----------
    def geojson(self, geom, tol: float = 25) -> dict:
        """Lon/lat for the browser. `tol` is metres; the map does not need survey precision."""
        if geom is None or geom.is_empty:
            return {"type": "GeometryCollection", "geometries": []}
        # The plain simplifier is ~9x faster than the topology-preserving one and almost always
        # gives a valid shape at map tolerances; fall back only when it doesn't.
        g = shapely.simplify(geom, tol, preserve_topology=False)
        if not shapely.is_valid(g):
            g = geom.simplify(tol)
        return json.loads(shapely.to_geojson(self.proj.to_ll(g)))

    def _ll_simple(self, geom, tol: float = 40) -> dict:
        if not geom:
            return geom
        g = self.proj.to_m(shape(geom)).simplify(tol)
        if g.is_empty:
            return geom
        return mapping(self.proj.to_ll(g))

    def admin_display(self, key: str, tol: float = 40) -> list[dict]:
        """One boundary set, simplified for drawing. Answers still use the precise polygons."""
        owner = self.share or self
        cache = owner._admin_disp
        hit = cache.get(key)
        if hit is not None:
            return hit
        out = []
        for rid, name, poly in owner.admin.get(key, []):
            g = _display_shape(poly).simplify(tol)
            if g.is_empty:
                continue
            out.append({"id": rid, "name": name, "polygon": mapping(owner.proj.to_ll(g))})
        cache[key] = out
        return out

    def _display_base(self) -> dict:
        """Coast, water and rivers, simplified once. District polygons are fetched per set."""
        owner = self.share or self
        if owner._disp is not None:
            return owner._disp
        r = owner.raw
        owner._disp = {
            "boundary": owner._ll_simple(r["boundary"]),
            "water": [owner._ll_simple(w) for w in r.get("water", [])],
            "coastline": [owner._ll_simple(c, 20) for c in r.get("coastline", [])],
            "rivers": [owner._ll_simple(c, 20) for c in r.get("rivers", [])],
            "infra_lines": {k: [owner._ll_simple(c, 20) for c in v] for k, v in (r.get("infra_lines") or {}).items() if v},
        }
        return owner._disp

    def client_payload(self, modes: frozenset | None = None) -> dict:
        """Static layers for the web map (lon/lat).

        District polygons are not included: they are most of the file and the map
        only draws the sets the player turns on (`admin_display`).
        """
        r = self.raw
        disp = self._display_base()
        stations = r["stations"]
        lines = r["lines"]
        geoms = r.get("line_geometry", {})
        if modes:
            stations = [s for s in stations if set(s.get("modes") or []) & modes]
            keep = {s["id"] for s in stations}
            lines = [l for l in lines if l.get("mode", "train") in modes or not l.get("mode")]
            lines = [{**l, "stations": [x for x in l["stations"] if x in keep]} for l in lines]
            geoms = {k: v for k, v in geoms.items() if k in {l["id"] for l in lines}}
        return {
            "id": r["id"], "name": r["name"], "center": r["center"], "hash": self.hash,
            "boundary": disp["boundary"], "water": disp["water"], "coastline": disp["coastline"],
            "rivers": disp["rivers"], "infra_lines": disp["infra_lines"],
            "land": r.get("land"),
            "lines": lines, "stations": stations, "pois": r.get("pois", {}),
            "line_geometry": geoms, "meta": r.get("meta", {}),
            "admin": {},
            "admin_meta": self.admin_meta,
            "poi_meta": self.poi_meta,
            "summary": self.layers_summary(),
        }


_CACHE: dict[str, Snapshot] = {}


# Map snapshots are stored xz-compressed: the boundary layers share most of their edges, which
# xz's long window deduplicates (13 MB of JSON -> 0.5 MB, vs 3 MB with gzip). Plain .json still loads.
MAP_SUFFIXES = (".json.xz", ".json")
XZ_PRESET = 6


def map_path(map_id: str) -> Path | None:
    for suffix in MAP_SUFFIXES:
        f = MAPS_DIR / f"{map_id}{suffix}"
        if f.exists():
            return f
    return None


def map_exists(map_id: str) -> bool:
    return map_path(map_id) is not None


def read_map_file(f: Path) -> dict:
    data = f.read_bytes()
    return json.loads(lzma.decompress(data) if f.name.endswith(".xz") else data)


def read_map(map_id: str) -> dict:
    f = map_path(map_id)
    if f is None:
        raise KeyError(f"no map {map_id!r}")
    return read_map_file(f)


def write_map(map_id: str, raw: dict, backup: bool = False) -> Path:
    """Write a snapshot as maps/<id>.json.xz, atomically (a crash leaves the old file intact).
    `backup` keeps the previous version as <id>.json.xz.bak; any plain .json copy is removed."""
    out = MAPS_DIR / f"{map_id}.json.xz"
    old = map_path(map_id)
    tmp = out.with_name(out.name + ".tmp")
    tmp.write_bytes(lzma.compress(json.dumps(raw, separators=(",", ":")).encode(), preset=XZ_PRESET))
    if backup and old is not None:
        bak = out.with_name(out.name + ".bak")
        bak.write_bytes(old.read_bytes() if old.name.endswith(".xz") else
                        lzma.compress(old.read_bytes(), preset=XZ_PRESET))
    tmp.replace(out)
    plain = MAPS_DIR / f"{map_id}.json"
    if plain.exists():
        plain.unlink()
    return out


_LIST_CACHE: dict[Path, tuple] = {}


def _map_files() -> list[Path]:
    """One file per map id (the compressed one wins), skipping place-layer overlays and indexes."""
    seen, out = set(), []
    for suffix in MAP_SUFFIXES:
        for f in sorted(MAPS_DIR.glob(f"*{suffix}")):
            map_id = f.name[: -len(suffix)]
            if "." in map_id or map_id in seen:
                continue
            seen.add(map_id)
            out.append(f)
    return sorted(out)


def list_maps() -> list[dict]:
    """Summary of every built map. Map files are megabytes, so each summary is kept until its
    file changes (size or modification time) instead of re-parsing every file per request."""
    out = []
    for f in _map_files():
        st = f.stat()
        stamp = (st.st_mtime_ns, st.st_size)
        hit = _LIST_CACHE.get(f)
        if hit is None or hit[0] != stamp:
            try:
                raw = read_map_file(f)
                entry = {"id": raw["id"], "name": raw["name"], "stations": len(raw["stations"]),
                         "description": raw.get("description", "")}
            except Exception:  # noqa: BLE001 - a broken or non-map file should not break the list
                entry = None
            hit = _LIST_CACHE[f] = (stamp, entry)
        if hit[1] is not None:
            out.append(hit[1])
    return out


def load_map(map_id: str) -> Snapshot:
    if map_id not in _CACHE:
        raw = read_map(map_id)
        from .poi.store import merge_overlay
        _CACHE[map_id] = Snapshot(merge_overlay(raw))
    return _CACHE[map_id]


def reload_map(map_id: str) -> None:
    """Forget cached map data after the snapshot or its side files change. Running games keep their pinned copy."""
    _CACHE.pop(map_id, None)
    _ELEV.pop(map_id, None)
    _POP.pop(map_id, None)
    for path in [p for p in _LIST_CACHE if p.name.startswith(f"{map_id}.")]:
        _LIST_CACHE.pop(path, None)


def persist_map(map_id: str, raw: dict, backup: bool = False) -> Path:
    """Write a snapshot and drop every cache that was built from the previous file."""
    path = write_map(map_id, raw, backup=backup)
    reload_map(map_id)
    return path
