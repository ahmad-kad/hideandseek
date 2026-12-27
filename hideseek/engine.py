"""Rules engine: lobby, rounds, questions, hider deck, curses, clocks, scoring.

Pure Python, no I/O. Every state change goes through Game.handle(player_id, cmd, now)
or Game.tick(now), with `now` in game seconds from a virtual clock, so a game
can be replayed exactly from its command log.
"""
from __future__ import annotations

import hashlib
import json
import random
import secrets
import threading

import shapely
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

from .data.cards import build_deck, card_defs, clean_card_edits, clean_custom_cards, clean_deck_counts
from .data.questions import build_catalog
from .geo import Snapshot, load_map
from .rules.carving import CarvingMixin
from .rules.curses import CursesMixin
from .rules.model import (  # noqa: F401 - re-exported: callers import these from hideseek.engine
    CALIFORNIA, CAP_DEFAULT, HIDING_PERIOD, MIN_PLAY_AREA_M2, PRESETS, RAIL_ZONE_M, RULES_VERSION, SHARED_INCOME,
    SURVIVOR_CACHE_SIZE, TEAM_SLOTS, TRAVEL_MODES, GameError, Hand, Matchup, Player, Round, clean_text, clean_webhooks,
    default_settings, normalize_play_bounds,
)
from .rules.positions import PositionsMixin
from .rules.powerups import PowerupsMixin
from .rules.previews import PreviewsMixin
from .rules.questions import QuestionsMixin
from .rules.rounds import RoundsMixin
from .units import SIZES, parse, value_set


# Settings that later run in clocks and card maths, with the range each may take (None: use the default).
NUMBER_RANGES = {
    "cap_minutes": (1, 6000, "Hide cap is 1 to 6000 minutes, or blank"),
    "hiding_period_min": (0.1, 6000, "Hiding period is up to 6000 minutes, or blank"),
    "move_minutes": (0.1, 6000, "Move time is up to 6000 minutes, or blank"),
    "answer_window_min": (0.1, 600, "Answer window is up to 600 minutes"),
    "planning_min": (0, 6000, "Planning time is 0 to 6000 minutes"),
    "hand_limit": (1, 60, "Hand limit is 1 to 60 cards"),
    "income_multiplier": (0, 20, "Income multiplier is 0 to 20"),
}
OPTIONAL_NUMBERS = {"cap_minutes", "hiding_period_min", "move_minutes"}
LIST_SETTINGS = ("packs", "profiles", "disabled_questions")
OPTIONAL_LISTS = ("admin_layers", "custom_layers")      # None: every one the map has
ZONE_RADIUS_RANGE_M = (10, 100_000)
MAX_TEAM_PLAYERS = 6


def _check_shapes(s: dict) -> None:
    """Reject values that would only fail later, inside a tick or a replay."""
    for key, (lo, hi, message) in NUMBER_RANGES.items():
        v = s.get(key)
        if not (v is None and key in OPTIONAL_NUMBERS) and (
                isinstance(v, bool) or not isinstance(v, (int, float)) or not (lo <= v <= hi or v == 0)):
            raise GameError(message)
    cap = s.get("repeat_limit")
    if cap is not None and (isinstance(cap, bool) or not isinstance(cap, int) or not 1 <= cap <= 9):
        raise GameError("Repeat limit is off, or 1 to 9 asks per question")
    for key in (*LIST_SETTINGS, *(k for k in OPTIONAL_LISTS if s.get(k) is not None)):
        if not isinstance(s.get(key), list) or not all(isinstance(x, str) for x in s[key]):
            raise GameError(f"{key} must be a list of names")


