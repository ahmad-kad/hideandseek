"""GTFS import: official transit stations, lines, track shapes and timetables.

Feeds are downloaded on your machine at map-build time. Stations, lines and
shapes go into the frozen map snapshot; departures go into a SQLite file next
to it (maps/<id>.gtfs.sqlite, shipped as .xz) that powers the Timetables page.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import lzma
import os
import re
import sqlite3
import threading
import zipfile
from pathlib import Path
from typing import Callable, Iterable

import httpx
from shapely.geometry import LineString, Point, box, mapping

from .geo import Proj

SV_FEEDS = {
    "vta": "https://gtfs.vta.org/gtfs_vta.zip",
    "caltrain": "https://data.trilliumtransit.com/gtfs/caltrain-ca-us/caltrain-ca-us.zip",
    "bart": "https://www.bart.gov/dev/schedules/google_transit.zip",
}


def mode_of(route_type: int) -> str:
    t = int(route_type)
    if t in (0, 5, 12) or 900 <= t < 1000:
        return "light_rail"
    if t == 1 or 400 <= t < 500:
        return "subway"
    if t == 2 or 100 <= t < 200:
        return "train"
    if t == 4 or 1000 <= t < 1100:
        return "ferry"
    if t in (3, 11) or 700 <= t < 800 or 200 <= t < 300:
        return "bus"
    return "other"


def _norm(name: str) -> str:
    n = name.lower()
    n = re.sub(r"\(.*?\)", " ", n)
    n = re.sub(r"\b(station|caltrain|bart|vta|light rail|lrt|transit center|platform \w+|northbound|southbound|eastbound|westbound|nb|sb|eb|wb)\b", " ", n)
    n = n.replace("&", "and")
    return re.sub(r"[^a-z0-9]+", " ", n).strip()


NOT_PUBLIC = re.compile(r"not a public|pocket track|\byard\b|\bdeadhead\b|\bnon[- ]revenue\b", re.I)
MODE_RANK = {"train": 0, "subway": 0, "light_rail": 0, "ferry": 1, "other": 2, "bus": 3}
SPECIAL_DAYS = 45      # a route whose every service runs for less than this is an event/holiday special
# A departure is (station, minute, trip); what the trip is (route, headsign, service) is stored once
# per trip. Departures are clustered by station and minute, which is how every board reads them.
TIMETABLE_SCHEMA = """
    CREATE TABLE trips(trip INTEGER PRIMARY KEY, trip_id TEXT, route_id TEXT, headsign TEXT, service_id TEXT);
    CREATE TABLE departures(station_id TEXT, minute INT, trip INT, PRIMARY KEY (station_id, minute, trip)) WITHOUT ROWID;
