"""What each player is allowed to see. The server sends only this."""
from __future__ import annotations

from .engine import TEAM_SLOTS, Game, Round
from .units import fmt


def _card(game: Game, c: dict) -> dict:
    d = game.defs()[c["def"]]
    out = {"uid": c["uid"], "def": c["def"], "type": d["type"], "name": d["name"]}
    if d["type"] == "time_bonus":
        out["tier"] = d["tier"]
        out["minutes"] = d["minutes"][game.settings["size"]]
    else:
        out["text"] = d.get("text", "")
    if d["type"] == "curse":
        out["cost"] = d["cost"]
        out["cost_label"] = _cost_label(game, d["cost"])
        out["blocks"] = d.get("blocks")
        out["duration_min"] = d.get("duration_min")
        out["effect"] = d.get("effect")
    if d["type"] == "powerup":
        for k in ("discard", "draw", "expand"):
            if k in d:
                out[k] = d[k]
    if d.get("custom"):
        out["custom"] = True
    return out


def _cost_label(game: Game, cost: dict) -> str:
    k = cost["kind"]
    size, units = game.settings["size"], game.settings["units"]
    if k == "discard":
        return f"Discard {cost['n']} card{'s' if cost['n'] > 1 else ''}"
    if k == "discard_hand":
        return "Discard your hand"
    if k == "discard_type":
        return f"Discard a {cost['type']}"
    if k == "discard_bonus_minutes":
        return f"Discard ≥ {cost['minutes']} min of time bonuses"
    if k == "roll":
        return f"Roll a die; {'/'.join(map(str, cost['fail_on']))} = no effect"
    if k == "seekers_far":
        return f"Seekers at least {fmt(cost['meters'][size], units)} away"
    if k == "seekers_near_water":
        return f"Seekers within {fmt(cost['meters'], units)} of water"
    if k == "none":
        return "No extra cost"
    return cost.get("text", "")


def _ask_view(game: Game, r: Round, a: dict, hider: bool) -> dict:
    out = {k: a[k] for k in ("id", "team", "qid", "t", "deadline", "status", "times", "pos")}
    out["category"] = a["q"]["category"]
    out["label"] = a["q"]["label"]
    out["prompt"] = a["q"]["prompt"]
    if a["extra"].get("distance"):
        out["prompt"] = f"Are you within {fmt(a['extra']['distance'], game.settings['units'])} of me?"
    if a["q"]["category"] == "radar":
        dist = a["extra"].get("distance") or a["q"].get("distance")
        if dist:
            out["distance_m"] = dist
    out["reward"] = a["q"]["reward"]
    out["overdue"] = bool(a.get("overdue"))
    out["answer"] = a.get("answer")
    out["extra"] = {k: v for k, v in a["extra"].items() if k in ("start", "distance")}
    if a["q"].get("source") == "weather":
        out["weather_t"] = a["extra"]["weather"].get("t")
    if hider:
        out["hand_key"] = a["hand_key"]
        if a["status"] == "open":
            out["suggested"] = game.suggested_answer(r, a)
            out["options"] = _options(game, a)
        if a.get("audit"):
            out["audit"] = a["audit"]
    return out


