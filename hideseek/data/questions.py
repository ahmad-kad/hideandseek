"""Question catalog, built per game size, unit system and map layers.

Each question is a plain dict so it serialises straight to the web client:
  id, category, label, reward [draw, keep], window_min, plus geometry params.
"""
from __future__ import annotations

from ..poi.catalog import plural
from ..units import fmt, value_set
from ..weather import metrics_for as weather_metrics_for

REWARDS = {
    "matching": (3, 1),
    "measuring": (3, 1),
    "radar": (2, 1),
    "thermometer": (2, 1),
    "photo": (1, 1),
    "tentacles": (4, 2),
    "weather": (2, 1),
}

CATEGORY_ORDER = ["matching", "measuring", "radar", "thermometer", "tentacles", "weather", "photo"]

# layer id -> display name. Layers are point POI sets in the map snapshot.
POI_LAYERS = {
    "airport": "Commercial airport",
    "park": "Park",
    "amusement_park": "Amusement park",
    "zoo": "Zoo",
    "aquarium": "Aquarium",
    "golf_course": "Golf course",
    "museum": "Museum",
    "movie_theater": "Movie theater",
    "hospital": "Hospital",
    "library": "Library",
    "consulate": "Foreign consulate",
    "mountain": "Mountain",
}

# house-rule layers (off unless the lobby enables extra questions)
EXTRA_LAYERS = {
    "landmark": "Landmark",
    "stadium": "Stadium",
    "university": "University",
    "place_of_worship": "Place of worship",
}

# utilities and public services (off unless the lobby enables infrastructure questions)
INFRA_LAYERS = {
    "fire_station": "Fire station",
    "police": "Police station",
    "post_office": "Post office",
    "power_plant": "Power plant",
    "substation": "Electrical substation",
    "water_treatment": "Water treatment plant",
    "dam": "Dam",
    "landfill": "Landfill",
}

# infrastructure lines, measured to like a river: key in the map's `infra_lines` -> display name
INFRA_LINES = {
    "freeway": "Freeway",
    "power_line": "High-voltage power line",
}

MATCHING_SPECIAL = {
    "transit_line": "Transit line",
    "station_name_length": "Station name length",
}

MEASURING_SPECIAL = {
    "rail_station": "Rail station",
    "coastline": "Coastline",
    "water": "Body of water",
    "river": "River or creek",
}

TENTACLES = {
    "medium": ["museum", "library", "movie_theater", "hospital"],
    "large": ["zoo", "aquarium", "amusement_park"],
}

# (key, tile name, full instruction). The tile stays short; the instruction shows once the question is picked.
PHOTOS = {
    "small": [
        ("station_building", "Station building", "Any building visible from your transit station"),
        ("tree", "Tree", "A tree (the entire tree)"),
        ("sky", "Sky", "The sky (phone on the ground, shoot straight up)"),
        ("selfie", "Selfie", "You (arm extended, 1× zoom)"),
        ("widest_street", "Widest street", "The widest street"),
        ("tallest_structure", "Tallest structure", "Tallest structure in your sightline"),
    ],
    "medium": [
        ("tallest_from_station", "Tallest building", "Tallest building visible from your station"),
        ("trace_street", "Trace street", "Trace nearest street or path (with north arrow)"),
        ("two_buildings", "Two buildings", "Two buildings (bottom and up to 4 stories)"),
        ("restaurant_interior", "Restaurant", "Restaurant interior (through the window)"),
        ("train_platform", "Platform", "A train platform"),
        ("park", "Park", "A park"),
        ("grocery_aisle", "Grocery aisle", "A grocery store aisle"),
        ("place_of_worship", "Worship", "A place of worship"),
    ],
    "large": [
        ("trace_streets_long", "Trace streets", "Trace 1 km / ½ mi of streets"),
        ("tallest_mountain", "Tallest mountain", "Tallest mountain visible from your station"),
        ("biggest_water", "Biggest water", "Biggest body of water in your zone"),
        ("five_buildings", "Five buildings", "Five buildings"),
    ],
}


def _a(noun: str) -> str:
    """'a park', 'an aquarium'."""
    return f"{'an' if noun[:1] in 'aeiou' else 'a'} {noun}"


def _sizes_upto(size: str) -> list[str]:
    order = ["small", "medium", "large"]
    return order[: order.index(size) + 1]


