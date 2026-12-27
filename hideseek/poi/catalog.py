"""What players can turn into questions: US brands (from NSI) and place categories.

A *layer spec* says what to fetch; the pipeline turns it into a frozen layer of places.

  {"type": "brand", "wikidata": "Q1205312", "name": "In-N-Out Burger", "tags": {"amenity": "fast_food"}}
  {"type": "category", "preset": "library"}
  {"type": "osm", "label": "Dog park", "filters": [["leisure", "dog_park"]], "area": false}
  {"type": "file", "label": "City council offices", "path": "...geojson|csv"}
"""
from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "brands_us.json"
MILE = 1609.344

# Place categories. `osm`: list of [key, value] filters (any match); `area`: keep polygons
# (distance is measured to the edge, standing inside counts as 0); `imls`: the IMLS public-library
# survey can supply it; `reach`: default tentacles radius (metres) for this kind of place.
CATEGORIES: dict[str, dict] = {
    "library":        {"label": "Library", "osm": [["amenity", "library"]], "imls": True, "reach": MILE},
    "hospital":       {"label": "Hospital", "osm": [["amenity", "hospital"]], "area": True, "reach": 5 * MILE},
    "post_office":    {"label": "Post office", "osm": [["amenity", "post_office"]], "reach": MILE},
    "fire_station":   {"label": "Fire station", "osm": [["amenity", "fire_station"]], "reach": MILE},
    "police":         {"label": "Police station", "osm": [["amenity", "police"]], "reach": 2 * MILE},
    "park":           {"label": "Park", "osm": [["leisure", "park"]], "area": True, "reach": MILE},
    "dog_park":       {"label": "Dog park", "osm": [["leisure", "dog_park"]], "reach": 2 * MILE},
    "playground":     {"label": "Playground", "osm": [["leisure", "playground"]], "reach": 0.5 * MILE},
    "golf_course":    {"label": "Golf course", "osm": [["leisure", "golf_course"]], "area": True, "reach": 5 * MILE},
    "cemetery":       {"label": "Cemetery", "osm": [["landuse", "cemetery"], ["amenity", "grave_yard"]], "area": True, "reach": 2 * MILE},
    "museum":         {"label": "Museum", "osm": [["tourism", "museum"]], "reach": MILE},
    "movie_theater":  {"label": "Movie theater", "osm": [["amenity", "cinema"]], "reach": 2 * MILE},
    "stadium":        {"label": "Stadium", "osm": [["leisure", "stadium"]], "area": True, "reach": 5 * MILE},
    "zoo":            {"label": "Zoo", "osm": [["tourism", "zoo"]], "area": True, "reach": 15 * MILE},
    "aquarium":       {"label": "Aquarium", "osm": [["tourism", "aquarium"]], "reach": 15 * MILE},
    "university":     {"label": "University", "osm": [["amenity", "university"]], "area": True, "reach": 5 * MILE},
    "place_of_worship": {"label": "Place of worship", "osm": [["amenity", "place_of_worship"]], "reach": 0.5 * MILE},
    "gas_station":    {"label": "Gas station", "osm": [["amenity", "fuel"]], "reach": MILE},
    "ev_charger":     {"label": "EV charging station", "osm": [["amenity", "charging_station"]], "reach": MILE},
    "brewery":        {"label": "Brewery", "osm": [["craft", "brewery"]], "reach": 2 * MILE},
    "farmers_market": {"label": "Farmers market", "osm": [["amenity", "marketplace"]], "reach": 2 * MILE},
    "beach":          {"label": "Beach", "osm": [["natural", "beach"]], "area": True, "reach": 5 * MILE},
    "lighthouse":     {"label": "Lighthouse", "osm": [["man_made", "lighthouse"]], "reach": 15 * MILE},
    "water_tower":    {"label": "Water tower", "osm": [["man_made", "water_tower"]], "reach": 2 * MILE},
    "peak":           {"label": "Mountain peak", "osm": [["natural", "peak"]], "reach": 5 * MILE},
    "bridge":         {"label": "Bridge", "osm": [["man_made", "bridge"]], "area": True, "reach": MILE},
    "amusement_park": {"label": "Amusement park", "osm": [["tourism", "theme_park"]], "area": True, "reach": 15 * MILE},
    "college":        {"label": "College or university", "osm": [["amenity", "university"], ["amenity", "college"]],
                       "census": "college", "area": True, "reach": 5 * MILE},
    "consulate":      {"label": "Foreign consulate", "osm": [["diplomatic", "consulate"], ["office", "diplomatic"]], "reach": 5 * MILE},
}

