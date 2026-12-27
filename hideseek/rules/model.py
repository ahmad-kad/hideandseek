"""Shared rules data: settings, presets, team slots, and the round and hand records."""
from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import shapely


class GameError(Exception):
    """A rejected command. The message is shown to the player."""


MAX_SHAPE_POINTS = 5000
SHAPE_KINDS = {"Point", "LineString", "Polygon", "MultiPolygon"}


def clean_point(raw) -> list[float]:
    """A [lon, lat] from a player. Anything else is refused here: a stored bad point would fail every
    later map and view, for the whole table and on every restart."""
    if not isinstance(raw, (list, tuple)) or len(raw) < 2:
        raise GameError("A position is a longitude and a latitude")
    lon, lat = _as_num(raw[0], "Longitude"), _as_num(raw[1], "Latitude")
    if not (-180 <= lon <= 180 and -90 < lat < 90):
        raise GameError("That position is not on the map")
    return [lon, lat]


def clean_shape(raw, kinds: set[str] = SHAPE_KINDS) -> dict:
    """A drawn GeoJSON geometry that every later overlay can use."""
    from shapely.geometry import shape

    try:
        if raw["type"] not in kinds:
            raise ValueError(raw["type"])
        geom = shape(raw)
        points = shapely.get_coordinates(geom)
    except Exception as e:  # noqa: BLE001 - shapely raises many types for malformed input
        raise GameError("That drawing isn't a usable shape") from e
    if not 0 < len(points) <= MAX_SHAPE_POINTS:
        raise GameError("That drawing has too many points" if len(points) else "That drawing is empty")
    for lon, lat in points.tolist():
        clean_point((lon, lat))
    return {"type": raw["type"], "coordinates": raw["coordinates"]}


def clean_text(raw, limit: int = 300) -> str:
    """Player-typed text. Browsers can't show a list or an object where they expect words."""
    if raw is None:
        return ""
    if not isinstance(raw, (str, int, float)):
        raise GameError("That should be text")
    return str(raw)[:limit]


TEAM_SLOTS = [
    {"id": "red", "name": "Red Line", "color": "#b5432a", "shape": "circle", "letter": "R"},
    {"id": "blue", "name": "Blue Line", "color": "#2e6f80", "shape": "square", "letter": "B"},
    {"id": "green", "name": "Green Line", "color": "#6b7f35", "shape": "diamond", "letter": "G"},
    {"id": "gold", "name": "Gold Line", "color": "#d89a2b", "shape": "triangle", "letter": "Y"},
]


PRESETS = {
    "coalition": {"deck_mode": "shared", "question_book": "shared", "answer_visibility": "broadcast",
                  "question_lock": "global", "round_end": "first_find", "shared_income": "full"},
    # split: playtests put a full-income shared hand ~6 min of time bonus ahead of a deck per seeker
    "shared_pressure": {"deck_mode": "shared", "question_book": "per_team", "answer_visibility": "private",
                        "question_lock": "per_team", "round_end": "first_find", "shared_income": "split"},
    "three_hunts": {"deck_mode": "independent", "question_book": "per_team", "answer_visibility": "private",
                    "question_lock": "per_team", "round_end": "first_find", "shared_income": "full"},
}


# How a hand shared by k hunting seekers earns from each answer: full draws (every seeker feeds the
# pool), 1/sqrt(k), or 1/k (one seeker's worth, as with a deck per seeker). Fractions bank on the hand.
SHARED_INCOME = {"full": 0.0, "sqrt": 0.5, "split": 1.0}
HIDING_PERIOD = {"small": 30, "medium": 60, "large": 180}
RAIL = frozenset({"light_rail", "train", "subway", "ferry", "other"})
TRAVEL_MODES = {
    "transit": {"label": "Rail transit", "stations": RAIL, "free_anchor": False, "speed_kmh": 30},
    "transit_bus": {"label": "Rail + bus", "stations": RAIL | {"bus"}, "free_anchor": False, "speed_kmh": 22},
    "car": {"label": "Car", "stations": RAIL, "free_anchor": True, "speed_kmh": 40},
    "foot": {"label": "On foot", "stations": RAIL, "free_anchor": True, "speed_kmh": 5},
}


CAP_DEFAULT = {"small": 180, "medium": 300, "large": 600}
# A saved lobby replays under the rules it was created with, so a rule fix never rewrites a
# game already played. 2: a hider outside their zone when seeking starts is placed at its edge.
# 3: rail-transit zones are 1 mi / 1.5 km, and district border measuring is a house rule.
# 4: seekers race (the first find ends every hunt); weather and census density are measuring questions.
# 5: curse costs, lengths and bonuses, and the Move card's time, follow the printed cards.
RULES_VERSION = 5
MOVE_MINUTES = {"small": 10, "medium": 20, "large": 60}
RAIL_ZONE_M = {"us": 1609.344, "metric": 1500.0}
SURVIVOR_CACHE_SIZE = 8   # a preview counts stations on the map and each answer's outcome


