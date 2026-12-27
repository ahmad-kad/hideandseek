"""Hider deck card definitions and the deck builder.

Counts, minutes, costs and effects of the base deck follow the printed cards; the wording is ours.

Curse fields
  cost:        {"kind": "discard", "n": 2} | {"kind": "discard_hand"} |
               {"kind": "discard_type", "type": "powerup"} | {"kind": "roll", "fail_on": [5, 6]} |
               {"kind": "seekers_far", "meters": {...}} | {"kind": "seekers_near_water", "meters": 300} |
               {"kind": "free_question"} | {"kind": "honor", "text": "..."}
  blocks:      "questions" | "transit" | "questions+transit" | None
  duration_min: minutes for timed curses (None = until cleared by proof)
  bonus_min:   minutes the hider earns if the seekers slip up (a lost lemon, a cracked egg)
  before_endgame: can't be cast once the end game starts
  effect:      optional engine hook name
"""
from __future__ import annotations

import random
import re

TIME_BONUS_TIERS = {
    # tier: (count, small, medium, large) minutes
    "red": (25, 2, 3, 5),
    "orange": (15, 4, 6, 10),
    "yellow": (10, 6, 9, 15),
    "green": (3, 8, 12, 20),
    "blue": (2, 12, 18, 30),
}

POWERUPS = {
    "veto": {"name": "Veto", "count": 4, "text": "Refuse to answer the open question. No reward; it still counts as asked."},
    "randomize": {"name": "Randomize", "count": 4, "text": "Replace the open question with a random unasked one from the same category."},
    "duplicate": {"name": "Duplicate", "count": 2, "text": "Copy another card in this hand."},
    "discard1draw2": {"name": "Discard 1, Draw 2", "count": 4, "discard": 1, "draw": 2, "text": "Discard 1 card, draw 2."},
    "discard2draw3": {"name": "Discard 2, Draw 3", "count": 4, "discard": 2, "draw": 3, "text": "Discard 2 cards, draw 3."},
    "draw1expand1": {"name": "Draw 1, Expand hand +1", "count": 2, "draw": 1, "expand": 1, "text": "Draw 1 card. Hand limit +1 for the round."},
    "move": {"name": "Move", "count": 1, "text": "Discard your whole hand, tell the seekers your station, and take [10/20/60] min to set up a new hiding zone. The clock stops and seekers freeze. Not in the end game."},
}

EXPANSION_POWERUPS = {
    "discard3draw4": {"name": "Discard 3, Draw 4", "count": 2, "discard": 3, "draw": 4, "text": "Discard 3 cards, draw 4."},
    "draw1expand2": {"name": "Draw 1, Expand hand +2", "count": 1, "draw": 1, "expand": 2, "text": "Draw 1 card. Hand limit +2 for the round."},
}

_MI = 1609.344

