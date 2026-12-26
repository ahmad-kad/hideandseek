"""Casting curses, their effects, proof and clearing."""
from __future__ import annotations

from ..units import fmt
from .model import GameError, Hand, Round


class CursesMixin:
    """Casting curses, their effects, proof and clearing. Mixed into `Game`."""

    def _cast(self, r: Round, hand: Hand, card: dict, d: dict, cmd: dict, now: float):
        target = cmd.get("target")
        if target not in r.matchups or r.matchups[target].end_t is not None:
            raise GameError("Pick a seeker team still hunting")
        if d.get("blocks") and any(c["target"] == target and c["status"] in ("active", "proof") and c.get("blocks")
                                   for c in r.curses.values()):
            raise GameError("That team already has a blocking curse; only one at a time")
        cost = d["cost"]
        others = [c for c in hand.cards if c["uid"] != card["uid"]]
        snap = self.snap
        size = self.settings["size"]
        units = self.settings["units"]
        to_discard: list[str] = []
        fizzle = None
        k = cost["kind"]
        if k == "discard":
            to_discard = list(cmd.get("uids", []))
            if len(to_discard) != cost["n"] or card["uid"] in to_discard:
                raise GameError(f"Choose {cost['n']} other card(s) to discard")
        elif k == "discard_hand":
            to_discard = [c["uid"] for c in others]
        elif k == "discard_type":
            to_discard = list(cmd.get("uids", []))
            defs = self.defs()
            if len(to_discard) != 1 or defs[next(c for c in others if c["uid"] == to_discard[0])["def"]]["type"] != cost["type"]:
                raise GameError(f"Discard one {cost['type']}")
        elif k == "discard_bonus_minutes":
            to_discard = list(cmd.get("uids", []))
            defs = self.defs()
            mins = 0
            for u in to_discard:
                c = next((c for c in others if c["uid"] == u), None)
                if not c or defs[c["def"]]["type"] != "time_bonus":
                    raise GameError("Discard time bonuses only")
                mins += defs[c["def"]]["minutes"][size]
            if mins < cost["minutes"]:
                raise GameError(f"Discard at least {cost['minutes']} min of time bonuses")
        elif k == "roll":
            roll = self.rng.randint(1, 6)
            if roll in cost["fail_on"]:
                fizzle = f"rolled {roll}: no effect"
        elif k == "seekers_far":
            need = cost["meters"][size]
            pos = r.positions.get(target)
            hp = self.hider_point(r)
            if pos and hp is not None:
                dist = snap.pt(*pos).distance(hp)
                if dist < need:
                    raise GameError(f"Seekers must be at least {fmt(need, units)} away (they're {fmt(dist, units)})")
            elif not cmd.get("cost_confirmed"):
                raise GameError("Seeker position unknown: confirm the cost is met")
        elif k == "seekers_near_water":
            pos = r.positions.get(target)
            if pos and snap.water:
                dist = min(w.distance(snap.pt(*pos)) for w in snap.water + snap.coastline)
                if dist > cost["meters"]:
                    raise GameError(f"Seekers must be within {fmt(cost['meters'], units)} of water")
            elif not cmd.get("cost_confirmed"):
                raise GameError("Seeker position unknown: confirm the cost is met")
        elif k == "honor":
            if not cmd.get("cost_confirmed"):
                raise GameError(f"Confirm the casting cost: {cost['text']}")
        elif k == "none":
            pass
        else:
            raise GameError("This card's cost isn't one the table can check")
        # effects needing input
        effect = d.get("effect")
        bans = []
        if effect == "ban3" and not fizzle:
            bans = list(cmd.get("bans", []))
            cats = {self.q_by_id(b)["category"] for b in bans}
            if len(bans) != 3 or len(cats) != 3:
                raise GameError("Ban exactly three questions from three different categories")
        # pay
        hand.cards.remove(card)
        r.decks[hand.key].discard.append(card["def"])
        if to_discard:
            self._discard(r, hand, to_discard)
        if fizzle:
            self.emit(now, f"{d['name']} fizzled ({fizzle}).", vis="hider", kind="curse")
            return
        if effect == "ban3":
            r.books[r.matchups[target].book_key]["banned"].update(bans)
        if effect == "chalice":
            hand.chalice_left += 3
        if effect == "zone_x1.5":
            r.zone_mult *= 1.5
        cid = self._next("k")
        r.curses[cid] = {"id": cid, "def": card["def"], "name": d["name"], "text": d["text"], "target": target,
                         "cast_t": now, "blocks": d.get("blocks"),
                         "expires_t": now + 60 * d["duration_min"] if d.get("duration_min") else None,
                         "status": "active" if (d.get("blocks") or d.get("duration_min")) else "standing",
                         "proof": None, "note": cmd.get("note", ""), "bans": bans}
        extra = f" Banned: {', '.join(self.q_by_id(b)['label'] for b in bans)}." if bans else ""
        self.emit(now, f"CURSE on {self.teams[target]['name']}: {d['name']}. {d['text']}{extra}"
                  + (f" Hider note: {cmd['note']}" if cmd.get("note") else ""),
                  vis=["hider", target], kind="curse", data={"curse": cid})

    def cmd_curse_proof(self, pid, cmd, now):
        r, m = self._require_seeker(pid)
        c = r.curses.get(cmd.get("curse"))
        if not c or c["target"] != m.team or c["status"] != "active":
            raise GameError("No such active curse on your team")
        c["status"] = "proof"
        c["proof"] = str(cmd.get("note", ""))[:300] or "done"
        self.emit(now, f"{self.teams[m.team]['name']} submitted proof for {c['name']}: {c['proof']}",
                  vis=["hider", m.team], kind="curse", data={"curse": c["id"]})

    def cmd_curse_resolve(self, pid, cmd, now):
        r = self._require_hider(pid)
        c = r.curses.get(cmd.get("curse"))
        if not c or c["status"] != "proof":
            raise GameError("No proof waiting on that curse")
        if cmd.get("accept", True):
            c["status"] = "cleared"
            self.emit(now, f"{c['name']} cleared for {self.teams[c['target']]['name']}.", vis=["hider", c["target"]], kind="curse")
        else:
            c["status"] = "active"
            self.emit(now, f"Proof for {c['name']} rejected.", vis=["hider", c["target"]], kind="curse")
