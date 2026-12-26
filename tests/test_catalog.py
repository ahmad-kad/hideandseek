"""Question catalog rules that don't need a real map."""
from hideseek.data.questions import build_catalog


def _layers(custom_questions: dict | None) -> dict:
    layers = {"poi": {"library": 5}, "poi_meta": {}, "admin": [], "admin_meta": {}}
    if custom_questions is not None:
        layers["poi"]["cat_library"] = 6
        layers["poi_meta"]["cat_library"] = {"custom": True, "label": "Library", "singular": "library",
                                             "spec": {"type": "category", "preset": "library"},
                                             "questions": custom_questions}
    return layers


def _ids(cat):
    return sorted(q["id"] for q in cat if "library" in q["id"])


def test_builtin_layer_alone_gives_all_its_questions():
    assert _ids(build_catalog("medium", "us", _layers(None))) == \
        ["matching.library", "measuring.library", "tentacles.library"]


def test_card_maker_category_replaces_the_builtin_questions_it_asks():
    cat = build_catalog("medium", "us", _layers({"matching": True, "measuring": True}))
    # tentacles stays built-in because the card-maker layer doesn't ask it
    assert _ids(cat) == ["matching.cat_library", "measuring.cat_library", "tentacles.library"]


def test_excluding_the_card_maker_layer_brings_the_builtin_back():
    cat = build_catalog("medium", "us", _layers({"matching": True, "measuring": True}), custom_layers=[])
    assert _ids(cat) == ["matching.library", "measuring.library", "tentacles.library"]


def test_new_lobbies_default_to_medium_through_the_log(tmp_path):
    from hideseek import hub as hub_mod
    from hideseek.store import Store

    hub = hub_mod.Hub(Store(str(tmp_path / "t.db")))
    lobby, _, _ = hub.create("t", "Host", sandbox=False)
    assert lobby.game.settings["size"] == hub_mod.NEW_LOBBY_SIZE == "medium"
    logged = [cmd for _, _, _, cmd in hub.store.commands(lobby.game.id)]
    assert any(c.get("settings", {}).get("size") == "medium" for c in logged)
