"""Generate the fictional demo map 'Testville' (deterministic).

It sits in the middle of the Atlantic so it can never be confused with a real
place. Run:  python -m tools.make_testville
"""
from __future__ import annotations

import math
import random
from pathlib import Path

import shapely
from shapely.geometry import LineString, MultiPoint, Point, Polygon

from hideseek.geo import Proj, write_map

OUT = Path(__file__).resolve().parent.parent / "hideseek" / "maps" / "testville.json.xz"
CENTER = (-30.0, 40.0)
P = Proj(*CENTER)
rng = random.Random(7)


def ll(x, y):
    lon, lat = P.inv(x, y)
    return [round(lon, 6), round(lat, 6)]


def poly_ll(poly: Polygon):
    return {"type": "Polygon", "coordinates": [[ll(x, y) for x, y in poly.exterior.coords]]}


# --- land: west/north/south straight-ish, wavy east coast -------------------
W, E, S, N = -7000, 6500, -5000, 5000
coast = []
for i in range(0, 41):
    y = N - (N - S) * i / 40
    x = E + 700 * math.sin(i * 0.55) + 350 * math.sin(i * 1.7) - (900 if -1500 < y < 500 else 0)
    coast.append((x, y))
land = Polygon([(W, N), *coast, (W, S)]).buffer(0)
coastline = LineString(coast)

lakes = [Point(-4200, 2600).buffer(650, 24), Point(1800, -3300).buffer(480, 24).union(Point(2300, -3100).buffer(380, 24))]
playable = land
for lk in lakes:
    playable = playable.difference(lk)

# --- transit -----------------------------------------------------------------
NAMES = iter([
    "Meridian", "Compass Square", "Old Harbour", "Lighthouse", "Chartmakers", "Longitude Park", "Atlas Road",
    "Gazetteer", "Mapleford", "Saltmarsh", "Ferry Steps", "Customs House", "Ridgeway", "Northgate",
    "Kestrel Hill", "Quarry Lane", "Observatory", "Pilgrim's Cross", "Bellwether", "Tidewater", "Cartouche",
    "Scale Bar", "Contour", "Isobar", "Sextant", "Wayfarer", "Lantern Yard", "Signal Box", "Junction Row",
    "Orchard Vale", "Riverside", "Copperworks", "Tollgate", "Hightown", "Fenwick", "Ashby Common", "Galleon Quay",
    "Dockside", "Airfield", "Terminal", "Cloudmere", "Westerly", "Easterly", "Southmead", "Mill Pond",
    "Union", "Market Hall", "Bridge Street", "Canal Basin", "St Brendan's",
])

stations: dict[str, dict] = {}
pos_index: dict[tuple, str] = {}


def station_at(x, y):
    key = (round(x / 150), round(y / 150))
    if key in pos_index:
        return pos_index[key]
    sid = f"s{len(stations) + 1:02d}"
    stations[sid] = {"id": sid, "name": next(NAMES), "x": x, "y": y}
    pos_index[key] = sid
    return sid


