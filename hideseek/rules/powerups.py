"""The hider's hand: drawing, keeping and playing powerup cards."""
from __future__ import annotations

from .model import MOVE_MINUTES, GameError, Hand, Round


class PowerupsMixin:
    """The hider's hand: drawing, keeping and playing powerup cards. Mixed into `Game`."""

    def cmd_play(self, pid, cmd, now):
        r = self._require_hider(pid)
        hand = self._hand_with(r, cmd["uid"])
        card = next(c for c in hand.cards if c["uid"] == cmd["uid"])
        d = self.defs()[card["def"]]
        if d["type"] == "curse":
            return self._cast(r, hand, card, d, cmd, now)
        if d["type"] != "powerup":
            raise GameError("Time bonuses can't be played; hold them")
        kind = card["def"]
        if kind in ("veto", "randomize"):
            a = r.asks.get(cmd.get("ask"))
            if not a or a["status"] != "open":
                raise GameError("Pick an open question")
            if a["hand_key"] != hand.key:
                raise GameError("That question feeds a different hand")
            self._spend(r, hand, card)
            r.locks.pop(a["lock_key"], None)
            self._close_overdue(r, a, now)
            if kind == "veto":
                a["status"] = "vetoed"
                self.emit(now, f"VETO! {self.teams[r.hider]['name']} refused to answer.", vis=self._ask_vis(a), kind="answer")
            else:
                book = r.books[a["book_key"]]
                book["asked"][a["qid"]] -= 1
                pool = [q for q in self.catalog() if q["category"] == a["q"]["category"] and q["id"] != a["qid"]
                        and not book["asked"].get(q["id"]) and q["id"] not in book["banned"]
                        and not (q["category"] == "radar" and q["distance"] is None)
                        and (self.rules < 5 or q.get("source") != "weather")]     # no reading was taken for it
                a["status"] = "randomized"
                if not pool:
                    self.emit(now, "Randomize found no unasked question; treated as a veto.", vis=self._ask_vis(a), kind="answer")
                    return
                q = self.rng.choice(pool)
                book["asked"][q["id"]] = book["asked"].get(q["id"], 0) + 1
                m = r.matchups[a["team"]]
                extra = a["extra"] if self.rules < 5 else {k: v for k, v in a["extra"].items() if k == "start"}
                na = self._new_ask(r, m, q, a["pos"], extra, 1, now)
                na["free"] = a["free"]
                self.emit(now, f"RANDOMIZED! New question: {q['prompt']}", vis=self._ask_vis(na), kind="question",
                          data={"ask": na["id"]})
            return
        if kind == "duplicate":
            target = next((c for c in hand.cards if c["uid"] == cmd.get("target") and c["uid"] != card["uid"]), None)
            if not target:
                raise GameError("Pick another card in this hand to copy")
            hand.cards.remove(card)
            hand.cards.append({"uid": self._next("c"), "def": target["def"]})
            return
        if "discard" in d:
            uids = self._chosen_discards(cmd, hand, card, d["discard"])
            self._spend(r, hand, card)
            self._discard(r, hand, uids)
            hand.cards.extend(self._draw(r, hand.key, d["draw"]))
            return
        if "expand" in d:
            self._spend(r, hand, card)
            hand.cards.extend(self._draw(r, hand.key, d["draw"]))
            hand.limit += d["expand"]
            return
        if kind == "move":
            if r.endgame_t is not None:
                raise GameError("Move can't be played in the end game")
            if r.move_until and self.rules >= 5:
                raise GameError("You're already moving")
            if r.state != "seeking":
                raise GameError("Move is for the seeking phase")
            hands = list(r.hands.values()) if self.settings["deck_mode"] == "independent" else [hand]
            for h in hands:
                for c in list(h.cards):
                    self._spend(r, h, c)
            mins = self.settings["move_minutes"] or (MOVE_MINUTES[self.settings["size"]] if self.rules >= 5 else self.hiding_minutes())
            r.move_until = now + 60 * mins
            r.global_pauses.append([now, None, "move"])
            old = self._commit_label(r)
            self.emit(now, f"MOVE! The hider is relocating ({mins:g} min max). Seekers freeze. "
                      f"Their old station was {old}.", kind="phase")
            return
        if d.get("custom"):
            self._spend(r, hand, card)
            self.emit(now, f"Played {d['name']}. {d.get('text', '')}", kind="card")
            return
        raise GameError("Unknown powerup")

    @staticmethod
    def _chosen_discards(cmd: dict, hand: Hand, card: dict, n: int | None = None) -> list[str]:
        """The other cards in this hand picked to pay for `card`: `n` of them, or any number."""
        uids = list(cmd.get("uids") or [])
        others = {c["uid"] for c in hand.cards} - {card["uid"]}
        if (n is not None and len(uids) != n) or len(set(uids)) != len(uids) or not set(uids) <= others:
            raise GameError(f"Choose {n or 'any'} other card(s) from this hand to discard")
        return uids

    def _end_move(self, r: Round, now: float):
        r.move_until = None
        for p in r.global_pauses:
            if p[1] is None and p[2] == "move":
                p[1] = now
        self.emit(now, f"Move complete. Seekers may continue. New commitment {r.commit['hash']}", kind="phase")

    def cmd_photo_pause(self, pid, cmd, now):
        r = self._require_hider(pid)
        open_photo = [p for p in r.global_pauses if p[1] is None and p[2] == "photo"]
        if open_photo:
            for p in open_photo:
                p[1] = now
            self.emit(now, "Photo pause over.", kind="phase")
            return
        if self._global_pause(r):
            raise GameError("Already paused")
        r.global_pauses.append([now, None, "photo"])
        self.emit(now, "Photo pause: seekers freeze while the hider finishes the photo (max 10 min).", kind="phase")