# "[30/45/60]" in a text, and any (small, medium, large) tuple, is printed per game size.
CURSES = {
    "bridge_troll": {"name": "Curse of the Bridge Troll", "text": "Seekers must ask their next question from under a bridge.",
                     "cost": {"kind": "seekers_far", "meters": {"small": _MI, "medium": 5 * _MI, "large": 30 * _MI}},
                     "blocks": "questions", "tags": ["needs-bridges", "location-cost"]},
    "drained_brain": {"name": "Curse of the Drained Brain", "text": "Choose three questions in different categories. Seekers can't ask them for the rest of the run.",
                      "cost": {"kind": "discard_hand"}, "effect": "ban3", "tags": []},
    "water_weight": {"name": "Curse of Water Weight", "text": "Seekers must get 2 L of liquid per seeker before asking again, and carry it for the rest of the run. Lose or leave any and the hider gets [30/30/60] min.",
                     "cost": {"kind": "seekers_near_water", "meters": 300}, "blocks": "questions", "bonus_min": (30, 30, 60),
                     "tags": ["purchase", "physical", "location-cost", "needs-water"]},
    "zoologist": {"name": "Curse of the Zoologist", "text": "Photograph a wild fish, bird, mammal, reptile, amphibian or bug. Seekers must photograph a wild animal of the same category before asking again.",
                  "cost": {"kind": "honor", "text": "A photo of a wild animal"}, "blocks": "questions", "tags": ["nature"]},
    "egg_partner": {"name": "Curse of the Egg Partner", "text": "Seekers must get an egg before asking again. It counts as a seeker: if it cracks, or anyone is left behind, the hider gets [30/45/60] min.",
                    "cost": {"kind": "discard", "n": 2}, "blocks": "questions", "bonus_min": (30, 45, 60), "before_endgame": True,
                    "tags": ["purchase", "prop"]},
    "jammed_door": {"name": "Curse of the Jammed Door", "text": "Seekers roll 2 dice and need 7+ to go through any doorway into a building or vehicle. A failed door can be tried again after [5/10/15] min.",
                    "cost": {"kind": "discard", "n": 2}, "duration_min": (30, 60, 180), "tags": ["dice", "timed"]},
    "spotty_memory": {"name": "Curse of Spotty Memory", "text": "For the rest of the run one question category is switched off at random. It changes after every question, and can repeat.",
                      "cost": {"kind": "discard_type", "type": "time_bonus"}, "effect": "spotty", "tags": ["dice"]},
    "bird_guide": {"name": "Curse of the Bird Guide", "text": "One try: film a bird for as long as you can, up to [5/10/15] min, until it leaves the frame. Seekers must film a bird for at least as long before asking again.",
                   "cost": {"kind": "honor", "text": "Film a bird"}, "blocks": "questions", "tags": ["nature"]},
    "unguided_tourist": {"name": "Curse of the Unguided Tourist", "text": "Send an unzoomed, level Street View image from a street within 500 ft (150 m) of the seekers, showing something built other than a road. Without the internet, they must find it and send a photo before using transit or asking again.",
                         "cost": {"kind": "honor", "text": "Seekers must be outside"}, "blocks": "questions+transit", "tags": ["needs-street-view"]},
    "ransom_note": {"name": "Curse of the Ransom Note", "text": "The next question must be made of words and letters cut from printed material. It must make sense and be at least 5 words.",
                    "cost": {"kind": "honor", "text": "Spell 'ransom note' as a ransom note, without using this card"}, "blocks": "questions", "tags": ["needs-print"]},
    "travel_agent": {"name": "Curse of the Mediocre Travel Agent", "text": "Seekers can't be on transit. Pick a public place within [¼/¼/½] mi ([400/400/800] m) of them. Before asking again they go there, stay [5/5/10] min, send 3 photos and pick up a souvenir. Lose it and the hider gets [30/45/60] min.",
                     "cost": {"kind": "honor", "text": "The place is further from you than the seekers are now"}, "blocks": "questions", "bonus_min": (30, 45, 60),
                     "tags": ["possible-purchase"]},
    "impressionable_consumer": {"name": "Curse of the Impressionable Consumer", "text": "Before asking again, seekers must enter a place or buy a product they saw advertised out in the world, at least 100 ft (30 m) from the advert.",
                                "cost": {"kind": "free_question"}, "blocks": "questions", "tags": ["purchase", "enter-business"]},
    "u_turn": {"name": "Curse of the U-Turn", "text": "Seekers must get off at their next station, as long as other transit serves it within [30/30/60] min.",
               "cost": {"kind": "honor", "text": "Seekers' next station is further from you than they are now"}, "blocks": "transit", "tags": ["location-cost"]},
    "cairn": {"name": "Curse of the Cairn", "text": "One try: stack found rocks one on one, each standing 5 seconds before the next. Tell the seekers how many rocks high it got. They must stack as many before asking again. Scatter the rocks after.",
              "cost": {"kind": "honor", "text": "Build a rock tower"}, "blocks": "questions", "tags": ["nature", "physical"]},
    "distant_cuisine": {"name": "Curse of the Distant Cuisine", "text": "Find a restaurant in your zone serving one foreign country's food. Seekers must visit one serving food from a country at least as far away before asking again.",
                        "cost": {"kind": "honor", "text": "You must be at the restaurant"}, "blocks": "questions", "tags": []},
    "lemon_phylactery": {"name": "Curse of the Lemon Phylactery", "text": "Before asking again, each seeker must find a lemon and fix it to their outer clothes or skin. If one stops touching its seeker, the hider gets [30/45/60] min.",
                         "cost": {"kind": "discard_type", "type": "powerup"}, "blocks": "questions", "bonus_min": (30, 45, 60), "before_endgame": True,
                         "tags": ["purchase", "prop"]},
    "gamblers_feet": {"name": "Curse of the Gambler's Feet", "text": "Seekers roll a die before moving and take only that many steps before rolling again.",
                      "cost": {"kind": "roll", "fail_on": [2, 4, 6]}, "duration_min": (20, 40, 60), "tags": ["dice", "timed", "mobility"]},
    "hidden_hangman": {"name": "Curse of the Hidden Hangman", "text": "Seekers must beat you at hangman before asking again or boarding transit: a 5-letter word, 7 wrong letters lose, 10 min between games. You must reply within 30 seconds. After [1/2/3] losses they wait 10 more min and it clears.",
                       "cost": {"kind": "discard", "n": 2}, "blocks": "questions+transit", "tags": []},
    "endless_tumble": {"name": "Curse of the Endless Tumble", "text": "Seekers must roll a die at least 100 ft (30 m) and land a 5 or 6 before asking again. If the die hits someone, the hider gets [10/20/30] min.",
                       "cost": {"kind": "roll", "fail_on": [5, 6]}, "blocks": "questions", "bonus_min": (10, 20, 30), "tags": ["dice", "physical"]},
    "right_turn": {"name": "Curse of the Right Turn", "text": "Seekers may only turn right at street intersections. In a dead end with no right turn for 1,000 ft (300 m) they may turn around.",
                   "cost": {"kind": "discard", "n": 1}, "duration_min": (20, 40, 60), "tags": ["timed"]},
    "urban_explorer": {"name": "Curse of the Urban Explorer", "text": "For the rest of the run, seekers can't ask questions on transit or in stations.",
                       "cost": {"kind": "discard", "n": 2}, "tags": []},
    "overflowing_chalice": {"name": "Curse of the Overflowing Chalice", "text": "For the next three questions, draw one extra card. You keep the same number.",
                            "cost": {"kind": "discard", "n": 1}, "effect": "chalice", "tags": ["economy"]},
    "labyrinth": {"name": "Curse of the Labyrinth", "text": "Spend up to [10/20/30] min drawing a solvable maze, without looking designs up, and send a photo of it. Seekers must solve it before asking again.",
                  "cost": {"kind": "honor", "text": "Draw a maze"}, "blocks": "questions", "tags": []},
    "luxury_car": {"name": "Curse of the Luxury Car", "text": "Photograph a car; seekers must photograph a more expensive one before asking again.",
                   "cost": {"kind": "honor", "text": "A photo of a car"}, "blocks": "questions", "tags": []},
}

