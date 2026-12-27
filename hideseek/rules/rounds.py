"""Starting, ending and scoring rounds, and the clock-driven tick."""
from __future__ import annotations

import hashlib
import statistics

from shapely.ops import nearest_points

from .model import Deck, GameError, Hand, Matchup, Round

HIDER_ZONE_INSET = 0.95   # share of the zone radius a late hider is placed within


class RoundsMixin:
    """Starting, ending and scoring rounds, and the clock-driven tick. Mixed into `Game`."""

    def _keys(self, team: str) -> dict:
        s = self.settings
        return {
            "hand_key": "shared" if s["deck_mode"] == "shared" else team,
            "book_key": "shared" if s["question_book"] == "shared" else team,
            "carve_key": "shared" if s["answer_visibility"] == "broadcast" else team,
            "lock_key": "global" if s["question_lock"] == "global" else team,
        }

    def _start_round(self, now: float):
        idx = len(self.rounds)
        hider = self.order[idx]
        seekers = [t for t in self.order if t != hider]
        r = Round(idx=idx, hider=hider, seekers=seekers, start_t=now,
                  hide_end_t=now + 60 * self.hiding_minutes())
        self.rounds.append(r)
        prev = self.rounds[-2] if idx > 0 else None
        if prev and (prev.hider_spot or prev.hider_pos):
            start = list(prev.hider_spot or prev.hider_pos)
        else:
            snap = self.snap
            c = snap.pt(*snap.raw["center"])
            st = snap.stations[snap.nearest_station(c)]
            start = [st["lon"], st["lat"]]
        r.hider_pos = list(start)
        for t in seekers:
            r.positions[t] = list(start)
        for t in seekers:
            k = self._keys(t)
            r.matchups[t] = Matchup(team=t, **k)
            if k["hand_key"] not in r.hands:
                deck, _ = self.make_deck(self.rng)
                r.decks[k["hand_key"]] = Deck(draw=deck)
                r.hands[k["hand_key"]] = Hand(key=k["hand_key"], limit=self.settings["hand_limit"])
            r.books.setdefault(k["book_key"], {"asked": {}, "banned": set()})
            r.carves.setdefault(k["carve_key"], [])
        self._region_cache.clear()
        self.emit(now, f"Round {idx + 1}: {self.teams[hider]['name']} is hiding. "
                  f"Hiding period {self.hiding_minutes():g} min.", kind="phase")

    def _start_next_round(self):
        t0, self.next_round_t = self.next_round_t, None
        self._start_round(t0)
        self.version += 1

    def _end_hiding(self, r: Round, now: float):
        snap = self.snap
        if not r.commit:
            if self.free_anchor:
                self._commit(r, None, now, auto=True, point=r.hider_pos or snap.raw["center"])
            else:
                if r.hider_pos:
                    sid = snap.nearest_station(snap.pt(*r.hider_pos))
                else:
                    sid = self.rng.choice(list(snap.stations))
                self._commit(r, sid, now, auto=True)
        if not r.hider_pos:
            r.hider_pos = list(snap.ll(self.zone_center(r)))
        if self.rules >= 2:
            self._place_in_zone(r, now)
        r.state = "seeking"
        r.seek_start_t = r.hide_end_t
        self.emit(r.hide_end_t, "Hiding period over. Seekers, go! "
                  f"Zone commitment {r.commit['hash']}", kind="phase")

    def _place_in_zone(self, r: Round, now: float):
        """Seeking starts with the hider inside their zone. Every answer is worked out from their
        spot, and answers from outside the zone carve the whole map away: a hider whose train was
        still 2 km short when time ran out made the round unwinnable (soak seed 153)."""
        snap = self.snap
        # a little inside the edge, so the zone polygons the seekers carve with still hold the spot
        zone = self.zone_center(r).buffer(self.zone_radius() * HIDER_ZONE_INSET).intersection(self.play_geom())
        spot = snap.pt(*r.hider_pos)
        if zone.is_empty or zone.covers(spot):
            return
        r.hider_pos = list(snap.ll(nearest_points(zone, spot)[0]))
        self.emit(now, "Hiding time ran out before you reached your zone; you start seeking at its "
                  "nearest edge.", vis="hider", kind="warn")

    def _commit(self, r: Round, sid: str | None, now: float, auto: bool = False, point: list | None = None):
        salt = f"{self.rng.getrandbits(64):016x}"
        what = sid if sid else f"{point[0]:.6f},{point[1]:.6f}"
        h = hashlib.sha256(f"{what}:{salt}".encode()).hexdigest()[:16]
        if r.commit:
            r.old_commits.append(r.commit)
        r.commit = {"station": sid, "point": [round(point[0], 6), round(point[1], 6)] if point else None,
                    "salt": salt, "hash": h, "t": now}
        name = self.snap.stations[sid]["name"] if sid else f"point {what}"
        self.emit(now, f"{'Auto-' if auto else ''}committed hiding station {name}.", vis="hider", kind="commit")

    def _commit_label(self, r: Round) -> str:
        if not r.commit:
            return "?"
        if r.commit.get("station"):
            return self.snap.stations[r.commit["station"]]["name"]
        p = r.commit["point"]
        return f"{p[1]:.5f}, {p[0]:.5f}"

    def _matchup_elapsed(self, r: Round, m: Matchup, now: float) -> float:
        if r.seek_start_t is None:
            return 0.0
        end = m.end_t if m.end_t is not None else now
        total = max(0.0, end - r.seek_start_t)
        counted = r.seek_start_t               # pauses can overlap; each moment stops the clock once
        for start, stop, _ in sorted(r.global_pauses + m.pauses, key=lambda p: p[0]):
            a = max(start, counted if self.rules >= 5 else r.seek_start_t)
            b = min(stop if stop is not None else end, end)
            if b > a:
                total -= b - a
                counted = b
        return max(0.0, total)

    def _paused(self, r: Round, m: Matchup) -> str | None:
        return next((reason for _, end, reason in r.global_pauses + m.pauses if end is None), None)

    def _bonus_seconds(self, hand: Hand) -> float:
        defs = self.defs()
        size = self.settings["size"]
        cards = list(hand.cards)
        tbs = sorted((defs[c["def"]]["minutes"][size] for c in cards if defs[c["def"]]["type"] == "time_bonus"), reverse=True)
        limit = hand.limit
        # hand over limit at round end: keep the best cards only
        if len(cards) > limit:
            tbs = tbs[:limit]
        total = sum(tbs)
        dups = sum(1 for c in cards if c["def"] == "duplicate")
        if dups and tbs:
            total += sum(tbs[:dups])
        return total * 60.0

    def _end_round(self, r: Round, now: float):
        r.state = "over"
        r.end_t = now
        per = {}
        for t, m in r.matchups.items():
            el = min(self._matchup_elapsed(r, m, now), self.cap_seconds())
            bonus = self._bonus_seconds(r.hands[m.hand_key])
            bonus += 60 * sum(c["bonus_min"] for c in r.curses.values() if c["target"] == t and c["bonus_won"])
            per[t] = {"elapsed_s": el, "bonus_s": bonus, "score_s": el + bonus, "found": m.found, "capped": m.capped}
            self.totals[t]["seek_s"] += el
            self.totals[t]["rounds_sought"] += 1
            self.totals[t]["finds"] += int(m.found)
        scores = [v["score_s"] for v in per.values()]
        agg = self.settings["scoring"]
        if self.racing() or agg == "max":
            hide = max(scores)
        elif agg == "median":
            hide = statistics.median(scores)
        elif agg == "sum":
            hide = sum(scores)
        else:
            hide = statistics.mean(scores)
        self.totals[r.hider]["hide_s"] += hide
        reveal = self._commit_label(r)
        r.result = {"matchups": per, "hide_s": hide, "station": reveal,
                    "commit": r.commit, "old_commits": r.old_commits,
                    "trails": {t: self.trail_stats(r, t, now) for t in r.trails}}
        self.emit(now, f"Round {r.idx + 1} over. {self.teams[r.hider]['name']} hid for {hide / 60:.1f} min "
                  f"(station {reveal}; salt {r.commit['salt'] if r.commit else '-'} reveals hash "
                  f"{r.commit['hash'] if r.commit else '-'}).", kind="round_end",
                  data={"round": r.idx, "result": {k: v for k, v in r.result.items() if k != "old_commits"}})
        if len(self.rounds) >= len(self.order):
            self.phase = "finished"
            best = max(self.totals, key=lambda t: self.totals[t]["hide_s"])
            self.emit(now, f"Game over. {self.teams[best]['name']} wins with "
                      f"{self.totals[best]['hide_s'] / 60:.1f} min hidden.", kind="game_end")
        else:
            self.next_round_t = now + 60 * self.settings["planning_min"]
            self.emit(now, f"Next round starts in {self.settings['planning_min']} min from the find spot.", kind="phase")

    def cmd_set_speed(self, pid, cmd, now):
        if not self.sandbox or pid != self.host_id:
            raise GameError("Sandbox host only")
        speed = float(cmd["speed"])
        if not 0.1 <= speed <= 600:
            raise GameError("Speed 0.1–600")
        self.note_speed(speed, now)

    def note_speed(self, speed: float, now: float) -> None:
        """Keep an open answer window the same length in real time when the sandbox clock changes."""
        speed = max(float(speed), 0.1)
        old = self.clock_speed or 1.0
        self.clock_speed = speed
        r = self.round
        if not r or abs(speed - old) < 1e-9:
            return
        for a in r.asks.values():
            if a["status"] == "open" and not a.get("overdue"):
                a["deadline"] = now + (a["deadline"] - now) * (speed / old)
        self.version += 1

    def tick(self, now: float) -> None:
        if self.phase != "playing":
            return
        r = self.round
        if r.state == "over":
            if self.next_round_t is not None and now >= self.next_round_t:
                self._start_next_round()
            return
        if r.state == "hiding" and now >= r.hide_end_t:
            self._end_hiding(r, now)
            self.version += 1
        if r.state != "seeking":
            return
        # move powerup timeout
        if r.move_until is not None and now >= r.move_until:
            self._end_move(r, r.move_until)
            self.version += 1
        # photo pause auto-ends after 10 min
        for p in r.global_pauses:
            if p[1] is None and p[2] == "photo" and now >= p[0] + 600:
                p[1] = p[0] + 600
                self.emit(p[1], "Photo pause over (10 min).", kind="phase")
                self.version += 1
        # a question that comes due is answered from the frozen map, with no card reward
        for a in list(r.asks.values()):
            if a["status"] != "open" or a.get("overdue") or now <= a["deadline"]:
                continue
            a["overdue"] = True
            for m in self._lock_matchups(r, a["lock_key"]):
                m.pauses.append([a["deadline"], None, "overdue"])
            sug = None if a["q"]["category"] == "photo" else self.suggested_answer(r, a)
            if sug and sug.get("value") not in (None, "error"):
                self._settle_answer(r, a, sug["value"], sug.get("label") or sug["value"], now, auto=True)
            else:
                self.emit(a["deadline"], "Question overdue: hider clock paused, no reward for it.",
                          vis=self._ask_vis(a), kind="overdue")
            self.version += 1
        # curse expiry
        for c in r.curses.values():
            if c["status"] in ("active", "proof") and c.get("expires_t") and now >= c["expires_t"]:
                c["status"] = "expired"
                self.emit(c["expires_t"], f"{c['name']} on {self.teams[c['target']]['name']} expired.",
                          vis=["hider", c["target"]], kind="curse")
                self.version += 1
        # caps
        for m in r.matchups.values():
            if m.end_t is None and self._matchup_elapsed(r, m, now) >= self.cap_seconds():
                over = self._matchup_elapsed(r, m, now) - self.cap_seconds()
                m.end_t = now - over
                m.capped = True
                self.emit(m.end_t, f"Time cap reached for {self.teams[m.team]['name']}: the hider reveals their location.",
                          vis=["hider", m.team], kind="cap")
                self.version += 1
        if all(m.end_t is not None for m in r.matchups.values()):
            self._end_round(r, max(m.end_t for m in r.matchups.values()))
            self.version += 1
            # A clock jump can land after the planning gap. Start the next round in this
            # same tick, or the command that jumped the clock sees a finished round.
            if self.phase == "playing" and self.next_round_t is not None and now >= self.next_round_t:
                self._start_next_round()
