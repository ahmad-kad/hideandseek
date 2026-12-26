"""Every ready-made game opens, keeps its settings, and can be played."""
import pytest
from fastapi.testclient import TestClient

import hideseek.server as srv
from hideseek import access
from hideseek.engine import GameError
from hideseek.game_configs import CONFIGS

from .test_engine import new_game


@pytest.mark.parametrize("config", CONFIGS)
def test_config_opens_and_starts(config):
    access._hits.clear()
    client = TestClient(srv.app)
    assert config in {c["id"] for c in client.get("/api/configs").json()}
    seat = client.post("/api/lobbies", json={"host_name": "Ana", "sandbox": True, "config": config}).json()
    lobby = srv.hub.find(seat["lobby"])
    g = lobby.game
    wanted = CONFIGS[config]["settings"]
    assert {k: g.settings[k] for k in wanted} == wanted
    assert bool(g.settings["play_bounds"]) == (wanted["map_id"] == "san_jose")
    lobby.execute(g.host_id, {"type": "add_bots"})
    lobby.execute(g.host_id, {"type": "join_team", "team": None})
    lobby.execute(g.host_id, {"type": "start"})
    assert g.phase == "playing"


def test_unknown_config_is_refused():
    res = TestClient(srv.app).post("/api/lobbies", json={"host_name": "Ana", "config": "nope"})
    assert res.status_code == 404


@pytest.mark.parametrize("patch", [{"cap_minutes": "soon"}, {"hand_limit": None}, {"hand_limit": -1}, {"planning_min": True},
                                   {"income_multiplier": float("nan")}, {"packs": "expansion_1"}, {"disabled_questions": [1]}])
def test_settings_that_would_break_a_running_game_are_refused(patch):
    g = new_game(bots=False)
    before = dict(g.settings)
    with pytest.raises(GameError):
        g.handle(g.host_id, {"type": "update_settings", "settings": patch}, 0)
    assert g.settings == before