# Not checked against printed cards; the published expansion rules confirm only what kind of card each discards.
EXPANSION_CURSES = {
    "zipped_lip": {"name": "Curse of the Zipped Lip", "text": "Seekers may only communicate with each other by gesture and closed-mouth sounds.",
                   "cost": {"kind": "discard_type", "type": "powerup"}, "duration_min": 20, "tags": ["timed"]},
    "express_route": {"name": "Curse of the Express Route", "text": "Seekers can't get off transit unless they reach the end of a line.",
                      "cost": {"kind": "discard_bonus_minutes", "minutes": 15}, "duration_min": 20, "tags": ["timed"]},
    "prosperous_home": {"name": "Curse of the Prosperous Home", "text": "Expand your hiding zone radius by 50%.",
                        "cost": {"kind": "discard_bonus_minutes", "minutes": 10}, "effect": "zone_x1.5", "tags": ["zone-change"]},
}

# What lobbies made under rules 1-4 played with, so their saved games replay the same.
_OFF = {"blocks": None, "effect": None, "bonus_min": None, "before_endgame": False}
CURSES_BEFORE_RULES_5 = {
    "bridge_troll": {"cost": {"kind": "seekers_far", "meters": {"small": 1500, "medium": 1500, "large": 15000}}},
    "egg_partner": _OFF,
    "jammed_door": {"duration_min": 60},
    "spotty_memory": {**_OFF, "cost": {"kind": "discard", "n": 1}, "duration_min": 60},
    "impressionable_consumer": {"cost": {"kind": "discard", "n": 1}},
    "lemon_phylactery": {**_OFF, "cost": {"kind": "discard", "n": 1}},
    "gamblers_feet": {"cost": {"kind": "roll", "fail_on": [4, 5, 6]}, "duration_min": 40},
    "right_turn": {"duration_min": 40},
}

