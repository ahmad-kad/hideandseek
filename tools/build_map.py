"""Build a frozen map snapshot from OpenStreetMap (needs internet access to overpass-api.de).

  python -m tools.build_map silicon_valley
  python -m tools.build_map --id lowerman --name "Lower Manhattan" --bbox 40.700,-74.020,40.735,-73.970 \\
      --modes subway --networks "NYC Subway,MTA" --admin-levels 10 --admin-label neighbourhood

The lobby's Map page can also build presets with one button.
"""
from __future__ import annotations

import argparse

from hideseek.osm_build import PRESETS, build


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("preset", nargs="?", help=f"one of: {', '.join(PRESETS)}")
    ap.add_argument("--id")
    ap.add_argument("--name")
    ap.add_argument("--bbox", help="south,west,north,east")
    ap.add_argument("--modes", default="light_rail,train,subway")
    ap.add_argument("--networks", default="", help="comma list matched against route network/operator; empty = all")
    ap.add_argument("--admin-levels", default="8")
    ap.add_argument("--admin-label", default="city")
    a = ap.parse_args()
    if a.preset:
        spec = PRESETS[a.preset]
    else:
        if not (a.id and a.name and a.bbox):
            ap.error("give a preset, or --id, --name and --bbox")
        spec = {"id": a.id, "name": a.name, "bbox": [float(x) for x in a.bbox.split(",")],
                "modes": a.modes.split(","), "networks": [x for x in a.networks.split(",") if x],
                "admin_levels": [x for x in a.admin_levels.split(",") if x], "admin_label": a.admin_label}
    build(spec)


if __name__ == "__main__":
    main()
