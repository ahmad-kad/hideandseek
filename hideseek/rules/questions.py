"""Asking, answering and timing out questions."""
from __future__ import annotations

from typing import Any

from ..units import fmt, parse
from ..weather import WeatherError, validate as validate_weather
from .model import SHARED_INCOME, GameError, Hand, Round, clean_point, clean_text


RADAR_RANGE_M = (1.0, 500_000.0)       # what a custom radar may ask


class QuestionsMixin:
    """Asking, answering and timing out questions. Mixed into `Game`."""

    def cmd_thermo_start(self, pid, cmd, now):
        r, m = self._require_seeker(pid)
        pos = cmd.get("pos") or r.positions.get(m.team)
        if not pos:
            raise GameError("Set your position first")
        r.thermo[m.team] = clean_point(pos)
        self.emit(now, f"{self.teams[m.team]['name']} started a thermometer.", vis=["hider", m.team], kind="question")

    def cmd_ask(self, pid, cmd, now):
        r, m = self._require_hunting(pid)
        gp = self._global_pause(r)
        if gp:
            raise GameError(f"Game paused ({gp})")
        if m.lock_key in r.locks:
            raise GameError("A question is already open; wait for the answer")
        blk = self._blocked(r, m.team, "questions")
        if blk:
            raise GameError(f"Blocked by {blk['name']}")
        q = self.q_by_id(cmd["qid"])
        book = r.books[m.book_key]
        if q["id"] in book["banned"]:
            raise GameError("That question was banned by a curse")
        spotty = [c for c in r.curses.values() if c["target"] == m.team and c.get("category")]
        if any(c["category"] == q["category"] for c in spotty):
            raise GameError(f"{q['category'].capitalize()} questions are switched off by Spotty Memory until you ask another kind")
        cap = self.settings.get("repeat_limit")
        if cap and book["asked"].get(q["id"], 0) >= cap:
            raise GameError(f"That question has been asked {cap}× this round (vetoes count); "
                            "the house rule allows no more")
        pos = cmd.get("pos") or r.positions.get(m.team)
        if not pos:
            raise GameError("Set your position first")
        pos = clean_point(pos)
        extra: dict[str, Any] = {}
        if q["category"] == "radar" and q["distance"] is None:
            extra["distance"] = parse(cmd.get("distance", ""))
            if not RADAR_RANGE_M[0] <= extra["distance"] <= RADAR_RANGE_M[1]:
                raise GameError("Pick a radar between 1 m and 500 km")
        if q.get("source") == "weather":
            # the server attaches the live grid; a replay reads it back from the log
            try:
                extra["weather"] = validate_weather(cmd.get("weather"), q["kind"])
            except WeatherError as e:
                raise GameError(f"No weather reading for this question: {e}") from e
        if q["category"] == "thermometer":
            start = r.thermo.get(m.team)
            if not start:
                raise GameError("Start the thermometer first")
            moved = self.snap.pt(*start).distance(self.snap.pt(*pos))
            if moved < q["distance"]:
                raise GameError(f"Travel at least {q['label']} first (moved {fmt(moved, self.settings['units'])})")
            extra["start"] = start
        elif m.team in r.thermo:
            r.thermo.pop(m.team)
            self.emit(now, "Thermometer cancelled by asking another question.", vis=["hider", m.team], kind="question")
        r.positions[m.team] = pos             # only once nothing can refuse the question
        times = book["asked"].get(q["id"], 0) + 1
        book["asked"][q["id"]] = times
        a = self._new_ask(r, m, q, pos, extra, times, now)
        free = next((c for c in r.curses.values() if c["target"] == m.team and c.get("free_question")), None)
        if free:
            a["free"], free["free_question"] = True, False
        for c in spotty:
            self._roll_category(c)
        txt = q["prompt"] if q["category"] != "radar" or q["distance"] else f"Are you within {fmt(extra['distance'], self.settings['units'])} of me?"
        self.emit(now, f"{self.teams[m.team]['name']} asks: {txt}" + (f" (asked {times}×, {times}× reward)" if times > 1 else ""),
                  vis=self._ask_vis(a), kind="question", data={"ask": a["id"]})
        if m.team in r.thermo and q["category"] == "thermometer":
            r.thermo.pop(m.team)

    def _new_ask(self, r, m, q, pos, extra, times, now) -> dict:
        # The printed window is real minutes. A 10x sandbox clock must not eat it in 30 seconds.
        window = 60 * q.get("window_min", self.settings["answer_window_min"]) * (self.clock_speed or 1.0)
        a = {"id": self._next("q"), "team": m.team, "qid": q["id"], "q": q, "pos": list(pos), "extra": extra,
             "t": now, "deadline": now + window,
             "status": "open", "times": times, "lock_key": m.lock_key, "hand_key": m.hand_key,
             "carve_key": m.carve_key, "book_key": m.book_key, "free": False}
        r.asks[a["id"]] = a
        r.locks[m.lock_key] = a["id"]
        return a

    def suggested_answer(self, r: Round, a: dict) -> dict | None:
        hp = self.hider_point(r)
        if hp is None:
            return None
        extra = dict(a["extra"])
        if r.commit and r.commit.get("station"):
            extra["hider_station"] = r.commit["station"]
        try:
            return self.snap.answer(a["q"], hp, self.snap.pt(*a["pos"]), extra)
        except Exception as e:  # noqa: BLE001
            return {"value": "error", "label": str(e)}

    def cmd_answer(self, pid, cmd, now):
        r = self._require_hider(pid)
        a = r.asks.get(cmd.get("ask"))
        if not a or a["status"] != "open":
            raise GameError("No such open question")
        sug = self.suggested_answer(r, a)
        value = clean_text(cmd.get("value")) or None
        label = clean_text(cmd.get("label"))
        if a["q"]["category"] == "photo":
            value = value or "photo"
            label = label or clean_text(cmd.get("note")) or "Photo sent"
        elif value is None:
            if sug is None:
                raise GameError("No position for the hider; pick an answer")
            value, label = sug["value"], sug["label"]
        self._settle_answer(r, a, value, label or value, now, auto=False)

    def _settle_answer(self, r: Round, a: dict, value, label, now: float, auto: bool = False):
        if a["status"] != "open":
            return
        sug = self.suggested_answer(r, a)
        a["answer"] = {"value": value, "label": label or value}
        a["status"] = "answered"
        a["answered_t"] = now
        if sug and value != sug["value"] and a["q"]["category"] != "photo":
            a["audit"] = {"snapshot_said": sug, "hider_said": value}
        r.locks.pop(a["lock_key"], None)
        self._close_overdue(r, a, now)
        if a["q"]["category"] != "photo" and value not in ("null", "cannot"):
            r.carves[a["carve_key"]].append({"q": a["q"], "value": value, "seeker": a["pos"],
                                             "extra": a["extra"], "ask": a["id"]})
            self._region_cache.pop(a["carve_key"], None)
        who = self.teams[a["team"]]["name"]
        said = a["answer"]["label"]
        self.emit(now, f"The clock ran out. The map answered {who}: {said}. No reward." if auto else f"Answer to {who}: {said}",
                  vis=self._ask_vis(a), kind="answer", data={"ask": a["id"], **({"auto": True} if auto else {})})
        if not a.get("overdue"):
            self._reward(r, a)

    def _close_overdue(self, r: Round, a: dict, now: float):
        if a.get("overdue"):
            for m in self._lock_matchups(r, a["lock_key"]):
                for p in m.pauses:
                    if p[1] is None and p[2] == "overdue":
                        p[1] = now

    def _reward(self, r: Round, a: dict):
        if a["free"]:
            return
        hand = r.hands[a["hand_key"]]
        draw, keep = a["q"]["reward"]
        mult = self.settings["income_multiplier"]
        draw = max(keep, round(draw * mult))
        for _ in range(self._reward_times(r, hand, a["times"])):
            extra = 0
            if hand.chalice_left > 0:
                extra = 1
                hand.chalice_left -= 1
            cards = self._draw(r, hand.key, draw + extra)
            if cards:
                hand.pending.append({"id": self._next("d"), "cards": cards, "keep": min(keep, len(cards)), "ask": a["id"]})

    def _reward_times(self, r: Round, hand: Hand, times: int) -> int:
        """Draws earned by one answer. A hand fed by k seekers at once otherwise picks its 6 cards from
        k times the cards a per-seeker hand sees, and its time bonus counts against every one of them."""
        exp = SHARED_INCOME[self.settings.get("shared_income", "full")]
        if exp == 0.0 or self.settings["question_lock"] == "global":   # one question at a time feeds the pool
            return times
        k = sum(1 for m in r.matchups.values() if m.hand_key == hand.key and m.end_t is None)
        if k <= 1:
            return times
        hand.credit += times / k ** exp
        earned = int(hand.credit + 1e-9)
        hand.credit -= earned
        return earned

    @staticmethod
    def _check_fit(hand: Hand, incoming: list[dict], replace: list[str]) -> None:
        """Past the hand limit, each new card must replace one already held."""
        room = hand.limit - len(hand.cards)
        overflow = max(0, len(incoming) - room)
        if len(replace) != overflow or len(set(replace)) != len(replace):
            if overflow:
                raise GameError(f"Hand limit is {hand.limit}. Choose {overflow} card(s) already in hand to replace.")
            raise GameError("The hand has room, so nothing needs replacing")
        held = {c["uid"] for c in hand.cards}
        if not set(replace) <= held:
            raise GameError("Replace cards from this hand")

    def cmd_keep(self, pid, cmd, now):
        r = self._require_hider(pid)
        hand = self._find_pending_hand(r, cmd.get("draw"))
        pend = next(p for p in hand.pending if p["id"] == cmd.get("draw"))
        keep_ids = list(cmd.get("uids", []))
        if len(keep_ids) > pend["keep"] or len(keep_ids) != len(set(keep_ids)) or not set(keep_ids) <= {c["uid"] for c in pend["cards"]}:
            raise GameError(f"Keep at most {pend['keep']}")
        kept = [c for c in pend["cards"] if c["uid"] in keep_ids]
        replace = list(cmd.get("replace") or [])
        self._check_fit(hand, kept, replace)
        for c in pend["cards"]:
            if c["uid"] not in keep_ids:
                r.decks[hand.key].discard.append(c["def"])
        self._discard(r, hand, replace)
        hand.cards.extend(kept)
        hand.pending.remove(pend)

    def _find_pending_hand(self, r: Round, draw_id: str) -> Hand:
        for h in r.hands.values():
            if any(p["id"] == draw_id for p in h.pending):
                return h
        raise GameError("No such draw")

    def cmd_discard(self, pid, cmd, now):
        r = self._require_hider(pid)
        if not cmd.get("uids"):
            raise GameError("Pick cards to discard")
        hand = self._hand_with(r, cmd["uids"][0])
        self._discard(r, hand, cmd["uids"])

    def _hand_with(self, r: Round, uid: str) -> Hand:
        for h in r.hands.values():
            if any(c["uid"] == uid for c in h.cards):
                return h
        raise GameError("Card not in any hand")