def _default_map() -> str:
    from ..geo import map_exists
    for m in ("san_jose", "silicon_valley", "caltrain", "testville"):   # real data first
        if map_exists(m):
            return m
    return "testville"


# The state. On the frozen San Jose snapshot this intersects to the whole map.
CALIFORNIA = {
    "label": "California",
    "south": 32.53, "west": -124.48, "north": 42.01, "east": -114.13,
}


def _as_num(value, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GameError(f"{name} must be a number")
    n = float(value)
    if n != n or n in (float("inf"), float("-inf")):
        raise GameError(f"{name} must be a number")
    return n


def normalize_play_bounds(value, snap, radius: float, free_anchor: bool) -> dict | None:
    """A box or a polygon the hider must overlap. Stored in lon/lat and clipped to the map when used."""
    if value in (None, {}, ""):
        return None
    if not isinstance(value, dict):
        raise GameError("Play bounds are a box or an outline")
    from shapely.geometry import shape
    from shapely.geometry.polygon import orient

    label = str(value.get("label") or "").strip()[:40]
    if value.get("regions") is not None:
        return _normalize_regions(value["regions"], label, snap, radius, free_anchor)
    if all(k in value for k in ("south", "west", "north", "east")):
        s, w, n, e = (_as_num(value[k], k) for k in ("south", "west", "north", "east"))
        if not (s < n and w < e):
            raise GameError("Bounds are empty: south must be below north, and west left of east")
        if n - s > 12 or e - w > 12:
            raise GameError("That box is larger than this game")
        ring = [[w, s], [e, s], [e, n], [w, n], [w, s]]
    else:
        poly = value.get("polygon")
        if not isinstance(poly, dict) or poly.get("type") != "Polygon":
            raise GameError("Draw a closed outline, or enter a box")
        rings = poly.get("coordinates")
        if not rings or not isinstance(rings[0], list) or len(rings[0]) < 4:
            raise GameError("An outline needs at least 3 corners")
        if len(rings[0]) > 201:
            raise GameError("Use fewer than 200 corners, or enter a box")
        ring = []
        for pt in rings[0]:
            if not isinstance(pt, (list, tuple)) or len(pt) < 2:
                raise GameError("That outline has a bad point")
            ring.append([round(_as_num(pt[0], "longitude"), 6), round(_as_num(pt[1], "latitude"), 6)])
        if ring[0] != ring[-1]:
            ring.append(ring[0])
    geom = shape({"type": "Polygon", "coordinates": [ring]}).buffer(0)
    if geom.is_empty or not geom.is_valid:
        raise GameError("That outline doesn't enclose an area")
    if geom.geom_type != "Polygon":
        geom = max(geom.geoms, key=lambda g: g.area)
    geom = orient(geom, sign=1.0)
    _check_playable(snap, snap.proj.to_m(geom), radius, free_anchor,
                    "Those bounds miss this map, or cover less than half a square kilometre",
                    "No station zone sits inside those bounds. Widen them, or play by car or on foot.")
    coords = [[round(x, 6), round(y, 6)] for x, y in geom.exterior.coords]
    out = {"polygon": {"type": "Polygon", "coordinates": [coords]}}
    if label:
        out["label"] = label
    return out


MAX_BOUND_REGIONS = 400
MIN_PLAY_AREA_M2 = 500_000


def _check_playable(snap, area, radius: float, free_anchor: bool, too_small: str, no_station: str) -> None:
    hit = snap.boundary.intersection(area)
    if hit.is_empty or hit.area < MIN_PLAY_AREA_M2:
        raise GameError(too_small)
    if not free_anchor and not any(p.buffer(radius).intersection(hit).area > 1 for p in snap.station_pt.values()):
        raise GameError(no_station)


def _normalize_regions(value, label: str, snap, radius: float, free_anchor: bool) -> dict:
    """Bounds made of whole areas from one boundary set (cities, ZIPs...), kept by id."""
    from shapely.ops import unary_union

    if not isinstance(value, dict) or not isinstance(value.get("ids"), list):
        raise GameError("Pick areas from one boundary set")
    level = value.get("set")
    if level not in snap.admin:
        raise GameError("That boundary set isn't on this map")
    known = {rid for rid, _, _ in snap.admin[level]}
    ids = sorted({str(i) for i in value["ids"]})
    if not ids:
        raise GameError("Pick at least one area")
    if len(ids) > MAX_BOUND_REGIONS:
        raise GameError(f"Pick at most {MAX_BOUND_REGIONS} areas")
    if not set(ids) <= known:
        raise GameError("Some of those areas aren't in that boundary set")
    _check_playable(snap, unary_union([poly for rid, _, poly in snap.admin[level] if rid in ids]), radius, free_anchor,
                    "Those areas cover less than half a square kilometre of this map",
                    "No station zone sits inside those areas. Add more, or play by car or on foot.")
    return {"regions": {"set": level, "ids": ids}, "label": label or f"{len(ids)} areas"}


WEBHOOK_HOSTS = {"discord.com", "discordapp.com", "ptb.discord.com", "canary.discord.com"}


def clean_webhooks(raw) -> dict:
    """The server posts to these URLs, so only Discord webhooks are accepted: anything else would let a
    lobby host aim requests at this computer's own network."""
    if not isinstance(raw or {}, dict):
        raise GameError("Webhooks are a set of Discord URLs")
    out = {str(k): str(url).strip() for k, url in (raw or {}).items() if url}
    if not set(out) <= {"announce", *(t["id"] for t in TEAM_SLOTS)}:
        raise GameError("Webhooks are for announcements or a team")
    for url in out.values():
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc not in WEBHOOK_HOSTS or not parts.path.startswith("/api/webhooks/"):
            raise GameError("Paste a Discord webhook URL (https://discord.com/api/webhooks/…)")
    return out


def default_settings() -> dict:
    return {
        "map_id": _default_map(),
        "size": "small",
        "units": "us",
        "teams": 4,
        "preset": "coalition",
        **PRESETS["coalition"],
        "scoring": "mean",
        "cap_minutes": None,           # None -> by size
        "hiding_period_min": None,     # None -> by size
        "move_minutes": None,          # None -> as printed on the Move card
        "answer_window_min": 5,
        "hand_limit": 6,
        "planning_min": 10,
        "location_mode": "honor",      # honor | live
        "travel_mode": "car",          # transit | transit_bus | car | foot
        "admin_layers": None,          # None -> every boundary set on the map
        "custom_layers": None,         # None -> every card-maker place layer on the map
        "extra_questions": False,      # house-rule questions (landmarks, stadiums, district borders...)
        "infra_questions": False,      # utilities and services (fire stations, substations, freeways...)
        "advisor": False,              # rank questions and thermometer headings for seekers
        "weather_questions": True,     # live-weather questions (needs the Open-Meteo service)
        "repeat_limit": None,          # None -> any question may be repeated; n -> at most n asks (vetoes count)
        "packs": [],
        "profiles": [],
        "play_bounds": None,           # None -> the whole frozen map; else a box or polygon, clipped to the map
        "deck_counts": None,           # card id -> copies in the deck (0 leaves it out)
        "card_edits": None,            # card id -> {name, text, minutes}
        "custom_cards": [],            # house-rule cards
        "disabled_questions": [],
        "income_multiplier": 1.0,
        "shared_income": "full",       # full | sqrt | split (see SHARED_INCOME)
        "zone_radius": None,           # e.g. "0.25mi"; None -> by size/units
        "webhooks": {},                # {"announce": url, "red": url, ...}
    }


@dataclass
class Player:
    id: str
    name: str
    team: str | None = None
    is_bot: bool = False
    token: str = field(default_factory=lambda: secrets.token_urlsafe(16))


@dataclass
class Hand:
    key: str
    cards: list[dict] = field(default_factory=list)   # {"uid", "def"}
    limit: int = 6
    chalice_left: int = 0
    credit: float = 0.0                                 # banked draws under shared_income sqrt/split
    pending: list[dict] = field(default_factory=list)  # {"id", "cards", "keep", "ask"}


@dataclass
class Deck:
    draw: list[str]
    discard: list[str] = field(default_factory=list)


@dataclass
class Matchup:
    team: str
    hand_key: str
    book_key: str
    carve_key: str
    lock_key: str
    end_t: float | None = None
    found: bool = False
    capped: bool = False
    pauses: list[list] = field(default_factory=list)   # [start, end|None, reason]


@dataclass
class Round:
    idx: int
    hider: str
    seekers: list[str]
    start_t: float
    hide_end_t: float
    state: str = "hiding"                # hiding | seeking | over
    seek_start_t: float | None = None
    commit: dict | None = None           # {"station", "salt", "hash"}
    old_commits: list[dict] = field(default_factory=list)
    hider_pos: list | None = None
    hider_spot: list | None = None
    endgame_t: float | None = None
    zone_mult: float = 1.0
    global_pauses: list[list] = field(default_factory=list)
    move_until: float | None = None
    matchups: dict[str, Matchup] = field(default_factory=dict)
    hands: dict[str, Hand] = field(default_factory=dict)
    decks: dict[str, Deck] = field(default_factory=dict)
    books: dict[str, dict] = field(default_factory=dict)       # key -> {"asked": {qid: n}, "banned": set}
    carves: dict[str, list] = field(default_factory=dict)
    locks: dict[str, str] = field(default_factory=dict)        # lock_key -> ask id
    asks: dict[str, dict] = field(default_factory=dict)
    curses: dict[str, dict] = field(default_factory=dict)
    positions: dict[str, list] = field(default_factory=dict)  # team -> [lon, lat]
    trails: dict[str, list] = field(default_factory=dict)     # team -> [[lon, lat, t], ...] route this round
    thermo: dict[str, list] = field(default_factory=dict)     # team -> start [lon, lat]
    notes: dict[str, list] = field(default_factory=dict)      # team -> annotation features
    end_t: float | None = None
    result: dict | None = None
