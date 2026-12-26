"""Add OpenStreetMap places and neighbourhoods to a built map (keeps its transit, Census data, water, elevation).

    python -m tools.add_osm_places san_jose
    python -m tools.add_osm_places san_jose park museum      # only these layers
    HIDESEEK_OVERPASS=https://overpass.kumi.systems/api/interpreter python -m tools.add_osm_places san_jose

Writes maps/<id>.json.xz in place (the previous version is kept as maps/<id>.json.xz.bak).
"""
from __future__ import annotations

import sys

from hideseek.geo import read_map, reload_map, write_map
from hideseek.osm_build import overpass_fetch
from hideseek.osm_places import add_places


def main(map_id: str, layers: list[str] | None = None):
    raw = read_map(map_id)
    print(f"Adding OpenStreetMap places to {raw['name']}…", flush=True)
    out = add_places(raw, overpass_fetch, log=lambda m: print(m, flush=True), layers=layers)
    f = write_map(map_id, out, backup=True)
    reload_map(map_id)
    print(f"Wrote {f.name} ({f.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "san_jose", sys.argv[2:] or None)
