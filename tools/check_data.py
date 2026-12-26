"""Is every built map's data still current? Exit code 1 if a timetable is about to run out.

    python -m tools.check_data              # report; fails if a timetable ends within 21 days
    python -m tools.check_data --days 45

Run weekly by .github/workflows/data.yml, so an expiring GTFS feed shows up as a failed check
(and an email) before departure boards go empty. Snapshot age is reported, never fatal: places
and boundaries change slowly, and rebuilding them is a deliberate step (see README, "Commands").
"""
from __future__ import annotations

import argparse
import datetime as dt
import sys

from hideseek import gtfs
from hideseek.geo import MAPS_DIR, list_maps, read_map

SNAPSHOT_STALE_DAYS = 365


def check(today: dt.date, min_days: int) -> list[str]:
    problems = []
    for m in list_maps():
        raw = read_map(m["id"])
        meta = raw.get("meta") or {}
        line = [f"{m['id']}:"]
        frozen = meta.get("frozen_at")
        if frozen:
            age = (today - dt.date.fromisoformat(frozen)).days
            line.append(f"snapshot {age} days old" + (" (consider a rebuild)" if age > SNAPSHOT_STALE_DAYS else ""))
        places = (meta.get("osm_places") or {}).get("fetched_at")
        if places:
            line.append(f"places fetched {places}")
        db = gtfs.open_db(MAPS_DIR / f"{m['id']}.gtfs.sqlite")
        if db is not None:
            end = gtfs.summary(db)["service_to"]
            if end:
                left = (dt.datetime.strptime(end, "%Y%m%d").date() - today).days
                line.append(f"timetable ends {end} ({left} days)")
                if left < min_days:
                    problems.append(f"{m['id']}: timetable ends in {left} days; rebuild its GTFS")
        print(" ".join(line))
    return problems


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--days", type=int, default=21, help="fail when a timetable ends sooner than this")
    a = ap.parse_args()
    problems = check(dt.date.today(), a.days)
    for p in problems:
        print(f"! {p}")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
