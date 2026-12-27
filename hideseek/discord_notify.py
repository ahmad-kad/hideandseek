"""Discord as the communication layer, v0.1: webhooks.

Each lobby can set webhook URLs: "announce" for public events, and one per
team id ("red", "blue", ...) for that team's private feed. Public lines go to
announce; team-visible lines go to each team's webhook. Lines are batched
(Discord allows ~5 webhook posts per 2 s per webhook).
"""
from __future__ import annotations

import asyncio
import logging

import httpx

log = logging.getLogger("hideseek.discord")

MAX_RETRY_WAIT_S = 30
KIND_EMOJI = {
    "phase": "🚉", "question": "❓", "answer": "📨", "curse": "🕯️", "found": "📍",
    "endgame": "🧭", "round_end": "🏁", "game_end": "🏆", "overdue": "⏰", "cap": "⌛",
    "commit": "🔒", "warn": "⚠️", "info": "🗺️",
}


def _color(hex_str: str) -> int:
    return int(hex_str.lstrip("#"), 16)


class Notifier:
    def __init__(self):
        self.sent_upto: dict[str, int] = {}
        self.client = httpx.AsyncClient(timeout=10)

    def targets(self, game, entry) -> list[tuple[str, str]]:
        hooks = game.settings.get("webhooks") or {}
        out = []
        if entry["vis"] == "all":
            if hooks.get("announce"):
                out.append(("announce", hooks["announce"]))
        else:
            for team in entry["vis"]:
                if hooks.get(team):
                    out.append((team, hooks[team]))
        return out

    async def _post(self, url: str, body: dict) -> None:
        res = await self.client.post(url, json=body)
        if res.status_code == 429:                  # too fast: Discord says how long to wait
            await asyncio.sleep(min(float(res.headers.get("retry-after", 1)), MAX_RETRY_WAIT_S))
            res = await self.client.post(url, json=body)
        res.raise_for_status()

    async def flush(self, lobby_id: str, game) -> None:
        start = self.sent_upto.get(lobby_id, 0)
        new = game.log[start:]
        self.sent_upto[lobby_id] = len(game.log)
        if not new:
            return
        batches: dict[tuple[str, str], list[dict]] = {}
        for e in new:
            for key in self.targets(game, e):
                batches.setdefault(key, []).append(e)
        for (who, url), entries in batches.items():
            color = _color(game.teams[who]["color"]) if who in game.teams else 0x1C2A4A
            embeds = []
            for chunk_start in range(0, len(entries), 10):
                chunk = entries[chunk_start: chunk_start + 10]
                desc = "\n".join(f"{KIND_EMOJI.get(e['kind'], '•')} {e['text']}" for e in chunk)[:4000]
                embeds.append({"description": desc, "color": color,
                               "footer": {"text": f"{game.name} · {game.code}"}})
            for i in range(0, len(embeds), 10):
                try:
                    await self._post(url, {"username": "Hide X Hunt", "embeds": embeds[i:i + 10]})
                except Exception as exc:  # noqa: BLE001 - never let Discord break the game
                    log.warning("webhook post failed: %s", type(exc).__name__)      # the message would name the secret URL
                await asyncio.sleep(0.4)