def _covered_by_custom(layers: dict, chosen: list[str] | None) -> set[tuple[str, str]]:
    """(built-in layer, category) pairs an active card-maker category layer already asks, so the
    menu doesn't show two "Library" buttons. Card-maker layers win because games may have asked them."""
    counts, out = layers.get("poi", {}), set()
    for key, m in (layers.get("poi_meta") or {}).items():
        spec = m.get("spec") or {}
        if not m.get("custom") or spec.get("type") != "category" or not counts.get(key):
            continue
        if chosen is not None and key not in chosen:
            continue
        qs = m.get("questions") or {}
        for cat in ("matching", "measuring"):
            if qs.get(cat):
                out.add((spec.get("preset"), cat))
        if (qs.get("tentacles") or {}).get("enabled") and counts[key] >= 2:
            out.add((spec.get("preset"), "tentacles"))
    return out


def custom_questions(layers: dict, units: str, chosen: list[str] | None) -> list[dict]:
    """Questions from place layers added with the card maker. Ids: <category>.<layer key>."""
    out = []
    counts = layers.get("poi", {})
    for key, m in (layers.get("poi_meta") or {}).items():
        if not m.get("custom") or not counts.get(key) or (chosen is not None and key not in chosen):
            continue
        qs, one, label = m.get("questions") or {}, m.get("singular", key), m.get("label", key)
        base = {"kind": "poi", "layer": key, "custom": True}
        if qs.get("matching"):
            out.append({**base, "id": f"matching.{key}", "category": "matching", "label": label,
                        "prompt": f"Is your nearest {one} the same as mine?",
                        "warn": "only one on the map, always yes" if counts[key] == 1 else None})
        if qs.get("measuring"):
            out.append({**base, "id": f"measuring.{key}", "category": "measuring", "label": label,
                        "prompt": f"Compared to me, are you closer to or further from a{'n' if one[:1].lower() in 'aeiou' else ''} {one}?"})
        t = qs.get("tentacles") or {}
        if t.get("enabled") and counts[key] >= 2:
            reach = float(t.get("reach_m") or 1609.344)
            out.append({**base, "id": f"tentacles.{key}", "category": "tentacles", "reach": reach,
                        "label": f"{m.get('plural', label)} within {fmt(reach, units)}",
                        "prompt": f"Of all the {m.get('plural', label)} within {fmt(reach, units)} of me, which are you closest to?"})
    return out