def path_stations(points, spacing):
    line = LineString(points)
    n = max(2, int(line.length // spacing) + 1)
    ids = []
    for i in range(n):
        p = line.interpolate(i / (n - 1), normalized=True)
        ids.append(station_at(p.x, p.y))
    return ids


lines = [
    {"id": "harbour", "name": "Harbour Line", "color": "#2f6f7e",
     "stations": path_stations([(-6500, 300), (-3000, 100), (0, 0), (3000, -200), (5200, -700)], 1100)},
    {"id": "ridge", "name": "Ridge Line", "color": "#8a5a2b",
     "stations": path_stations([(-900, 4600), (-700, 2000), (0, 0), (300, -2200), (-200, -4600)], 1050)},
]
orbital_pts = [(3400 * math.cos(a), 2700 * math.sin(a)) for a in [i * 2 * math.pi / 12 for i in range(13)]]
lines.append({"id": "orbital", "name": "Orbital", "color": "#6b5b95", "stations": path_stations(orbital_pts, 1500)})
lines.append({"id": "airport", "name": "Airport Express", "color": "#b5651d",
              "stations": [stations_id for stations_id in path_stations([(0, 0), (-3500, -2500), (-5600, -3900)], 2300)]})
lines.append({"id": "northern", "name": "Northern Tram", "color": "#4f7942",
              "stations": path_stations([(-700, 2000), (1800, 2600), (3800, 3900)], 900)})
# orbital: close loop by dropping duplicate end
if lines[2]["stations"][0] == lines[2]["stations"][-1]:
    lines[2]["stations"] = lines[2]["stations"][:-1]

# drop stations that fell outside playable land
for sid, st in list(stations.items()):
    if not playable.buffer(-50).contains(Point(st["x"], st["y"])):
        del stations[sid]
for l in lines:
    seen = []
    for x in l["stations"]:
        if x in stations and x not in seen:
            seen.append(x)
    l["stations"] = seen
ROUTE_TYPE = {"harbour": 2, "ridge": 2, "orbital": 2, "airport": 2, "northern": 0}

# --- buses: two routes with their own stops ------------------------------------
BUS_STREETS = iter(["Mercator Ave", "Lambert St", "Peters Rd", "Robinson Way", "Gall St", "Winkel Ave", "Albers Rd",
                    "Mollweide Ln", "Goode St", "Hammer Rd", "Aitoff Ave", "Bonne St", "Cassini Rd", "Gnomon Ln",
                    "Polaris Ave", "Equator St", "Tropic Rd", "Datum Ln", "Bearing St", "Azimuth Rd"])
bus_routes = []
for rid, pts in [("b10", [(-6200, -2000), (-3000, -1500), (0, -900), (3500, -1800)]),
                 ("b22", [(-4500, 4300), (-2500, 1000), (-1500, -2500), (800, -4300)])]:
    line = LineString(pts)
    stops = []
    for i in range(10):
        p = line.interpolate(i / 9, normalized=True)
        if playable.buffer(-60).contains(p):
            bid = f"bus{len(stations) + 1:03d}"
            stations[bid] = {"id": bid, "name": f"{next(BUS_STREETS)} (bus)", "x": p.x, "y": p.y}
            stops.append(bid)
    bus_routes.append({"id": rid, "name": rid.upper().replace("B", "Bus "), "color": "#7a7d2b", "stations": stops})


def gtfs_zip() -> bytes:
    import csv
    import io
    import zipfile
    files = {}

    def table(name, header, rows):
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(header)
        w.writerows(rows)
        files[name] = buf.getvalue()

    table("stops.txt", ["stop_id", "stop_name", "stop_lat", "stop_lon"],
          [[sid, st["name"], ll(st["x"], st["y"])[1], ll(st["x"], st["y"])[0]] for sid, st in stations.items()])
    routes = [(l["id"], l["name"], ROUTE_TYPE[l["id"]], l["color"]) for l in lines] + [(b["id"], b["name"], 3, b["color"]) for b in bus_routes]
    table("routes.txt", ["route_id", "route_short_name", "route_type", "route_color"],
          [[a, b, c, d.lstrip("#")] for a, b, c, d in routes])
    trips, stop_times, shapes = [], [], []
    for l in lines + bus_routes:
        seq = l["stations"]
        is_bus = l["id"].startswith("b")
        speed = 6.0 if is_bus else 11.0              # m/s including dwell
        head = 15 if is_bus else (10 if l["id"] in ("harbour", "ridge") else 12)
        for direction, order in ((0, seq), (1, list(reversed(seq)))):
            shp = f"{l['id']}_{direction}"
            for i, sid in enumerate(order):
                lon, lat = ll(stations[sid]["x"], stations[sid]["y"])
                shapes.append([shp, lat, lon, i])
            for svc, start, end in (("wk", 5 * 60 + 30, 23 * 60 + 30), ("we", 7 * 60, 22 * 60)):
                hd = head if svc == "wk" else head + 5
                for k, dep in enumerate(range(start, end, hd)):
                    tid = f"{l['id']}_{direction}_{svc}_{k}"
                    trips.append([l["id"], svc, tid, stations[order[-1]]["name"], shp])
                    t = dep * 60.0
                    for i, sid in enumerate(order):
                        if i:
                            a, b = stations[order[i - 1]], stations[sid]
                            t += math.hypot(a["x"] - b["x"], a["y"] - b["y"]) / speed + 30
                        hh, mm = int(t // 3600), int(t % 3600 // 60)
                        stamp = f"{hh:02d}:{mm:02d}:00"
                        stop_times.append([tid, stamp, stamp, sid, i + 1])
    table("trips.txt", ["route_id", "service_id", "trip_id", "trip_headsign", "shape_id"], trips)
    table("stop_times.txt", ["trip_id", "arrival_time", "departure_time", "stop_id", "stop_sequence"], stop_times)
    table("shapes.txt", ["shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence"], shapes)
    table("calendar.txt", ["service_id", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "start_date", "end_date"],
          [["wk", 1, 1, 1, 1, 1, 0, 0, "20260101", "20301231"], ["we", 0, 0, 0, 0, 0, 1, 1, "20260101", "20301231"]])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in files.items():
            z.writestr(k, v)
    return buf.getvalue()


# --- districts ----------------------------------------------------------------
seeds = [(-4800, 3000), (-1500, 3200), (2500, 2600), (-4800, -2500), (-1200, -1200), (2600, -1500), (300, -3800)]
dnames = ["Northwold", "Highfield", "Lantern Bay", "Westmoor", "Old Town", "Harbourside", "Southmead"]
vor = shapely.voronoi_polygons(MultiPoint([Point(*s) for s in seeds]), extend_to=land.buffer(5000))
districts = []
for (sx, sy), name in zip(seeds, dnames):
    cell = next(c for c in vor.geoms if c.covers(Point(sx, sy)))
    reg = cell.intersection(land)
    if reg.geom_type == "MultiPolygon":
        reg = max(reg.geoms, key=lambda g: g.area)
    districts.append({"id": name.lower().replace(" ", "_"), "name": name, "polygon": poly_ll(reg)})


def voronoi_set(seed_pts, names, prefix):
    v = shapely.voronoi_polygons(MultiPoint([Point(*p) for p in seed_pts]), extend_to=land.buffer(5000))
    out = []
    for (sx, sy), nm in zip(seed_pts, names):
        cell = next(c for c in v.geoms if c.covers(Point(sx, sy))).intersection(land)
        if cell.is_empty:
            continue
        if cell.geom_type == "MultiPolygon":
            cell = max(cell.geoms, key=lambda g: g.area)
        out.append({"id": f"{prefix}{len(out) + 1}", "name": nm, "polygon": poly_ll(cell)})
    return out


ward_seeds = [(rng.uniform(W + 500, E - 800), rng.uniform(S + 500, N - 500)) for _ in range(14)]
wards = voronoi_set(ward_seeds, [f"Ward {i + 1}" for i in range(14)], "w")
county = [{"id": "c1", "name": "Westshire County", "polygon": poly_ll(land.intersection(Polygon([(W - 1, S - 1), (-800, S - 1), (600, N + 1), (W - 1, N + 1)])))},
          {"id": "c2", "name": "Harbour County", "polygon": poly_ll(land.intersection(Polygon([(-800, S - 1), (E + 2000, S - 1), (E + 2000, N + 1), (600, N + 1)])))}]
# "gerrymandered" assembly districts: interlocking diagonal bands with a hooked arm
bands = []
for i, nm in enumerate(["1st Assembly", "2nd Assembly", "3rd Assembly"]):
    k0, k1 = -9000 + i * 6000, -9000 + (i + 1) * 6000
    band = Polygon([(k0 - 6000, S - 2000), (k1 - 6000, S - 2000), (k1 + 6000, N + 2000), (k0 + 6000, N + 2000)])
    bands.append([nm, band])
hook = Point(1500, 1500).buffer(1800).difference(Point(1500, 1500).buffer(900))
bands[0][1] = bands[0][1].union(hook)
for b in bands[1:]:
    b[1] = b[1].difference(hook)
assembly = []
for i, (nm, poly) in enumerate(bands):
    g = poly.intersection(land)
    if g.geom_type == "MultiPolygon":
        g = max(g.geoms, key=lambda x: x.area)
    assembly.append({"id": f"a{i + 1}", "name": nm, "polygon": poly_ll(g)})

admin = {"county": county, "district": districts, "ward": wards, "assembly": assembly}
admin_meta = {
    "county": {"label": "County", "source": "generated", "color": "#7a5c2e"},
    "district": {"label": "District", "source": "generated", "color": "#1f4e9c"},
    "ward": {"label": "Ward", "source": "generated", "color": "#6b5b95"},
    "assembly": {"label": "Assembly district (gerrymandered)", "source": "generated", "color": "#c8102e"},
}

# --- POIs ------------------------------------------------------------------------
POI_NAMES = {
    "museum": ["Museum of Maps", "Maritime Museum", "Railway Museum", "Museum of Weather", "City Gallery", "Natural History Hall"],
    "library": ["Central Library", "Northwold Library", "Harbour Reading Room", "Westmoor Library", "Highfield Library", "Southmead Library"],
    "hospital": ["General Hospital", "St Brendan's Hospital", "Harbourside Clinic", "Westmoor Hospital"],
    "movie_theater": ["Picturedrome", "Electric Cinema", "Orbit Screens", "Harbour Cinema", "Lantern Picturehouse"],
    "park": ["Longitude Park", "Kestrel Common", "Quarry Gardens", "Meridian Green", "Orchard Park", "Ridge Woods", "Fenwick Fields", "Tidewater Park"],
    "zoo": ["Testville Zoo"],
    "aquarium": ["Deep Blue Aquarium"],
    "amusement_park": ["Pier Pleasureland", "Wayfarer Fun Park"],
    "golf_course": ["Saltmarsh Links", "Highfield Golf Club"],
    "airport": ["Testville International"],
    "consulate": ["Consulate of Atlantis", "Consulate of Lemuria", "Consulate of Hy-Brasil"],
}
POI_NAMES.update({
    "mountain": ["Mount Graticule", "Contour Peak", "Bench Mark Hill"],
    "landmark": ["Old Lighthouse", "Meridian Obelisk", "Cartographers' Gate", "Clock Tower"],
    "bridge": ["Harbour Bridge", "Ridge Viaduct", "Mill Pond Bridge"],
    "stadium": ["Compass Arena"],
    "university": ["Testville University", "School of Surveying"],
    "restaurant": ["Lisbon Grill", "Kyoto Noodle Bar", "Oaxaca Kitchen", "Napoli Pizza", "Addis Café", "Seoul BBQ"],
})
CUISINES = {"Lisbon Grill": "portuguese", "Kyoto Noodle Bar": "japanese", "Oaxaca Kitchen": "mexican",
            "Napoli Pizza": "italian", "Addis Café": "ethiopian", "Seoul BBQ": "korean"}
pois = {}
for layer, names in POI_NAMES.items():
    items = []
    for i, name in enumerate(names):
        for _ in range(500):
            if layer == "airport":
                x, y = -5900, -4300
            else:
                x, y = rng.uniform(W + 400, E - 600), rng.uniform(S + 400, N - 400)
            if playable.buffer(-150).contains(Point(x, y)):
                break
        item = {"id": f"{layer}_{i + 1}", "name": name, "lon": ll(x, y)[0], "lat": ll(x, y)[1]}
        if layer == "restaurant":
            item["cuisine"] = CUISINES[name]
        if layer == "mountain":
            item["ele_m"] = 120 + 90 * i
        items.append(item)
    pois[layer] = items

from hideseek.gtfs import build_transit

minx, miny, maxx, maxy = land.bounds
sw, ne = ll(minx - 500, miny - 500), ll(maxx + 500, maxy + 500)
transit = build_transit({"tv": gtfs_zip()}, [sw[1], sw[0], ne[1], ne[0]], {"light_rail", "train", "bus"},
                        OUT.with_name("testville.gtfs.sqlite"), log=lambda *_: None)

data = {
    "id": "testville",
    "name": "Testville (demo)",
    "description": "Fictional coastal city for playtesting: 5 rail lines, 2 bus routes, timetables, 4 boundary sets.",
    "center": list(CENTER),
    "boundary": poly_ll(playable if playable.geom_type == "Polygon" else max(playable.geoms, key=lambda g: g.area)),
    "land": poly_ll(land),
    "water": [poly_ll(l if l.geom_type == "Polygon" else max(l.geoms, key=lambda g: g.area)) for l in lakes],
    "coastline": [{"type": "LineString", "coordinates": [ll(x, y) for x, y in coast]}],
    "lines": transit["lines"],
    "line_geometry": transit["line_geometry"],
    "stations": transit["stations"],
    "pois": pois,
    "admin": admin,
    "admin_meta": admin_meta,
    "meta": {"source": "generated", "frozen_at": "2026-12-15", "has_schedules": True},
}
write_map("testville", data)

# --- elevation: synthetic terrain (sea at the east coast, rising west, peaks at the mountains) ----
import numpy as np
from hideseek.elevation import ElevationGrid

STEP = 50.0
gx = np.arange(minx - 600, maxx + 600 + STEP, STEP)
gy = np.arange(maxy + 600, miny - 600 - STEP, -STEP)
X, Y = np.meshgrid(gx, gy)
inland = np.clip((E - X) / (E - W), 0, 1)                      # 0 at the coast, 1 in the far west
z = 4 + 110 * inland ** 1.6 + 12 * np.sin(Y / 900.0) * inland  # gentle rise with rolling hills
for m in pois["mountain"]:
    mx, my = P.fwd(m["lon"], m["lat"])
    z += (m["ele_m"] - 60) * np.exp(-((X - mx) ** 2 + (Y - my) ** 2) / (2 * 700.0 ** 2))
land_mask = shapely.contains_xy(land, X, Y)
z = np.where(land_mask, z, -8.0)                                # sea
for lk in lakes:
    z = np.where(shapely.contains_xy(lk, X, Y), np.minimum(z, 2.0), z)
(w_, n_), (e_, s_) = P.inv(gx[0], gy[0]), P.inv(gx[-1], gy[-1])
ElevationGrid(z.astype(np.float32), (w_, s_, e_, n_)).save(OUT.with_name("testville.elev.npz"))
print(f"elevation grid {z.shape[1]}x{z.shape[0]}, {z[land_mask].min():.0f}–{z.max():.0f} m")
print(f"wrote {OUT} with {len(data['stations'])} stations, {len(data['lines'])} lines, boundary sets {list(admin)}")