PROFILES = {
    "budget": {"drop_tags": ["purchase"]},
    "accessible": {"drop_tags": ["physical", "mobility", "running"]},
    "no_tracking": {"drop_tags": ["location-cost"]},
    "urban_core": {"drop_tags": ["nature", "needs-bridges"]},
    "winter": {"drop_tags": ["nature"]},
}


def _for_size(d: dict, size: str) -> dict:
    """A card as printed for one game size: every per-size number picked out."""
    i = ("small", "medium", "large").index(size)
    out = {k: v[i] if isinstance(v, tuple) else v for k, v in d.items()}
    out["text"] = re.sub(r"\[([^][/]+)/([^][/]+)/([^][/]+)\]", lambda m: m.group(i + 1), d["text"])
    return out


def card_defs(packs: list[str], edits: dict | None = None, custom: list | None = None,
              size: str = "medium", rules: int = 5) -> dict[str, dict]:
    """All card definitions keyed by def id."""
    defs: dict[str, dict] = {}
    for tier, (count, s, m, l) in TIME_BONUS_TIERS.items():
        defs[f"tb_{tier}"] = {"type": "time_bonus", "tier": tier, "count": count,
                              "minutes": {"small": s, "medium": m, "large": l},
                              "name": f"Time bonus ({tier})"}
    pw = dict(POWERUPS)
    cu = dict(CURSES)
    if "expansion_1" in packs:
        pw.update(EXPANSION_POWERUPS)
        cu.update(EXPANSION_CURSES)
    for k, v in pw.items():
        defs[k] = {"type": "powerup", **_for_size(v, size)}
    for k, v in cu.items():
        old = CURSES_BEFORE_RULES_5.get(k, {}) if rules < 5 else {}
        defs[k] = {"type": "curse", "count": 1, "blocks": None, "duration_min": None, **_for_size({**v, **old}, size)}
    _apply_edits(defs, edits)
    _apply_custom(defs, custom)
    return defs


def _whole(n, lo: int, hi: int, message: str) -> int:
    """`n` as an int between lo and hi, or a ValueError the lobby shows the host."""
    if isinstance(n, bool) or not isinstance(n, (int, float)) or not lo <= n <= hi or int(n) != n:
        raise ValueError(message)
    return int(n)


def _minutes(value) -> dict:
    sizes = ("small", "medium", "large")
    if isinstance(value, dict):
        return {k: _whole(value.get(k), 1, 180, "Time bonus minutes must be 1–180 for small, medium and large") for k in sizes}
    return dict.fromkeys(sizes, _whole(value, 1, 180, "Time bonus minutes must be 1–180"))