def build_catalog(size: str, units: str, layers: dict, disabled: set[str] | None = None,
                  admin_layers: list[str] | None = None, extra: bool = False, free_anchor: bool = False,
                  custom_layers: list[str] | None = None, border_measuring: bool = True,
                  weather: bool = False, rules: int = 3, infra: bool = False) -> list[dict]:
    """layers: {"poi": {layer: count}, "admin": [level...], "admin_meta": {...}, "coastline": bool, "water": bool}"""
    vs = value_set(units)
    disabled = disabled or set()
    poi_counts = layers.get("poi", {})
    out: list[dict] = []

    def add(q: dict):
        cat = q["category"]
        q.setdefault("reward", list(REWARDS[cat]))
        q.setdefault("window_min", 5)
        if q["id"] not in disabled:
            out.append(q)

    meta = layers.get("admin_meta", {})
    admins = [a for a in layers.get("admin", []) if admin_layers is None or a in admin_layers]
    poi_layers = dict(POI_LAYERS, **(EXTRA_LAYERS if extra else {}), **(INFRA_LAYERS if infra else {}))
    covered = _covered_by_custom(layers, custom_layers)
    # Matching
    if not free_anchor:
        for key, label in MATCHING_SPECIAL.items():
            add({"id": f"matching.{key}", "category": "matching", "label": label,
                 "kind": key, "prompt": f"Is your {label.lower()} the same as mine?"})
    for level in admins:
        lab = meta.get(level, {}).get("label", level.replace("_", " ").title())
        add({"id": f"matching.admin.{level}", "category": "matching", "label": f"Same {lab.lower()}",
             "kind": "admin", "layer": level, "prompt": f"Are you in the same {lab.lower()} as me?"})
    for layer, label in poi_layers.items():
        if poi_counts.get(layer, 0) >= 1 and (layer, "matching") not in covered:
            add({"id": f"matching.{layer}", "category": "matching", "label": label,
                 "kind": "poi", "layer": layer,
                 "prompt": f"Is your nearest {label.lower()} the same as mine?",
                 "warn": "only one in map, always yes" if poi_counts[layer] == 1 else None})

    # Measuring
    specials = {"rail_station": True, "coastline": layers.get("coastline"), "water": layers.get("water"),
                "river": layers.get("rivers")}
    for key, label in MEASURING_SPECIAL.items():
        if specials.get(key):
            add({"id": f"measuring.{key}", "category": "measuring", "label": label, "kind": key,
                 "prompt": f"Compared to me, are you closer to or further from {_a(label.lower())}?"})
    line_counts = layers.get("infra_lines") or {}
    for key, label in INFRA_LINES.items() if infra else ():
        if line_counts.get(key):
            add({"id": f"measuring.line.{key}", "category": "measuring", "label": label, "kind": "infra_line",
                 "layer": key, "prompt": f"Compared to me, are you closer to or further from {_a(label.lower())}?"})
    if layers.get("elevation"):
        add({"id": "measuring.sea_level", "category": "measuring", "label": "Sea level", "kind": "sea_level",
             "prompt": "Compared to me, are you closer to or further from sea level?",
             "help": "Answered from the map's frozen elevation grid. Closer means lower than the seekers."})
    for level in admins if border_measuring else []:
        lab = meta.get(level, {}).get("label", level.replace("_", " ").title())
        add({"id": f"measuring.border.{level}", "category": "measuring", "label": f"{lab} border", "kind": "admin_border",
             "layer": level, "prompt": f"Compared to me, are you closer to or further from {_a(lab.lower() + ' border')}?"})
    for layer, label in poi_layers.items():
        if poi_counts.get(layer, 0) >= 1 and (layer, "measuring") not in covered:
            add({"id": f"measuring.{layer}", "category": "measuring", "label": label,
                 "kind": "poi", "layer": layer,
                 "prompt": f"Compared to me, are you closer to or further from {_a(label.lower())}?"})

    # Radar
    for d in vs["radar"]:
        lab = fmt(d, units)
        add({"id": f"radar.{round(d)}", "category": "radar", "label": lab, "distance": d,
             "prompt": f"Are you within {lab} of me?"})
    add({"id": "radar.custom", "category": "radar", "label": "Custom distance", "distance": None,
         "prompt": "Are you within ___ of me?"})

    # Thermometer
    for d in vs["thermometer"][size]:
        lab = fmt(d, units)
        add({"id": f"thermometer.{round(d)}", "category": "thermometer", "label": lab, "distance": d,
             "prompt": f"After travelling {lab}, am I hotter or colder?"})

    # Tentacles
    for sz in _sizes_upto(size):
        for layer in TENTACLES.get(sz, []):
            if poi_counts.get(layer, 0) >= 2 and (layer, "tentacles") not in covered:
                reach = vs["tentacles"][sz]
                lab = POI_LAYERS[layer]
                add({"id": f"tentacles.{layer}", "category": "tentacles", "label": f"{plural(lab)} within {fmt(reach, units)}",
                     "kind": "poi", "layer": layer, "reach": reach,
                     "prompt": f"Within {fmt(reach, units)} of me, which {lab.lower()} are you nearest to?"})

    # Weather: answered from live readings frozen when the question is asked. Rules 4 file them,
    # and census density, under measuring ("compared to me...") at its price.
    wx_cat = "measuring" if rules >= 4 else "weather"
    if weather:
        for key, m in weather_metrics_for(rules).items():
            add({"id": f"weather.{key}", "category": wx_cat, "source": "weather", "group": "Weather", "kind": key,
                 "label": m["label"], "prompt": m["prompt"],
                 "help": "Answered from live Open-Meteo readings taken when you ask, on a grid over the map."})
    if rules >= 4 and layers.get("density"):
        add({"id": "measuring.population", "category": "measuring", "source": "population", "group": "Census",
             "kind": "density", "label": "Crowded", "prompt": "Is your area more crowded than mine (people per km²)?",
             "help": "Answered from 2020 census population per tract, frozen with the map."})

    # Card-maker layers (brands, categories, uploads)
    for q in custom_questions(layers, units, custom_layers):
        add(q)

    # Photo
    for sz in _sizes_upto(size):
        for key, tile, label in PHOTOS[sz]:
            add({"id": f"photo.{key}", "category": "photo", "label": label, "tile": tile,
                 "help": "Shoot at 1× zoom. The map can't check a photo, so it never auto-answers.",
                 "window_min": 20 if size == "large" else 10,
                 "prompt": f"Send me a photo: {label}"})

    return out