class Game(RoundsMixin, PositionsMixin, QuestionsMixin, PowerupsMixin, CursesMixin, CarvingMixin, PreviewsMixin):
    def __init__(self, game_id: str, name: str, host_name: str, sandbox: bool = False, seed: int | None = None,
                 rules: int = RULES_VERSION):
        self.id = game_id
        self.name = name
        self.code = game_id[:6].upper()
        self.sandbox = sandbox
        self.rules = rules
        self.seed = seed if seed is not None else secrets.randbits(32)
        self.rng = random.Random(self.seed)
        self.settings = default_settings()
        self.players: dict[str, Player] = {}
        self.teams = {s["id"]: {**s, "players": []} for s in TEAM_SLOTS}
        self.phase = "lobby"                 # lobby | playing | finished
        self.approvals: set[str] = set()
        self.ready: set[str] = set()
        self.rounds: list[Round] = []
        self.order: list[str] = []
        self.next_round_t: float | None = None
        self.log: list[dict] = []
        self.totals: dict[str, dict] = {}
        self._uid = 0
        self.version = 0
        self.clock_speed = 1.0
        self._region_cache: dict = {}
        # Commands and ticks run on the server's event loop; previews, the advisor and joins run on
        # worker threads. Anything that changes the game, reads it into a view, or touches the carve
        # caches holds this. Reentrant: the bot sim issues commands from inside a tick.
        self.lock = threading.RLock()
        host = self.add_player(host_name)
        self.host_id = host.id

    def _next(self, prefix: str) -> str:
        self._uid += 1
        return f"{prefix}{self._uid}"

    def emit(self, now: float, text: str, vis: str | list = "all", kind: str = "info", data: dict | None = None):
        # resolve role tags to concrete teams now, so later rounds can't read old private lines
        r = self.round
        if vis != "all" and r is not None:
            tags = vis if isinstance(vis, list) else [vis]
            teams: list[str] = []
            for t in tags:
                if t == "hider":
                    teams.append(r.hider)
                elif t == "seekers":
                    teams.extend(r.seekers)
                else:
                    teams.append(t)
            vis = sorted(set(teams))
        self.log.append({"t": now, "text": text, "vis": vis, "kind": kind, "data": data or {}})

    @property
    def snap(self) -> Snapshot:
        modes = TRAVEL_MODES[self.settings.get("travel_mode", "transit")]["stations"]
        if self.phase == "lobby":
            return load_map(self.settings["map_id"]).view(modes)
        # Once a game starts it keeps the map exactly as it was, even if someone adds place layers.
        if getattr(self, "_pinned_map", None) is None or self._pinned_map.id != self.settings["map_id"]:
            self._pinned_map = load_map(self.settings["map_id"])
        return self._pinned_map.view(modes)

    @property
    def free_anchor(self) -> bool:
        """On foot / by car the hiding zone is centred anywhere, not on a station (rulebook variant)."""
        return TRAVEL_MODES[self.settings.get("travel_mode", "transit")]["free_anchor"]

    def zone_center(self, r: "Round"):
        if not r.commit:
            return None
        if r.commit.get("point"):
            return self.snap.pt(*r.commit["point"])
        return self.snap.station_pt[r.commit["station"]]

    def play_geom(self):
        """Map area the hider may use: the frozen boundary, or its overlap with the lobby's bounds."""
        snap = self.snap
        raw = self.settings.get("play_bounds")
        key = (snap.id, json.dumps(raw, sort_keys=True) if raw else None)
        cached = getattr(self, "_play_cache", None)
        if cached and cached[0] == key:
            return cached[1]
        geom = snap.boundary
        outline = None
        cut = None
        try:
            if raw and raw.get("regions"):
                picked = set(raw["regions"]["ids"])
                polys = [poly for rid, _, poly in snap.admin.get(raw["regions"]["set"], []) if rid in picked]
                cut = unary_union(polys).buffer(0).intersection(snap.boundary) if polys else None
            elif raw and raw.get("polygon"):
                cut = snap.proj.to_m(shape(raw["polygon"])).buffer(0).intersection(snap.boundary)
            if cut is not None and cut.geom_type == "GeometryCollection":
                cut = unary_union([g for g in cut.geoms if "Polygon" in g.geom_type])
            if cut is not None and not cut.is_empty and cut.area >= MIN_PLAY_AREA_M2:
                geom = cut
                outline = mapping(snap.proj.to_ll(geom.simplify(40)))
        except Exception:
            geom = snap.boundary
            outline = None
        self._play_cache = (key, geom, outline)
        return geom

    def play_area_public(self) -> dict:
        geom = self.play_geom()
        raw = self.settings.get("play_bounds") or {}
        outline = self._play_cache[2] if raw else None
        snap = self.snap
        sids = list(snap.station_pt)
        near = shapely.dwithin(geom, shapely.points([snap.station_pt[s].coords[0] for s in sids]), self.zone_radius())
        in_play = [s for s, ok in zip(sids, near) if ok]
        lines = {ln for s in in_play for ln in snap.station_lines[s]}
        return {"km2": round(geom.area / 1e6, 1), "custom": bool(raw), "label": raw.get("label") or "",
                "outline": outline, "stations": len(in_play), "lines": len(lines),
                "regions": raw.get("regions")}

    def _base_key(self) -> tuple:
        snap = self.snap
        raw = self.settings.get("play_bounds")
        return (snap.hash, json.dumps(raw, sort_keys=True) if raw else None, round(self.zone_radius(), 3), self.free_anchor)

    def base_region(self):
        key = self._base_key()
        cached = self.__dict__.get("_base_cache")
        if cached and cached[0] == key:
            return cached[1]
        area = self.play_geom()
        reg = area if self.free_anchor else self.snap.candidate_region(self.zone_radius()).intersection(area)
        self._base_cache = (key, reg)
        return reg

    def carved(self, r: Round, carve_key: str, cons: list | None = None):
        """Region left after applying `cons` (default: all of the team's carves), as a geometry.

        Every prefix is kept, so a new answer costs one overlay on the previous map, and a preview
        "before this ask" reuses the map as it was then. Entries are matched by identity, so an
        undone manual carve (flag flipped in place) re-carves from that point on."""
        cons = r.carves[carve_key] if cons is None else cons
        states = self.__dict__.setdefault("_carve_states", {})
        base_key = (r.idx, self._base_key())
        st = states.get(carve_key)
        if st is None or st[0] != base_key:
            st = states[carve_key] = (base_key, [])
        steps = st[1]
        n = 0
        while n < len(steps) and n < len(cons) and steps[n][0] is cons[n] and steps[n][1] == bool(cons[n].get("undone")):
            n += 1
        reg = steps[n - 1][2] if n else self.base_region()
        rad = self.zone_radius()
        del steps[n:]
        for c in cons[n:]:
            reg = self.snap.carve(reg, [c], rad)
            steps.append((c, bool(c.get("undone")), reg))
        return reg

    def survivors(self, region, within: list[str] | None = None) -> list[str]:
        """`within`: survivors of a region this one was carved from (a superset), to test fewer zones."""
        if self.free_anchor:
            return []
        cache = self.__dict__.setdefault("_survivors", {})
        hit = cache.get(id(region))
        if hit is not None and hit[0] is region:
            return hit[1]
        out = self.snap.surviving_stations(region, self.zone_radius(), within)
        cache[id(region)] = (region, out)
        if len(cache) > SURVIVOR_CACHE_SIZE:
            cache.pop(next(iter(cache), None), None)   # two preview threads may evict at once
        return out

    @property
    def round(self) -> Round | None:
        return self.rounds[-1] if self.rounds else None

    def active_teams(self) -> list[str]:
        return [s["id"] for s in TEAM_SLOTS[: self.settings["teams"]]]

    def base_zone_radius(self, s: dict | None = None) -> float:
        s = s or self.settings
        if s.get("zone_radius"):
            return parse(s["zone_radius"])
        if self.rules >= 3 and s.get("travel_mode", "transit") == "transit":
            return RAIL_ZONE_M[s["units"]]
        return value_set(s["units"])["zone"][s["size"]]

    def zone_radius(self) -> float:
        base = self.base_zone_radius()
        r = self.round
        return base * (r.zone_mult if r else 1.0)

    def racing(self) -> bool:
        """The first find ends every seeker team's hunt. Always so from rules 4."""
        return self.rules >= 4 or self.settings["round_end"] == "first_find"

    def hiding_minutes(self) -> float:
        return self.settings["hiding_period_min"] or HIDING_PERIOD[self.settings["size"]]

    def cap_seconds(self) -> float:
        return 60 * (self.settings["cap_minutes"] or CAP_DEFAULT[self.settings["size"]])

    def catalog(self) -> list[dict]:
        """The question list. Built once per map and question settings: views, previews and the
        advisor all ask for it, often several times per request. Treat the entries as read-only."""
        s = self.settings
        snap = self.snap
        key = (snap.hash, s["size"], s["units"], json.dumps(sorted(s["disabled_questions"])),
               json.dumps(s.get("admin_layers"), sort_keys=True), s.get("extra_questions", False),
               self.free_anchor, json.dumps(s.get("custom_layers"), sort_keys=True), s.get("weather_questions", False),
               self.rules, s.get("infra_questions", False))
        hit = self.__dict__.get("_catalog")
        if hit is None or hit[0] != key:
            hit = self._catalog = (key, build_catalog(s["size"], s["units"], snap.layers_summary, set(s["disabled_questions"]),
                                                      admin_layers=s.get("admin_layers"), extra=s.get("extra_questions", False),
                                                      free_anchor=self.free_anchor, custom_layers=s.get("custom_layers"),
                                                      border_measuring=self.rules < 3 or s.get("extra_questions", False),
                                                      weather=s.get("weather_questions", False), rules=self.rules,
                                                      infra=s.get("infra_questions", False)))
        return list(hit[1])

    def q_by_id(self, qid: str) -> dict:
        q = next((q for q in self.catalog() if q["id"] == qid), None)
        if q is None:
            raise GameError(f"Unknown question {qid}")
        return q

    def defs(self) -> dict:
        s = self.settings
        return card_defs(s["packs"], s.get("card_edits"), s.get("custom_cards"), s["size"], self.rules)

    def make_deck(self, rng: random.Random | None = None, settings: dict | None = None, snap: Snapshot | None = None):
        """(shuffled card ids, report). Pass the game's own `rng` only to deal; previews must not advance it."""
        s = settings or self.settings
        return build_deck(s["packs"], s["profiles"], rng=rng, map_features=(snap or self.snap).features(),
                          counts=s.get("deck_counts"), edits=s.get("card_edits"), custom=s.get("custom_cards"))

    def team_of(self, pid: str) -> str | None:
        p = self.players.get(pid)
        return p.team if p else None

    def add_player(self, name: str, is_bot: bool = False, token: str | None = None) -> Player:
        """Late joiners (after start) stay spectators: they never get a team."""
        name = (name or "Player").strip()[:24]
        p = Player(id=self._next("p"), name=name, is_bot=is_bot)
        if token:
            p.token = token
        self.players[p.id] = p
        self.version += 1
        return p

    def _require_host(self, pid: str):
        if pid != self.host_id:
            raise GameError("Only the host can do that")

    def _require_lobby(self):
        if self.phase != "lobby":
            raise GameError("The game has already started")

    def _reset_approvals(self):
        self.approvals.clear()
        self.ready.clear()

    def settings_hash(self) -> str:
        keys = sorted(k for k in self.settings if k != "webhooks")
        blob = repr([(k, self.settings[k]) for k in keys]) + self.snap.hash
        return hashlib.sha256(blob.encode()).hexdigest()[:12]

    def handle(self, pid: str, cmd: dict, now: float) -> None:
        if pid not in self.players:
            raise GameError("Unknown player")
        self.tick(now)
        t = cmd.get("type")
        fn = getattr(self, f"cmd_{t}", None)
        if fn is None:
            raise GameError(f"Unknown command {t!r}")
        fn(pid, cmd, now)
        self.version += 1
        self.tick(now)

    # -- lobby commands
    def cmd_join_team(self, pid, cmd, now):
        self._require_lobby()
        team = cmd.get("team")
        if team is not None and team not in self.active_teams():
            raise GameError("No such team")
        p = self.players[pid]
        if team and team != p.team and len(self.teams[team]["players"]) >= MAX_TEAM_PLAYERS:
            raise GameError(f"Team is full ({MAX_TEAM_PLAYERS} max)")
        if p.team:
            self.teams[p.team]["players"].remove(pid)
        p.team = team
        if team:
            self.teams[team]["players"].append(pid)
        self.ready.discard(pid)

    def cmd_rename_team(self, pid, cmd, now):
        self._require_lobby()
        tid = self.team_of(pid)
        if not tid:
            raise GameError("Join a team first")
        self.teams[tid]["name"] = clean_text(cmd.get("name"), 24).strip() or self.teams[tid]["name"]

    def cmd_update_settings(self, pid, cmd, now):
        self._require_host(pid)
        self._require_lobby()
        patch = cmd.get("settings", {})
        s = dict(self.settings)
        known = default_settings()
        for k, v in patch.items():
            if k not in s and k not in known:
                raise GameError(f"Unknown setting {k}")
            s[k] = v
        if "preset" in patch:
            if patch["preset"] not in PRESETS:
                raise GameError("Unknown preset")
            s.update(PRESETS[patch["preset"]])
        if s["size"] not in SIZES:
            raise GameError("Bad size")
        if s["units"] not in ("us", "metric"):
            raise GameError("Bad units")
        if s["teams"] not in (2, 3, 4) or not isinstance(s["teams"], int):
            raise GameError("2 to 4 teams")
        if s["location_mode"] not in ("honor", "live"):
            raise GameError("Bad location mode")
        if s["shared_income"] not in SHARED_INCOME:
            raise GameError("Shared income is full, sqrt or split")
        if s.get("travel_mode", "transit") not in TRAVEL_MODES:
            raise GameError("Bad travel mode")
        if s.get("zone_radius"):
            if not ZONE_RADIUS_RANGE_M[0] <= parse(s["zone_radius"]) <= ZONE_RADIUS_RANGE_M[1]:
                raise GameError("Zone radius is 10 m to 100 km")
        _check_shapes(s)
        s["webhooks"] = clean_webhooks(s.get("webhooks"))
        try:
            snap = load_map(s["map_id"]).view(TRAVEL_MODES[s.get("travel_mode", "transit")]["stations"])
        except KeyError as e:
            raise GameError(str(e)) from e
        try:
            s["card_edits"] = clean_card_edits(s.get("card_edits"), s["packs"]) or None
            s["custom_cards"] = clean_custom_cards(s.get("custom_cards"))
            s["deck_counts"] = clean_deck_counts(s.get("deck_counts"))
        except ValueError as e:
            raise GameError(str(e)) from e
        radius = self.base_zone_radius(s)
        free = TRAVEL_MODES[s.get("travel_mode", "transit")]["free_anchor"]
        try:
            s["play_bounds"] = normalize_play_bounds(s.get("play_bounds"), snap, radius, free)
        except GameError:
            if "play_bounds" in patch:
                raise
            s["play_bounds"] = None          # a box from another map doesn't apply here
        if not self.make_deck(settings=s, snap=snap)[0]:
            raise GameError("The deck has no cards")
        # drop players from teams that no longer exist
        for tid in [x["id"] for x in TEAM_SLOTS[s["teams"]:]]:
            for p in list(self.teams[tid]["players"]):
                self.players[p].team = None
            self.teams[tid]["players"] = []
        webhooks_only = set(patch) <= {"webhooks"}
        self.settings = s
        if not webhooks_only:
            self._reset_approvals()

    def cmd_add_bots(self, pid, cmd, now):
        """Fill every empty team with simulated players (sandbox/testing)."""
        self._require_host(pid)
        self._require_lobby()
        per = min(int(cmd.get("per_team", 1)), MAX_TEAM_PLAYERS)
        for tid in self.active_teams():
            while len(self.teams[tid]["players"]) < per:
                b = self.add_player(f"{self.teams[tid]['letter']}-bot{len(self.teams[tid]['players']) + 1}", is_bot=True)
                b.team = tid
                self.teams[tid]["players"].append(b.id)
                self.ready.add(b.id)
        for tid in self.active_teams():
            if all(self.players[p].is_bot for p in self.teams[tid]["players"]):
                self.approvals.add(tid)

    def cmd_approve(self, pid, cmd, now):
        self._require_lobby()
        tid = self.team_of(pid)
        if not tid:
            raise GameError("Join a team first")
        if cmd.get("hash") and cmd["hash"] != self.settings_hash():
            raise GameError("Settings changed since you looked; review and approve again")
        self.approvals.add(tid)

    def cmd_ready(self, pid, cmd, now):
        self._require_lobby()
        if not self.team_of(pid):
            raise GameError("Join a team first")
        if cmd.get("value", True):
            self.ready.add(pid)
        else:
            self.ready.discard(pid)

    def cmd_start(self, pid, cmd, now):
        self._require_host(pid)
        self._require_lobby()
        teams = self.active_teams()
        empty = [self.teams[t]["name"] for t in teams if not self.teams[t]["players"]]
        if empty:
            raise GameError(f"Empty teams: {', '.join(empty)}")
        missing = [self.teams[t]["name"] for t in teams if t not in self.approvals]
        if missing and not cmd.get("force"):
            raise GameError(f"Waiting for approval from {', '.join(missing)}")
        unready = [p.name for p in self.players.values() if p.team and p.id not in self.ready]
        if unready and not cmd.get("force"):
            raise GameError(f"Not ready: {', '.join(unready)}")
        self.phase = "playing"
        self.order = list(teams)
        self.rng.shuffle(self.order)
        if self.sandbox and cmd.get("hides_last") in self.order:       # lets a first practice begin as a seeker
            self.order.append(self.order.pop(self.order.index(cmd["hides_last"])))
        self.totals = {t: {"hide_s": 0.0, "seek_s": 0.0, "rounds_sought": 0, "finds": 0} for t in teams}
        self.emit(now, f"Game started on {self.snap.name}. Hiding order: "
                  + " → ".join(self.teams[t]["name"] for t in self.order), kind="phase")
        self._start_round(now)

    def _round_playing(self) -> Round:
        if self.phase != "playing" or not self.round or self.round.state == "over":
            raise GameError("No round in progress")
        return self.round

    def _require_hider(self, pid: str) -> Round:
        r = self._round_playing()
        if self.team_of(pid) != r.hider:
            raise GameError("Only the hiding team can do that")
        return r

    def _require_seeker(self, pid: str) -> tuple[Round, Matchup]:
        r = self._round_playing()
        t = self.team_of(pid)
        if t not in r.matchups:
            raise GameError("Only seekers can do that")
        return r, r.matchups[t]

    def _require_hunting(self, pid: str) -> tuple[Round, Matchup]:
        r, m = self._require_seeker(pid)
        if r.state != "seeking":
            raise GameError("Seeking hasn't started")
        if m.end_t is not None:
            raise GameError("Your hunt is already over")
        return r, m

    def _lock_matchups(self, r: Round, lock_key: str) -> list[Matchup]:
        return [m for m in r.matchups.values() if m.lock_key == lock_key]

    def seeker_audience(self, team: str) -> list[str]:
        """Seeker teams allowed to see `team`'s asks, map, and trail."""
        if self.settings["answer_visibility"] == "broadcast":
            return list(self.round.seekers)
        return [team]

    def _ask_vis(self, a: dict):
        return ["hider", *self.seeker_audience(a["team"])]

    def _global_pause(self, r: Round) -> str | None:
        return next((reason for _, end, reason in r.global_pauses if end is None), None)

    def hider_point(self, r: Round):
        snap = self.snap
        if r.endgame_t is not None and r.hider_spot:
            return snap.pt(*r.hider_spot)
        if r.hider_pos:
            return snap.pt(*r.hider_pos)
        if r.commit:
            return self.zone_center(r)
        return None

    def _draw(self, r: Round, key: str, n: int) -> list[dict]:
        d = r.decks[key]
        out = []
        for _ in range(n):
            if not d.draw:
                if not d.discard:
                    break
                d.draw = d.discard
                d.discard = []
                self.rng.shuffle(d.draw)
            out.append({"uid": self._next("c"), "def": d.draw.pop()})
        return out

    def _discard(self, r: Round, hand: Hand, uids: list[str]):
        held = {c["uid"]: c for c in hand.cards}
        if len(set(uids)) != len(uids) or not set(uids) <= set(held):
            raise GameError("Card not in hand")
        for u in uids:
            self._spend(r, hand, held[u])

    def _spend(self, r: Round, hand: Hand, card: dict):
        hand.cards.remove(card)
        r.decks[hand.key].discard.append(card["def"])

    def _blocked(self, r: Round, team: str, what: str) -> dict | None:
        for c in r.curses.values():
            if c["target"] == team and c["status"] in ("active", "proof") and c.get("blocks") and what in c["blocks"]:
                return c
        return None