def _cost(value) -> dict:
    if not isinstance(value, dict):
        raise ValueError("A card cost is missing")
    kind = value.get("kind")
    if kind == "none":
        return {"kind": "none"}
    if kind == "honor":
        text = str(value.get("text") or "Confirm the cost on the card").strip()[:200]
        if not text:
            raise ValueError("Honor costs need a short description")
        return {"kind": "honor", "text": text}
    if kind == "discard":
        return {"kind": "discard", "n": _whole(value.get("n", 1), 1, 6, "Discard costs must be 1–6 cards")}
    raise ValueError("Custom costs are none, an honor confirmation, or discarding cards")


def clean_card_edits(raw, packs: list[str]) -> dict:
    """Name, text and time-bonus minutes written over the printed cards."""
    if not raw:
        return {}
    if not isinstance(raw, dict) or len(raw) > 80:
        raise ValueError("Card edits must be a small object")
    known = card_defs(packs)
    out = {}
    for cid, patch in raw.items():
        if cid not in known or not isinstance(patch, dict):
            raise ValueError(f"Can't edit unknown card {cid}")
        d = known[cid]
        item = {}
        if "name" in patch:
            name = str(patch.get("name") or "").strip()[:80]
            if not name:
                raise ValueError("Card name can't be empty")
            item["name"] = name
        if "text" in patch and d["type"] != "time_bonus":
            item["text"] = str(patch.get("text") or "").strip()[:600]
        if "minutes" in patch:
            if d["type"] != "time_bonus":
                raise ValueError("Only time bonuses have minutes")
            item["minutes"] = _minutes(patch["minutes"])
        if item:
            out[str(cid)] = item
    return out


def clean_custom_cards(raw) -> list:
    """Cards the table added. They are house rules: the app records that they were played."""
    if not raw:
        return []
    if not isinstance(raw, list) or len(raw) > 40:
        raise ValueError("At most 40 custom cards")
    out, seen = [], set()
    for c in raw:
        if not isinstance(c, dict):
            raise ValueError("A custom card is missing its fields")
        cid = str(c.get("id") or "")
        if not cid.startswith("c_") or len(cid) > 24 or not cid[2:].replace("_", "").isalnum():
            raise ValueError("Custom card ids must start with c_")
        if cid in seen:
            raise ValueError(f"Duplicate custom card {cid}")
        seen.add(cid)
        kind = c.get("type")
        if kind not in ("time_bonus", "powerup", "curse"):
            raise ValueError("A custom card is a time bonus, powerup or curse")
        name = str(c.get("name") or "").strip()[:80]
        if not name:
            raise ValueError("Custom cards need a name")
        item = {"id": cid, "type": kind, "name": name,
                "count": _whole(c.get("count", 1), 0, 20, "Custom card counts are 0–20")}
        if kind == "time_bonus":
            item["minutes"] = _minutes(c.get("minutes", 5))
        else:
            text = str(c.get("text") or "").strip()[:600]
            if not text:
                raise ValueError(f"{name} needs rules text")
            item["text"] = text
        if kind == "curse":
            item["cost"] = _cost(c.get("cost") or {"kind": "honor", "text": "Do what the card says"})
            blocks = c.get("blocks") or None
            if blocks not in (None, "questions", "transit", "questions+transit"):
                raise ValueError("A curse blocks questions, transit, both, or nothing")
            item["blocks"] = blocks
            dur = c.get("duration_min")
            item["duration_min"] = (None if dur in (None, "", 0) else
                                    _whole(dur, 1, 240, "Curse duration is 1–240 minutes, or blank"))
        out.append(item)
    return out


def clean_deck_counts(raw) -> dict | None:
    if not raw:
        return None
    if not isinstance(raw, dict) or len(raw) > 120:
        raise ValueError("Deck counts must be a small object")
    out = {}
    for cid, n in raw.items():
        if not isinstance(cid, str) or len(cid) > 40:
            raise ValueError("Bad card id in the deck")
        out[cid] = _whole(n, 0, 40, f"Count for {cid} must be 0–40")
    return out or None


