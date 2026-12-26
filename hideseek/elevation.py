"""Elevation: a baked grid per map, lookups, threshold regions and a colour-band image.

The grid is stored next to the snapshot as maps/<id>.elev.npz:
  z (H x W float32, metres, row 0 = north), bounds = (west, south, east, north).
Real maps fill it from AWS Terrain Tiles (open data, Terrarium encoding) at build time.
"""
from __future__ import annotations

import io
import math
from pathlib import Path
from typing import Callable

import numpy as np
from shapely.geometry import Polygon

TERRAIN_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"


def _nest_rings(rings: list[Polygon]):
    """Contour rings arrive as outer boundaries and holes mixed together; nesting parity
    decides which is which. One tree query finds every ring's ancestors, so a few hundred
    rings cost milliseconds instead of a chain of overlays."""
    import shapely

    rings = [r if r.is_valid else r.buffer(0) for r in rings]
    rings = [p for r in rings for p in shapely.get_parts(r) if not p.is_empty]
    if not rings:
        return Polygon()
    shells = np.array([shapely.polygons(shapely.get_exterior_ring(r)) for r in rings])
    area = shapely.area(shells)
    probe = shapely.point_on_surface(shells)
    # every ring containing a ring's inner point and larger than it is an ancestor;
    # prepared shells + bbox query is ~100x faster than the tree's "within" predicate here
    shapely.prepare(shells)
    inner, outer = shapely.STRtree(shells).query(probe)
    keep = (area[outer] > area[inner]) & shapely.contains(shells[outer], probe[inner])
    inner, outer = inner[keep], outer[keep]
    depth = np.bincount(inner, minlength=len(shells))
    parent = np.full(len(shells), -1)
    for i, o in sorted(zip(inner, outer), key=lambda io: -area[io[1]]):
        parent[i] = o
    holes: dict[int, list] = {}
    for i in np.flatnonzero(depth % 2 == 1):
        holes.setdefault(parent[i], []).append(shapely.get_exterior_ring(shells[i]))
    polys = [shapely.polygons(shapely.get_exterior_ring(shells[i]), holes=holes.get(i))
             for i in np.flatnonzero(depth % 2 == 0)]
    out = shapely.multipolygons(polys)
    return out if out.is_valid else shapely.make_valid(out)


