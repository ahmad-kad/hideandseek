"""Add infrastructure layers to a built map: utility and service places plus freeway and power-line geometry.

    python -m tools.add_infra san_jose
    HIDESEEK_OVERPASS=https://maps.mail.ru/osm/tools/overpass/api/interpreter python -m tools.add_infra san_jose
    python -m tools.add_infra san_jose --lines     # retry only the freeway / power-line step

Fetches only the map's own area (with the usual margins), keeps everything else in the map, and writes
maps/<id>.json.xz in place (the previous version is kept as maps/<id>.json.xz.bak). The questions appear
in lobbies that turn on "Infrastructure questions".
"""
from __future__ import annotations

import sys

from hideseek.data.questions import INFRA_LAYERS
from hideseek.geo import read_map, reload_map, write_map
from hideseek.osm_build import overpass_fetch
from hideseek.osm_places import add_infra_lines, add_places


def _save(map_id: str, raw: dict, log, backup: bool) -> None:
    f = write_map(map_id, raw, backup=backup)
    reload_map(map_id)
    log(f"Wrote {f.name} ({f.stat().st_size // 1024} KB)")


def main(map_id: str, lines_only: bool = False):
    raw = read_map(map_id)
    log = lambda m: print(m, flush=True)   # noqa: E731
    log(f"Adding infrastructure to {raw['name']}…")
    if not lines_only:
        # Saved before the line fetch so a mirror failure there doesn't throw the places away.
        raw = add_places(raw, overpass_fetch, log=log, layers=list(INFRA_LAYERS))
        _save(map_id, raw, log, backup=True)
    raw = add_infra_lines(raw, overpass_fetch, log=log)
    _save(map_id, raw, log, backup=lines_only)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(args[0] if args else "san_jose", lines_only="--lines" in sys.argv)