# Quick picks for the card maker (names must exist in brands_us.json; ids come from there).
POPULAR_BRANDS = ["McDonald's", "In-N-Out Burger", "Starbucks", "Chick-fil-A", "Taco Bell", "Chipotle", "Subway",
                  "Dunkin'", "Trader Joe's", "Whole Foods Market", "Costco", "Target", "Walmart", "CVS Pharmacy",
                  "Walgreens", "7-Eleven", "The Home Depot", "IKEA", "Panda Express", "Jack in the Box",
                  "Whataburger", "Wendy's", "Burger King", "Safeway"]


def plural(word: str) -> str:
    if word.endswith("y") and word[-2:-1] not in "aeiou":
        return word[:-1] + "ies"
    return word + ("es" if word.endswith(("s", "x", "ch", "sh")) else "s")


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_")


@lru_cache(maxsize=1)
def brands() -> dict:
    return json.loads(DATA.read_text()) if DATA.exists() else {"source": None, "brands": []}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower())


def search_brands(q: str, limit: int = 16) -> list[dict]:
    """Whole name starts with the query, then a word in it does, then (4+ letters) it appears anywhere.
    Shorter names first within each rank: 'in-n' finds In-N-Out before every Days Inn."""
    n = _norm(q)
    if not n:
        return []
    hits = []
    for b in brands()["brands"]:
        names = [b["name"]] + b.get("match", [])
        full = [_norm(x) for x in names]
        words = [_norm(w) for x in names for w in re.split(r"[\s/&]+", x) if w]
        if any(k.startswith(n) for k in full):
            rank = 0
        elif any(w.startswith(n) for w in words):
            rank = 1
        elif len(n) >= 4 and any(n in k for k in full):
            rank = 2
        else:
            continue
        hits.append((rank, len(b["name"]), b))
    hits.sort(key=lambda h: (h[0], h[1], h[2]["name"]))
    out, seen = [], set()
    for _, _, b in hits:
        if b["wikidata"] in seen:        # the same brand under several categories: keep the first
            continue
        seen.add(b["wikidata"])
        out.append(b)
        if len(out) >= limit:
            break
    return out


def brand_by_qid(qid: str) -> dict | None:
    return next((b for b in brands()["brands"] if b["wikidata"] == qid), None)


def popular() -> list[dict]:
    by = {}
    for b in brands()["brands"]:
        by.setdefault(b["name"], b)
    return [by[n] for n in POPULAR_BRANDS if n in by]


def layer_key(spec: dict) -> str:
    t = spec["type"]
    if t == "brand":
        return f"brand_{spec['wikidata'].lower()}"
    if t == "category":
        return f"cat_{spec['preset']}"
    return f"{t}_{slug(spec.get('label', 'places'))}"


def describe(spec: dict) -> dict:
    """Label, singular/plural wording, area-or-point, default tentacles reach."""
    t = spec["type"]
    if t == "brand":
        name = spec.get("name") or (brand_by_qid(spec["wikidata"]) or {}).get("name") or spec["wikidata"]
        return {"label": name, "singular": name, "plural": f"{name} locations", "area": False, "reach": MILE}
    if t == "category":
        c = CATEGORIES[spec["preset"]]
        lab = c["label"]
        return {"label": lab, "singular": lab.lower(), "plural": plural(lab.lower()), "area": c.get("area", False),
                "reach": c.get("reach", MILE)}
    lab = spec.get("label") or "Place"
    return {"label": lab, "singular": spec.get("singular", lab.lower()), "plural": spec.get("plural", plural(lab.lower())),
            "area": bool(spec.get("area")), "reach": spec.get("reach", MILE)}


def osm_filters(spec: dict) -> list[str]:
    """Overpass filter strings for this spec (any match counts)."""
    t = spec["type"]
    esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
    if t == "brand":
        f = [f'["brand:wikidata"="{esc(spec["wikidata"])}"]']
        name = spec.get("name")
        main = next(((k, v) for k, v in (spec.get("tags") or {}).items() if k not in ("brand", "name", "cuisine")), None)
        if name:   # untagged branches: brand or name matches, limited to the right kind of place
            extra = f'["{esc(main[0])}"="{esc(main[1])}"]' if main else ""
            f += [f'["brand"="{esc(name)}"]{extra}', f'["name"="{esc(name)}"]{extra}']
        return f
    if t == "category":
        return [f'["{esc(k)}"="{esc(v)}"]' for k, v in CATEGORIES[spec["preset"]]["osm"]]
    if t == "osm":
        return [f'["{esc(k)}"="{esc(v)}"]' for k, v in spec["filters"]]
    return []