class ElevationGrid:
    def __init__(self, z: np.ndarray, bounds: tuple[float, float, float, float]):
        self.z = z.astype(np.float32)
        self.w, self.s, self.e, self.n = bounds
        self.h, self.wd = z.shape

    @classmethod
    def load(cls, path: Path) -> "ElevationGrid | None":
        if not path.exists():
            return None
        d = np.load(path)
        return cls(d["z"], tuple(d["bounds"]))

    def save(self, path: Path):
        np.savez_compressed(path, z=self.z, bounds=np.array([self.w, self.s, self.e, self.n]))

    def at(self, lon: float, lat: float) -> float:
        """Bilinear elevation in metres; points off the grid take the nearest edge value."""
        fx = min(max((lon - self.w) / (self.e - self.w) * (self.wd - 1), 0.0), self.wd - 1.0)
        fy = min(max((self.n - lat) / (self.n - self.s) * (self.h - 1), 0.0), self.h - 1.0)
        x0, y0 = int(fx), int(fy)
        x1, y1 = min(x0 + 1, self.wd - 1), min(y0 + 1, self.h - 1)
        tx, ty = fx - x0, fy - y0
        z = self.z
        top = z[y0, x0] * (1 - tx) + z[y0, x1] * tx
        bot = z[y1, x0] * (1 - tx) + z[y1, x1] * tx
        return float(top * (1 - ty) + bot * ty)

    def at_many(self, lons: np.ndarray, lats: np.ndarray) -> np.ndarray:
        """`at` for arrays of points."""
        fx = np.clip((lons - self.w) / (self.e - self.w) * (self.wd - 1), 0.0, self.wd - 1.0)
        fy = np.clip((self.n - lats) / (self.n - self.s) * (self.h - 1), 0.0, self.h - 1.0)
        x0, y0 = fx.astype(int), fy.astype(int)
        x1, y1 = np.minimum(x0 + 1, self.wd - 1), np.minimum(y0 + 1, self.h - 1)
        tx, ty = fx - x0, fy - y0
        z = self.z
        top = z[y0, x0] * (1 - tx) + z[y0, x1] * tx
        bot = z[y1, x0] * (1 - tx) + z[y1, x1] * tx
        return top * (1 - ty) + bot * ty

    def region(self, level: float, below: bool, to_m: Callable):
        """Polygon (projected with to_m) of where elevation is <= level (below) or >= level."""
        from shapely.geometry import box
        lo, hi = float(self.z.min()), float(self.z.max())
        full = to_m(box(self.w, self.s, self.e, self.n))
        if (below and level >= hi) or (not below and level <= lo):
            return full
        if (below and level < lo) or (not below and level > hi):
            return Polygon()
        import matplotlib
        matplotlib.use("Agg")
        from matplotlib.figure import Figure

        xs = np.linspace(self.w, self.e, self.wd)
        ys = np.linspace(self.n, self.s, self.h)
        fig = Figure()
        ax = fig.add_subplot()
        cs = ax.contourf(xs, ys, self.z, levels=[lo - 1, level, hi + 1])
        path = cs.get_paths()[0 if below else 1]
        rings = [Polygon(r) for r in path.to_polygons() if len(r) >= 4]
        return to_m(_nest_rings(rings))

    def png(self, alpha: int = 150) -> bytes:
        """Hypsometric colour bands (sea-green lowlands to tan hills to white peaks) as RGBA PNG."""
        from PIL import Image

        stops = [(-10, (120, 170, 200)), (0, (198, 224, 190)), (20, (214, 231, 186)), (60, (236, 230, 178)),
                 (150, (232, 204, 150)), (300, (214, 172, 128)), (600, (184, 140, 110)), (1000, (230, 222, 214)), (2000, (255, 255, 255))]
        z = self.z
        rgb = np.zeros(z.shape + (3,), dtype=np.float32)
        for (z0, c0), (z1, c1) in zip(stops, stops[1:]):
            m = (z >= z0) & (z < z1)
            t = ((z - z0) / (z1 - z0))[m][:, None]
            rgb[m] = np.array(c0) * (1 - t) + np.array(c1) * t
        rgb[z >= stops[-1][0]] = stops[-1][1]
        rgb[z < stops[0][0]] = stops[0][1]
        # simple hillshade from the north-west
        gy, gx = np.gradient(z)
        shade = np.clip(1.0 - 0.012 * (gx - gy), 0.7, 1.15)
        rgb = np.clip(rgb * shade[..., None], 0, 255).astype(np.uint8)
        a = np.full(z.shape, alpha, dtype=np.uint8)
        img = Image.fromarray(np.dstack([rgb, a]), "RGBA")
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return buf.getvalue()

    def stats(self) -> dict:
        return {"min_m": round(float(self.z.min()), 1), "max_m": round(float(self.z.max()), 1),
                "size": [self.wd, self.h], "bounds": [self.w, self.s, self.e, self.n]}

    def extend_to(self, west: float, south: float, east: float, north: float, fetch_tile: Callable,
                  zoom: int = 12, step_m: float = 60.0, log: Callable[[str], None] = print) -> "ElevationGrid":
        """Grow the grid, keeping every existing sample, and fill the new cells from terrain tiles.

        New columns and rows use the same spacing, so points already on the grid keep their values.
        """
        dx = (self.e - self.w) / (self.wd - 1)
        dy = (self.n - self.s) / (self.h - 1)
        extra_w = max(0, int(math.ceil((self.w - west) / dx - 1e-9)))
        extra_e = max(0, int(math.ceil((east - self.e) / dx - 1e-9)))
        extra_n = max(0, int(math.ceil((north - self.n) / dy - 1e-9)))
        extra_s = max(0, int(math.ceil((self.s - south) / dy - 1e-9)))
        if extra_w + extra_e + extra_n + extra_s == 0:
            return self
        new_w, new_e = self.w - extra_w * dx, self.e + extra_e * dx
        new_n, new_s = self.n + extra_n * dy, self.s - extra_s * dy
        H, W = self.h + extra_n + extra_s, self.wd + extra_w + extra_e
        z = np.zeros((H, W), np.float32)
        z[extra_n:extra_n + self.h, extra_w:extra_w + self.wd] = self.z
        # Fetch only the new frame, overlapping the old edge by one cell so the seam is sampled.
        sides = (extra_w > 0) + (extra_e > 0) + (extra_n > 0) + (extra_s > 0)
        if sides == 1 and extra_w:
            fetch_box = [new_s, new_w, new_n, self.w + dx]
        elif sides == 1 and extra_e:
            fetch_box = [new_s, self.e - dx, new_n, new_e]
        elif sides == 1 and extra_n:
            fetch_box = [self.n - dy, new_w, new_n, new_e]
        elif sides == 1 and extra_s:
            fetch_box = [new_s, new_w, self.s + dy, new_e]
        else:
            fetch_box = [new_s, new_w, new_n, new_e]
        strip = build_grid(fetch_box, fetch_tile, zoom=zoom, step_m=step_m, log=log)
        lons = new_w + np.arange(W) * dx
        lats = new_n - np.arange(H) * dy
        for j in range(H):
            for i in range(W):
                if extra_w <= i < extra_w + self.wd and extra_n <= j < extra_n + self.h:
                    continue
                z[j, i] = strip.at(float(lons[i]), float(lats[j]))
        log(f"Elevation extended by {extra_w}W {extra_e}E {extra_n}N {extra_s}S cells")
        return ElevationGrid(z, (new_w, new_s, new_e, new_n))