"""


def _display(name: str) -> str:
    n = re.sub(r"\s*\((north|south|east|west)bound[^)]*\)", "", name, flags=re.I)
    n = re.sub(r"\s*\((bay|platform|gate)\s*\w+\)", "", n, flags=re.I)
    n = re.sub(r"\s+(NB|SB|EB|WB|northbound|southbound|eastbound|westbound)$", "", n, flags=re.I)
    n = re.sub(r"\s+Station$", "", n.strip(), flags=re.I)
    n = re.sub(r"\s+(Caltrain|BART|VTA)(\s+Station)?$", "", n.strip())   # agency suffix, as riders say it
    return n.strip() or name


def _same_name(a: str, b: str) -> bool:
    if a == b:
        return True
    return bool(a) and bool(b) and (f" {a} " in f" {b} " or f" {b} " in f" {a} ")


def _minutes(t: str) -> int | None:
    if not t:
        return None
    h, m, *_ = t.strip().split(":")
    return int(h) * 60 + int(m)


def _rows(z: zipfile.ZipFile, name: str) -> Iterable[dict]:
    if name not in z.namelist():
        return []
    f = io.TextIOWrapper(z.open(name), encoding="utf-8-sig", newline="")
    return csv.DictReader(f)


def download(url: str, log: Callable[[str], None]) -> bytes:
    log(f"Downloading {url}")
    r = httpx.get(url, timeout=180, follow_redirects=True, headers={"User-Agent": "hide-seek-playtest/0.3"})
    r.raise_for_status()
    return r.content


def build_transit(feeds: dict[str, bytes], bbox: list[float], modes: set[str], db_path: Path | None,
                  log: Callable[[str], None] = print) -> dict:
    """feeds: {feed_key: zip bytes}. bbox: south, west, north, east.
    Returns {stations, lines, line_geometry, routes} and writes the timetable DB if db_path."""
    s, w, n, e = bbox
    area = box(w, s, e, n)
    proj = Proj((w + e) / 2, (s + n) / 2)
    stations: list[dict] = []          # {id, name, lon, lat, modes:set, stops:set}
    stop_station: dict[str, str] = {}  # feed:stop_id -> station id
    routes: dict[str, dict] = {}
    db = None
    if db_path:
        db_path.unlink(missing_ok=True)
        db = sqlite3.connect(db_path)
        db.executescript("""
            CREATE TABLE routes(route_id TEXT PRIMARY KEY, feed TEXT, name TEXT, long_name TEXT, color TEXT, mode TEXT);
            CREATE TABLE services(service_id TEXT PRIMARY KEY, mon INT, tue INT, wed INT, thu INT, fri INT, sat INT, sun INT, start TEXT, end TEXT);
            CREATE TABLE service_dates(service_id TEXT, date TEXT, exception INT);
            CREATE TABLE route_stops(route_id TEXT, seq INT, station_id TEXT);
        """ + TIMETABLE_SCHEMA)

    def station_for(lon, lat, name) -> str:
        p = Point(proj.fwd(lon, lat))
        key = _norm(name)
        for st in stations:
            if _same_name(st["key"], key) and Point(proj.fwd(st["lon"], st["lat"])).distance(p) < 350:
                return st["id"]
        sid = f"g{len(stations) + 1}"
        stations.append({"id": sid, "name": _display(name), "lon": round(lon, 6),
                         "lat": round(lat, 6), "key": key, "modes": set(), "stops": set()})
        return sid

    trip_info: dict[str, tuple] = {}
    trip_num: dict[str, int] = {}          # feed:trip_id -> row id in the trips table
    svc_days: dict[str, int] = {}          # feed:service_id -> days it spans (calendar) or dates added
    longest: dict[str, tuple[int, str]] = {}   # route -> (count, trip)
    for feed, blob in feeds.items():
        log(f"Reading {feed} timetable…")
        z = zipfile.ZipFile(io.BytesIO(blob))
        stops = {r["stop_id"]: r for r in _rows(z, "stops.txt")}
        for r in _rows(z, "routes.txt"):
            rid = f"{feed}:{r['route_id']}"
            m = mode_of(r.get("route_type") or 3)
            color = (r.get("route_color") or "").strip()
            routes[rid] = {"id": rid, "feed": feed, "name": (r.get("route_short_name") or r.get("route_long_name") or rid).strip(),
                           "long_name": (r.get("route_long_name") or "").strip(), "color": f"#{color}" if color else None, "mode": m}
        for r in _rows(z, "calendar.txt"):
            try:
                a_, b_ = dt.datetime.strptime(r["start_date"], "%Y%m%d"), dt.datetime.strptime(r["end_date"], "%Y%m%d")
                svc_days[f"{feed}:{r['service_id']}"] = (b_ - a_).days + 1
            except (KeyError, ValueError):
                pass
        for r in _rows(z, "calendar_dates.txt"):
            k = f"{feed}:{r['service_id']}"
            if r.get("exception_type") == "1" and k not in svc_days:
                svc_days[k] = svc_days.get(k, 0)
            if r.get("exception_type") == "1":
                svc_days[k + "#added"] = svc_days.get(k + "#added", 0) + 1
        for r in _rows(z, "trips.txt"):
            rid = f"{feed}:{r['route_id']}"
            if rid in routes and routes[rid]["mode"] in modes:
                trip_info[f"{feed}:{r['trip_id']}"] = (rid, f"{feed}:{r['service_id']}", r.get("trip_headsign") or "",
                                                       f"{feed}:{r['shape_id']}" if r.get("shape_id") else None)
        if db:
            for r in _rows(z, "calendar.txt"):
                db.execute("INSERT OR REPLACE INTO services VALUES (?,?,?,?,?,?,?,?,?,?)",
                           (f"{feed}:{r['service_id']}", *(int(r[d]) for d in ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")),
                            r["start_date"], r["end_date"]))
            db.executemany("INSERT INTO service_dates VALUES (?,?,?)",
                           [(f"{feed}:{r['service_id']}", r["date"], int(r["exception_type"])) for r in _rows(z, "calendar_dates.txt")])

        stop_base: dict[str, tuple] = {}

        def stop_station_id(stop_id: str) -> str | None:
            key = f"{feed}:{stop_id}"
            if key in stop_station:
                return stop_station[key]
            st = stops.get(stop_id)
            if not st:
                return None
            parent = st.get("parent_station")
            base = stops.get(parent) if parent and parent in stops else st
            lon, lat = float(base["stop_lon"]), float(base["stop_lat"])
            if not area.contains(Point(lon, lat)) or NOT_PUBLIC.search(base["stop_name"] or ""):
                stop_station[key] = None
                return None
            sid = station_for(lon, lat, base["stop_name"])
            stop_station[key] = sid
            stop_base[key] = (base["stop_name"], lon, lat)
            return sid

        counts: dict[str, int] = {}
        batch = []
        for r in _rows(z, "stop_times.txt"):
            tk = f"{feed}:{r['trip_id']}"
            info = trip_info.get(tk)
            if not info:
                continue
            counts[tk] = counts.get(tk, 0) + 1
            if r.get("pickup_type") == "1" and r.get("drop_off_type") == "1":
                continue                                   # the train passes but nobody gets on or off
            sid = stop_station_id(r["stop_id"])
            if not sid:
                continue
            st = _by_id(stations, sid)
            st["stops"].add(f"{feed}:{r['stop_id']}")
            cands = st.setdefault("by_route", {})
            if info[0] not in cands:                       # first stop of each route at this station
                cands[info[0]] = stop_base[f"{feed}:{r['stop_id']}"]
            if db:
                minute = _minutes(r.get("departure_time") or r.get("arrival_time") or "")
                if minute is not None:
                    batch.append((sid, minute, trip_num.setdefault(tk, len(trip_num) + 1)))
                    if len(batch) >= 20000:
                        db.executemany("INSERT OR IGNORE INTO departures VALUES (?,?,?)", batch)
                        batch = []
        if db and batch:
            db.executemany("INSERT OR IGNORE INTO departures VALUES (?,?,?)", batch)
        for tk, c in counts.items():
            rid = trip_info[tk][0]
            routes[rid]["trips"] = routes[rid].get("trips", 0) + 1
            routes[rid].setdefault("services", set()).add(trip_info[tk][1])
            if c > longest.get(rid, (0, ""))[0]:
                longest[rid] = (c, tk)
        # second pass: stop order of each route's longest trip
        want = {tk for _, tk in longest.values() if tk.startswith(feed + ":")}
        order: dict[str, list] = {}
        for r in _rows(z, "stop_times.txt"):
            tk = f"{feed}:{r['trip_id']}"
            if tk in want:
                order.setdefault(tk, []).append((int(r["stop_sequence"]), r["stop_id"]))
        for rid, (_, tk) in longest.items():
            if tk in order:
                seq = [stop_station.get(f"{feed}:{sid}") for _, sid in sorted(order[tk])]
                routes[rid]["stations"] = [x for i, x in enumerate(seq) if x and x not in seq[:i]]
        # shapes for the longest trips
        need = {trip_info[tk][3]: rid for rid, (_, tk) in longest.items() if tk in order and trip_info[tk][3]}
        pts: dict[str, list] = {}
        for r in _rows(z, "shapes.txt"):
            sk = f"{feed}:{r['shape_id']}"
            if sk in need:
                pts.setdefault(sk, []).append((int(r["shape_pt_sequence"]), float(r["shape_pt_lon"]), float(r["shape_pt_lat"])))
        for sk, rid in need.items():
            if sk in pts and len(pts[sk]) >= 2:
                routes[rid]["shape"] = LineString([(x, y) for _, x, y in sorted(pts[sk])])

    # special services (event trains, holiday trolleys) don't make a station or a line
    def regular(svc: str) -> bool:
        return max(svc_days.get(svc, 0), svc_days.get(svc + "#added", 0)) >= SPECIAL_DAYS or svc not in svc_days
    special = {rid for rid, r in routes.items() if r.get("services") and not any(regular(x) for x in r["services"])}
    if special:
        log(f"  skipping {len(special)} rarely-run routes: {', '.join(sorted(routes[r]['name'] for r in special))}")
    for x in stations:
        regular = {rid: b for rid, b in x.get("by_route", {}).items() if rid not in special}
        x["modes"] = {routes[rid]["mode"] for rid in regular}
        if regular:   # the station takes its name and place from its rail stop, if it has one
            rid = min(regular, key=lambda r: (MODE_RANK.get(routes[r]["mode"], 2), r))
            nm, lon, lat = regular[rid]
            x["name"], x["lon"], x["lat"] = _display(nm), round(lon, 6), round(lat, 6)
    stations = [x for x in stations if x["modes"]]
    keep_ids = {x["id"] for x in stations}
    lines, geoms = [], {}
    for rid, r in sorted(routes.items()):
        sts = [x for x in r.get("stations", []) if x in keep_ids]
        if r["mode"] not in modes or len(sts) < 2 or rid in special:
            continue
        lid = rid.replace(":", "_")
        lines.append({"id": lid, "name": r["name"] if len(r["name"]) > 2 or not r["long_name"] else f"{r['name']} {r['long_name']}",
                      "color": r["color"] or ("#7a7d2b" if r["mode"] == "bus" else "#2f6f7e"), "stations": sts,
                      "mode": r["mode"], "agency": r["feed"], "route_id": rid})
        shp = r.get("shape")
        if shp is not None:
            clipped = shp.intersection(area.buffer(0.01))
            if not clipped.is_empty:
                geoms[lid] = mapping(clipped.simplify(0.00008))
        if db:
            db.execute("INSERT OR REPLACE INTO routes VALUES (?,?,?,?,?,?)", (rid, r["feed"], r["name"], r["long_name"], r["color"], r["mode"]))
            db.executemany("INSERT INTO route_stops VALUES (?,?,?)", [(rid, i, x) for i, x in enumerate(sts)])
    out_st = [{"id": x["id"], "name": x["name"], "lon": x["lon"], "lat": x["lat"], "modes": sorted(x["modes"]),
               "lines": [l["id"] for l in lines if x["id"] in l["stations"]]} for x in stations]
    if db:
        db.executemany("INSERT INTO trips VALUES (?,?,?,?,?)",
                       [(n, tk, trip_info[tk][0], trip_info[tk][2], trip_info[tk][1]) for tk, n in trip_num.items()])
        db.commit()
        db.execute("VACUUM")
        db.close()
        pack(db_path)
    log(f"  {len(out_st)} stations, {len(lines)} lines from GTFS")
    return {"stations": out_st, "lines": lines, "line_geometry": geoms}


def _by_id(stations, sid):
    # stations are created in order with ids g1, g2, ...
    return stations[int(sid[1:]) - 1]


# ---------------------------------------------------------------------- queries
def _active_services(db: sqlite3.Connection, date: dt.date) -> set[str]:
    ymd = date.strftime("%Y%m%d")
    wd = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][date.weekday()]
    active = {r[0] for r in db.execute(f"SELECT service_id FROM services WHERE {wd}=1 AND start<=? AND end>=?", (ymd, ymd))}
    for sid, exc in db.execute("SELECT service_id, exception FROM service_dates WHERE date=?", (ymd,)):
        (active.add if exc == 1 else active.discard)(sid)
    return active


def upgrade(path: Path) -> bool:
    """Rewrite a timetable built with the old one-row-per-stop-time layout (every row repeating
    route, headsign, service and trip ids, plus two indexes: ~36 MB for VTA + BART + Caltrain)
    into the trips + clustered departures layout. Returns whether anything changed."""
    db = sqlite3.connect(path)
    try:
        cols = [r[1] for r in db.execute("PRAGMA table_info(departures)")]
        if "trip" in cols or "trip_id" not in cols:
            return False
        db.executescript("""
            ALTER TABLE departures RENAME TO old_departures;
            DROP INDEX IF EXISTS dep_st; DROP INDEX IF EXISTS dep_rt;
        """ + TIMETABLE_SCHEMA + """
            INSERT INTO trips(trip_id, route_id, headsign, service_id)
              SELECT trip_id, route_id, headsign, service_id FROM old_departures GROUP BY trip_id;
            INSERT OR IGNORE INTO departures
              SELECT d.station_id, d.minute, t.trip FROM old_departures d JOIN trips t ON t.trip_id = d.trip_id;
            DROP TABLE old_departures;
        """)
        db.commit()
        db.execute("VACUUM")
        return True
    finally:
        db.close()


def pack(path: Path) -> None:
    """Save the compressed copy that ships with the repo (6.4 MB -> 0.9 MB for San José)."""
    packed_path(path).write_bytes(lzma.compress(path.read_bytes()))


def packed_path(path: Path) -> Path:
    return path.with_name(path.name + ".xz")


def unpack(path: Path) -> None:
    """Write the database beside its compressed copy, the first time or when that copy is newer."""
    packed = packed_path(path)
    if not packed.exists() or (path.exists() and path.stat().st_mtime >= packed.stat().st_mtime):
        return
    tmp = path.with_name(f"{path.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    tmp.write_bytes(lzma.decompress(packed.read_bytes()))
    tmp.replace(path)          # atomic, so two readers can race here


def open_db(path: Path) -> sqlite3.Connection | None:
    unpack(path)
    if not path.exists():
        return None
    upgrade(path)
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)


def departures(db, station: str, date: dt.date, from_min: int, limit: int = 40) -> list[dict]:
    act = _active_services(db, date)
    rows = db.execute("""SELECT d.minute, t.route_id, t.headsign, t.service_id, r.name, r.color, r.mode
                         FROM departures d JOIN trips t ON t.trip=d.trip JOIN routes r ON r.route_id=t.route_id
                         WHERE d.station_id=? AND d.minute>=? ORDER BY d.minute LIMIT ?""",
                      (station, from_min, limit * 8)).fetchall()
    out = []
    for minute, rid, head, sid, name, color, mode in rows:
        if sid in act:
            out.append({"minute": minute, "time": f"{(minute // 60) % 24:02d}:{minute % 60:02d}", "route": rid,
                        "line": name, "color": color, "mode": mode, "headsign": head})
            if len(out) >= limit:
                break
    return out


def route_table(db, route: str, date: dt.date) -> dict:
    act = _active_services(db, date)
    stops = [r[0] for r in db.execute("SELECT station_id FROM route_stops WHERE route_id=? ORDER BY seq", (route,))]
    out = []
    for st in stops:
        mins = [m for m, sid in db.execute("SELECT d.minute, t.service_id FROM departures d JOIN trips t ON t.trip=d.trip "
                                            "WHERE d.station_id=? AND t.route_id=? ORDER BY d.minute", (st, route)) if sid in act]
        gaps = [b - a for a, b in zip(mins, mins[1:]) if b > a]
        out.append({"station": st, "trips": len(mins),
                    "first": f"{(mins[0] // 60) % 24:02d}:{mins[0] % 60:02d}" if mins else None,
                    "last": f"{(mins[-1] // 60) % 24:02d}:{mins[-1] % 60:02d}" if mins else None,
                    "typical_gap_min": sorted(gaps)[len(gaps) // 2] if gaps else None})
    r = db.execute("SELECT name, long_name, color, mode FROM routes WHERE route_id=?", (route,)).fetchone()
    return {"route": route, "name": r[0] if r else route, "long_name": r[1] if r else "", "color": r[2] if r else None,
            "mode": r[3] if r else None, "stops": out}


def summary(db) -> dict:
    routes = [{"id": a, "feed": b, "name": c, "long_name": d, "color": e, "mode": f}
              for a, b, c, d, e, f in db.execute("SELECT route_id, feed, name, long_name, color, mode FROM routes ORDER BY mode, name")]
    rng = db.execute("SELECT min(start), max(end) FROM services").fetchone()
    return {"routes": routes, "service_from": rng[0], "service_to": rng[1]}