def _options(game: Game, a: dict) -> list[dict]:
    cat = a["q"]["category"]
    if a["q"].get("source") in ("weather", "population") or cat == "weather":
        snap = game.snap
        return [{"value": v, "label": lab} for v, lab in snap.outcomes(a["q"], snap.pt(*a["pos"]), a["extra"])]
    if cat == "radar":
        return [{"value": "hit", "label": "Hit"}, {"value": "miss", "label": "Miss"}]
    if cat == "thermometer":
        return [{"value": "hotter", "label": "Hotter"}, {"value": "colder", "label": "Colder"}]
    if cat == "measuring":
        return [{"value": "closer", "label": "Closer"}, {"value": "further", "label": "Further"}]
    if cat == "matching":
        if a["q"].get("kind") == "station_name_length":
            return [{"value": "same", "label": "Same length"}, {"value": "longer", "label": "No, longer"},
                    {"value": "shorter", "label": "No, shorter"}]
        return [{"value": "yes", "label": "Yes"}, {"value": "no", "label": "No"}]
    if cat == "tentacles":
        snap = game.snap
        layer = a["q"]["layer"]
        idxs = snap.within_reach(layer, snap.pt(*a["pos"]), a["q"]["reach"])
        opts = [{"value": str(i), "label": snap.pois[layer][i]["name"]} for i in idxs]
        if not idxs:
            # a hider within reach has nothing to name: the question is void (Snapshot.answer agrees)
            opts.append({"value": "null", "label": "Nothing in reach of the seekers"})
        return opts + [{"value": "out", "label": "Out of reach"}]
    if cat == "photo":
        return [{"value": "photo", "label": "Photo sent"}, {"value": "cannot", "label": "I cannot answer"}]
    return []


def round_clock(game: Game, r: Round, now: float) -> dict:
    """The only part of a view that changes with time alone (besides `now`)."""
    out = {}
    for t, m in r.matchups.items():
        out[t] = {"elapsed_s": game._matchup_elapsed(r, m, now), "ended": m.end_t is not None,
                  "found": m.found, "capped": m.capped, "paused": game._paused(r, m)}
    return out


def _vis_ok(entry_vis, me_team: str | None, r: Round | None, god: bool) -> bool:
    if god or entry_vis == "all":
        return True
    vis = entry_vis if isinstance(entry_vis, list) else [entry_vis]
    return me_team is not None and me_team in vis


