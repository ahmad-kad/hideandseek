"""GTFS import against two tiny synthetic feeds sharing a transfer station."""
import lzma
import os
import sqlite3
import datetime as dt
import io
import zipfile

from hideseek import gtfs


def make_feed(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text.strip() + "\n")
    return buf.getvalue()


LR = make_feed({
    "stops.txt": """stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station
a1,Alpha Station (Northbound),37.330,-121.900,0,
a2,Alpha Station (Southbound),37.3301,-121.9001,0,
b1,Diridon,37.3297,-121.9030,0,
far,Far Away,38.5,-121.0,0,""",
    "routes.txt": """route_id,route_short_name,route_long_name,route_type,route_color
blue,Blue Line,,0,0072CE""",
    "trips.txt": """route_id,service_id,trip_id,trip_headsign,shape_id
blue,wk,t1,Diridon,s1
blue,wk,t2,Alpha,s1
blue,we,t3,Diridon,s1""",
    "stop_times.txt": """trip_id,arrival_time,departure_time,stop_id,stop_sequence
t1,08:00:00,08:00:00,a1,1
t1,08:05:00,08:05:00,b1,2
t2,08:30:00,08:30:00,b1,1
t2,08:35:00,08:35:00,a2,2
t3,09:00:00,09:00:00,a1,1
t3,09:05:00,09:05:00,b1,2""",
    "calendar.txt": """service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date
wk,1,1,1,1,1,0,0,20260101,20271231
we,0,0,0,0,0,1,1,20260101,20271231""",
    "calendar_dates.txt": """service_id,date,exception_type
wk,20261225,2""",
    "shapes.txt": """shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence
s1,37.330,-121.900,1
s1,37.3299,-121.9015,2
s1,37.3297,-121.9030,3""",
})
CT = make_feed({
    "stops.txt": """stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station
dir,San Jose Diridon Station,37.3296,-121.9031,1,
dir_n,San Jose Diridon Northbound,37.3296,-121.9031,0,dir
dir2,Diridon Station,37.3296,-121.9031,0,
lawr,Lawrence Station,37.3705,-121.9972,1,
lawr_n,Lawrence NB,37.3705,-121.9972,0,lawr""",
    "routes.txt": """route_id,route_short_name,route_long_name,route_type,route_color
L1,Local,Local Weekday,2,E31837""",
    "trips.txt": """route_id,service_id,trip_id,trip_headsign
L1,c,ct1,San Francisco""",
    "stop_times.txt": """trip_id,arrival_time,departure_time,stop_id,stop_sequence
ct1,07:50:00,07:50:00,dir2,1
ct1,08:01:00,08:01:00,lawr_n,2""",
    "calendar.txt": """service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date
c,1,1,1,1,1,1,1,20260101,20271231""",
})


def test_shipped_timetable_unpacks_once_and_again_when_replaced(tmp_path):
    db = tmp_path / "m.gtfs.sqlite"
    assert gtfs.open_db(db) is None
    for n in (1, 2):
        gtfs.packed_path(db).write_bytes(lzma.compress(b"" if n == 1 else _tiny_db(tmp_path)))
        os.utime(gtfs.packed_path(db), (2e9 + n * 1e8,) * 2)
        gtfs.unpack(db)
        assert db.stat().st_size == (0 if n == 1 else len(_tiny_db(tmp_path)))
    os.utime(db, (3e9,) * 2)
    db.write_bytes(b"local edit")
    os.utime(db, (3e9,) * 2)
    gtfs.unpack(db)
    assert db.read_bytes() == b"local edit"


def _tiny_db(tmp_path) -> bytes:
    path = tmp_path / "tiny.sqlite"
    if not path.exists():
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE t(x)")
        con.commit()
        con.close()
    return path.read_bytes()


def test_gtfs_stations_lines_and_departures(tmp_path):
    db = tmp_path / "t.gtfs.sqlite"
    out = gtfs.build_transit({"vta": LR, "caltrain": CT}, [37.2, -122.1, 37.5, -121.8], {"light_rail", "train"}, db, log=lambda *_: None)
    names = sorted(s["name"] for s in out["stations"])
    # Alpha platforms merged; Diridon (VTA) and Diridon Station (Caltrain) merged; out-of-area stop dropped
    assert names == ["Alpha", "Diridon", "Lawrence"], names
    dir_ = next(s for s in out["stations"] if s["name"] == "Diridon")
    assert set(dir_["modes"]) == {"light_rail", "train"}
    assert {l["name"] for l in out["lines"]} == {"Blue Line", "Local"}
    assert "vta_blue" in out["line_geometry"]
    con = gtfs.open_db(db)
    tue = dt.date(2026, 12, 15)
    deps = gtfs.departures(con, dir_["id"], tue, 7 * 60, 10)
    assert [d["time"] for d in deps] == ["07:50", "08:05", "08:30"]
    assert gtfs.departures(con, dir_["id"], dt.date(2026, 12, 25), 8 * 60, 10) == []   # holiday exception (Caltrain trip is 07:50)
    sat = gtfs.departures(con, dir_["id"], dt.date(2026, 12, 19), 0, 10)
    assert [d["time"] for d in sat] == ["07:50", "09:05"]
    tab = gtfs.route_table(con, "vta:blue", tue)
    assert tab["stops"][0]["trips"] >= 1


def test_old_timetable_layout_is_upgraded_on_open(tmp_path):
    import sqlite3

    db = tmp_path / "old.gtfs.sqlite"
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE routes(route_id TEXT PRIMARY KEY, feed TEXT, name TEXT, long_name TEXT, color TEXT, mode TEXT);
        CREATE TABLE services(service_id TEXT PRIMARY KEY, mon INT, tue INT, wed INT, thu INT, fri INT, sat INT, sun INT, start TEXT, end TEXT);
        CREATE TABLE service_dates(service_id TEXT, date TEXT, exception INT);
        CREATE TABLE departures(station_id TEXT, route_id TEXT, headsign TEXT, service_id TEXT, minute INT, trip_id TEXT);
        CREATE TABLE route_stops(route_id TEXT, seq INT, station_id TEXT);
        CREATE INDEX dep_st ON departures(station_id, minute);
        INSERT INTO routes VALUES ('r', 'f', 'Blue', '', '#00f', 'light_rail');
        INSERT INTO services VALUES ('s', 1, 1, 1, 1, 1, 1, 1, '20260101', '20271231');
        INSERT INTO route_stops VALUES ('r', 0, 'g1');
        INSERT INTO departures VALUES ('g1', 'r', 'North', 's', 480, 't1'), ('g1', 'r', 'North', 's', 480, 't1'),
                                      ('g1', 'r', 'South', 's', 495, 't2');
    """)
    con.close()
    con = gtfs.open_db(db)
    deps = gtfs.departures(con, "g1", dt.date(2026, 12, 15), 0)
    assert [(d["time"], d["headsign"]) for d in deps] == [("08:00", "North"), ("08:15", "South")]
    assert gtfs.route_table(con, "r", dt.date(2026, 12, 15))["stops"][0]["trips"] == 2
    assert not gtfs.upgrade(db)                    # already upgraded: a no-op