def _apply_edits(defs: dict, edits: dict | None) -> None:
    for cid, patch in (edits or {}).items():
        if cid not in defs or not isinstance(patch, dict):
            continue
        d = dict(defs[cid])
        if patch.get("name"):
            d["name"] = str(patch["name"]).strip()[:80]
        if "text" in patch and d["type"] != "time_bonus":
            d["text"] = str(patch["text"]).strip()[:600]
        if d["type"] == "time_bonus" and patch.get("minutes"):
            d["minutes"] = dict(patch["minutes"])
        defs[cid] = d


def _apply_custom(defs: dict, custom: list | None) -> None:
    for c in custom or []:
        extra = {"time_bonus": {"tier": "custom"}, "curse": {"tags": []}}.get(c["type"], {})
        defs[c["id"]] = {**{k: v for k, v in c.items() if k != "id"}, **extra, "custom": True}


def build_deck(packs: list[str], profiles: list[str], ratio: dict | None = None,
               rng: random.Random | None = None, map_features: dict | None = None,
               counts: dict | None = None, edits: dict | None = None,
               custom: list | None = None) -> tuple[list[str], dict]:
    """Return (list of card def ids, report). Filters by profile tags, then
    rebalances curses toward the target ratio (never more than 2x a card)."""
    rng = rng or random.Random()
    ratio = ratio or {"time_bonus": 0.5, "powerup": 0.25, "curse": 0.25}
    defs = card_defs(packs, edits, custom)
    counts_override = counts
    drop = set()
    for p in profiles:
        drop.update(PROFILES.get(p, {}).get("drop_tags", []))
    mf = map_features or {}
    if mf.get("bridges") == 0:
        drop.add("needs-bridges")          # rulebook: remove Bridge Troll if the map has no bridges
    if mf.get("water") is False:
        drop.add("needs-water")
    removed = [k for k, d in defs.items() if d["type"] == "curse" and drop.intersection(d.get("tags", []))]
    counts = {k: d["count"] for k, d in defs.items() if k not in removed}

    def by_type(t):
        return sum(c for k, c in counts.items() if defs[k]["type"] == t)

    # Rebalance: bring curses up toward ratio by doubling surviving curses one at a time.
    # The choice is sorted, not random, so the lobby preview and the dealt deck agree.
    curse_ids = [k for k in counts if defs[k]["type"] == "curse"]
    added = []
    cycle = sorted(curse_ids)
    turn = 0
    while cycle and by_type("curse") / sum(counts.values()) < ratio["curse"] - 0.01:
        cands = [k for k in cycle if counts[k] < 2]
        if not cands:
            break
        k = cands[turn % len(cands)]
        turn += 1
        counts[k] += 1
        added.append(k)
    base_counts = dict(counts)
    if counts_override:
        for k, n in counts_override.items():
            if k not in defs:
                continue
            if n <= 0:
                counts.pop(k, None)
            else:
                counts[k] = n
    curse_ids = [k for k, n in counts.items() if n and defs[k]["type"] == "curse"]
    warnings = []
    if len(curse_ids) < 8:
        warnings.append(f"Only {len(curse_ids)} distinct curses remain")
    if not any(defs[k].get("blocks") and "questions" in (defs[k].get("blocks") or "") for k in curse_ids):
        warnings.append("No curse that blocks questions survives")
    deck = [k for k, c in counts.items() for _ in range(c)]
    rng.shuffle(deck)
    report = {
        "removed": removed, "doubled": added, "warnings": warnings,
        "composition": {t: by_type(t) for t in ("time_bonus", "powerup", "curse")},
        "size": len(deck), "counts": dict(counts), "base_counts": base_counts,
    }
    return deck, report