def view_for(game: Game, pid: str | None, now: float, god: bool = False) -> dict:
    me = game.players.get(pid) if pid else None
    my_team = me.team if me else None
    snap = game.snap
    s = game.settings
    out: dict = {
        "id": game.id, "name": game.name, "code": game.code, "sandbox": game.sandbox, "now": now,
        "version": game.version, "phase": game.phase, "host": game.host_id,
        "me": {"id": me.id, "name": me.name, "team": me.team} if me else None,
        "god": god,
        "settings": {k: v for k, v in s.items() if k != "webhooks" or (me and me.id == game.host_id)},
        "settings_hash": game.settings_hash(),
        "teams": [{**{k: game.teams[t["id"]][k] for k in ("id", "name", "color", "shape", "letter")},
                   "players": [{"id": p, "name": game.players[p].name, "bot": game.players[p].is_bot,
                                "ready": p in game.ready} for p in game.teams[t["id"]]["players"]],
                   "approved": t["id"] in game.approvals}
                  for t in TEAM_SLOTS[: s["teams"]]],
        "spectators": [{"id": p.id, "name": p.name} for p in game.players.values() if not p.team],
        "map": {"id": snap.id, "name": snap.name, "hash": snap.hash, "suggested_size": snap.suggest_size(),
                "summary": snap.layers_summary()},
        "zone_radius": game.zone_radius(),
        "free_anchor": game.free_anchor,
        "zone_radius_label": fmt(game.zone_radius(), s["units"]),
        "play_area": game.play_area_public() if game.phase == "lobby" else None,
        "totals": game.totals,
        "order": game.order,
        "rounds": [{"idx": x.idx, "hider": x.hider, "result": x.result} for x in game.rounds if x.result],
        "next_round_t": game.next_round_t,
    }
    r = game.round
    if game.phase == "lobby":
        from .data.cards import build_deck, card_defs
        _, rep = build_deck(s["packs"], s["profiles"], map_features=snap.features(), counts=s.get("deck_counts") or None,
                            edits=s.get("card_edits") or None, custom=s.get("custom_cards") or None)
        defs = card_defs(s["packs"], s.get("card_edits") or None, s.get("custom_cards") or None)
        out["deck_report"] = {k: rep[k] for k in ("removed", "doubled", "warnings", "composition", "size")}
        out["deck_cards"] = [{
            "id": k, "type": d["type"], "name": d["name"], "text": d.get("text", ""),
            "count": rep["counts"].get(k, 0), "base_count": rep["base_counts"].get(k, 0),
            "custom": bool(d.get("custom")), "minutes": d.get("minutes"), "tier": d.get("tier"),
            "cost": d.get("cost"), "blocks": d.get("blocks"), "duration_min": d.get("duration_min"),
        } for k, d in sorted(defs.items(), key=lambda kv: (kv[1]["type"], kv[1]["name"].lower()))]
        out["catalog_size"] = len(game.catalog())
    if r is not None:
        is_hider = god or my_team == r.hider
        rv: dict = {
            "idx": r.idx, "hider": r.hider, "seekers": r.seekers, "state": r.state,
            "start_t": r.start_t, "hide_end_t": r.hide_end_t, "seek_start_t": r.seek_start_t,
            "endgame": r.endgame_t is not None, "endgame_t": r.endgame_t,
            "clock": round_clock(game, r, now), "cap_s": game.cap_seconds(),
            "commit_hash": r.commit["hash"] if r.commit else None,
            "paused": game._global_pause(r), "move_until": r.move_until,
        }
        if is_hider:
            rv["commit"] = r.commit
            rv["hider_pos"] = r.hider_pos
            rv["hider_spot"] = r.hider_spot
            rv["positions"] = r.positions
            rv["hands"] = {k: {"cards": [_card(game, c) for c in h.cards], "limit": h.limit,
                               "chalice_left": h.chalice_left, "deck_left": len(r.decks[k].draw),
                               "teams": [t for t, m in r.matchups.items() if m.hand_key == k],
                               "pending": [{"id": p["id"], "keep": p["keep"], "ask": p["ask"],
                                            "cards": [_card(game, c) for c in p["cards"]]} for p in h.pending],
                               "bonus_min": game._bonus_seconds(h) / 60}
                           for k, h in r.hands.items()}
            rv["asks"] = [_ask_view(game, r, a, True) for a in r.asks.values()]
            rv["curses"] = list(r.curses.values())
            rv["regions"] = {k: game.region(r, k) for k in r.carves}
        elif my_team in r.matchups:
            m = r.matchups[my_team]
            vis_teams = r.seekers if s["answer_visibility"] == "broadcast" else [my_team]
            rv["asks"] = [_ask_view(game, r, a, False) for a in r.asks.values() if a["team"] in vis_teams]
            rv["curses"] = [c for c in r.curses.values() if c["target"] == my_team]
            rv["regions"] = {m.carve_key: game.region(r, m.carve_key)}
            rv["my_carve_key"] = m.carve_key
            rv["positions"] = {t: p for t, p in r.positions.items() if t in vis_teams}
            rv["thermo_start"] = r.thermo.get(my_team)
            rv["banned"] = sorted(r.books[m.book_key]["banned"])
            rv["asked"] = r.books[m.book_key]["asked"]
            rv["lock_open"] = m.lock_key in r.locks
            rv["blocked"] = (game._blocked(r, my_team, "questions") or {}).get("name")
        else:
            rv["regions"] = {k: game.region(r, k) for k in r.carves}
            rv["asks"] = [_ask_view(game, r, a, False) for a in r.asks.values()]
            rv["positions"] = r.positions
            rv["curses"] = list(r.curses.values())
        rv["notes"] = r.notes.get(my_team, []) if my_team else []
        if r.state == "over" or game.phase == "finished":
            rv["commit"] = r.commit
            rv["hider_spot"] = r.hider_spot or r.hider_pos
        out["round"] = rv
        out["catalog"] = game.catalog()
    out["log"] = [e for e in game.log if _vis_ok(e["vis"], my_team, r, god)][-200:]
    return out
