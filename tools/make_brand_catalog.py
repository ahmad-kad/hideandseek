"""Build hideseek/data/brands_us.json: every brand the Name Suggestion Index (NSI) lists for the USA.

NSI is the brand list OpenStreetMap editors use; each brand has its Wikidata id and OSM tags, which
is exactly what the place pipeline needs to fetch that chain's locations from OSM, All the Places
and Overture. Get it with:  npm pack name-suggestion-index && tar xzf name-suggestion-index-*.tgz

    python -m tools.make_brand_catalog package/dist/json/nsi.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "hideseek" / "data" / "brands_us.json"
MAIN_KEYS = ("amenity", "shop", "leisure", "tourism", "office", "craft", "healthcare", "man_made", "emergency")


def in_usa(loc: dict) -> tuple[bool, list[str]]:
    """(available in the US, list of US states it is limited to, if any)."""
    inc = [str(x).lower() for x in loc.get("include", [])]
    exc = [str(x).lower() for x in loc.get("exclude", [])]
    if "us" in exc:
        return False, []
    states = sorted({x[3:5].upper() for x in inc if x.startswith("us-") and len(x) >= 5})
    if "us" in inc or "001" in inc or "021" in inc or "019" in inc:   # USA, world, Northern America, Americas
        return True, []
    return bool(states), states


def main(nsi_path: str):
    nsi = json.loads(Path(nsi_path).read_text())
    version = nsi.get("_meta", {}).get("version", "?")
    out, seen = [], set()
    for path, block in nsi["nsi"].items():
        if not path.startswith("brands/"):
            continue
        category = path.split("/", 1)[1]                     # e.g. amenity/fast_food
        for it in block.get("items", []):
            ok, states = in_usa(it.get("locationSet", {}))
            tags = it.get("tags", {})
            qid = tags.get("brand:wikidata")
            if not ok or not qid or (qid, category) in seen:
                continue
            seen.add((qid, category))
            row = {"name": it.get("displayName") or tags.get("brand") or tags.get("name"),
                   "wikidata": qid, "category": category,
                   "tags": {k: v for k, v in tags.items() if k in MAIN_KEYS or k in ("cuisine", "brand", "name")},
                   "nsi": it.get("id")}
            if states:
                row["states"] = states
            if it.get("matchNames"):
                row["match"] = it["matchNames"][:4]
            out.append(row)
    out.sort(key=lambda r: r["name"].lower())
    OUT.write_text(json.dumps({"source": f"name-suggestion-index {version}", "license": "BSD-3-Clause (NSI)",
                               "brands": out}, separators=(",", ":")))
    print(f"wrote {OUT.name}: {len(out)} US brands from NSI {version}")


if __name__ == "__main__":
    main(sys.argv[1])