# ---------------------------------------------------------------------- building from terrain tiles
def _tile_xy(lon, lat, z):
    n = 2 ** z
    x = (lon + 180) / 360 * n
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def build_grid(bbox: list[float], fetch_tile: Callable[[int, int, int], bytes], zoom: int = 12,
               step_m: float = 60.0, log: Callable[[str], None] = print) -> ElevationGrid:
    """bbox: south, west, north, east. fetch_tile(z, x, y) -> PNG bytes (Terrarium encoding)."""
    from PIL import Image

    s, w, n, e = bbox
    x0, y0 = _tile_xy(w, n, zoom)
    x1, y1 = _tile_xy(e, s, zoom)
    tiles = {}
    total = (int(x1) - int(x0) + 1) * (int(y1) - int(y0) + 1)
    log(f"Elevation: {total} terrain tiles at zoom {zoom}…")
    for tx in range(int(x0), int(x1) + 1):
        for ty in range(int(y0), int(y1) + 1):
            img = Image.open(io.BytesIO(fetch_tile(zoom, tx, ty))).convert("RGB")
            a = np.asarray(img, dtype=np.float32)
            tiles[(tx, ty)] = a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768
    lat_mid = (s + n) / 2
    W = max(2, int((e - w) * 111320 * math.cos(math.radians(lat_mid)) / step_m))
    H = max(2, int((n - s) * 110574 / step_m))
    lons = np.linspace(w, e, W)
    lats = np.linspace(n, s, H)
    z = np.zeros((H, W), dtype=np.float32)
    for j, lat in enumerate(lats):
        for i, lon in enumerate(lons):
            fx, fy = _tile_xy(lon, lat, zoom)
            t = tiles.get((int(fx), int(fy)))
            if t is None:
                continue
            px = min(255, int((fx - int(fx)) * 256))
            py = min(255, int((fy - int(fy)) * 256))
            z[j, i] = t[py, px]
    return ElevationGrid(z, (w, s, e, n))


def terrain_fetcher():
    import httpx

    client = httpx.Client(timeout=60, headers={"User-Agent": "hide-seek-playtest/0.4"})

    def fetch(z, x, y):
        r = client.get(TERRAIN_URL.format(z=z, x=x, y=y))
        r.raise_for_status()
        return r.content
    return fetch
