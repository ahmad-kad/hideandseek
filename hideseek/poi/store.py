"""Place layers added with the card maker live beside the map, in maps/<map_id>.layers.json.

The base snapshot stays untouched; layers are merged in when the map loads, so the frozen map
plus its layers file is still the single authority for answers. A game pins the map when it
starts, so adding or refreshing a layer never changes a game in progress.
"""
from __future__ import annotations

import copy
import hashlib
import json
import threading
from pathlib import Path

_LOCK = threading.Lock()


def _maps_dir() -> Path:
    from ..geo import MAPS_DIR
    return MAPS_DIR


def overlay_path(map_id: str) -> Path:
    return _maps_dir() / f"{map_id}.layers.json"


def load_overlay(map_id: str) -> dict:
    f = overlay_path(map_id)
    return json.loads(f.read_text()) if f.exists() else {"layers": {}}


def merge_overlay(raw: dict) -> dict:
    ov = load_overlay(raw["id"])
    if not ov["layers"]:
        return raw
    raw = dict(raw)
    raw["pois"] = dict(raw.get("pois") or {})
    raw["poi_meta"] = dict(raw.get("poi_meta") or {})
    for key, layer in ov["layers"].items():
        raw["pois"][key] = layer["features"]
        raw["poi_meta"][key] = {k: v for k, v in layer.items() if k != "features"} | {"custom": True}
    return raw


def layer_hash(layer: dict) -> str:
    body = json.dumps([(f["name"], round(f["lon"], 6), round(f["lat"], 6), bool(f.get("geom"))) for f in layer["features"]])
    return hashlib.sha256(body.encode()).hexdigest()[:12]


def _write_overlay(map_id: str, ov: dict) -> None:
    """Replace the overlay in one step, so a crash cannot leave a truncated layers file."""
    path = overlay_path(map_id)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(ov, separators=(",", ":")))
    tmp.replace(path)


def save_layer(map_id: str, layer: dict) -> None:
    from ..geo import reload_map
    with _LOCK:
        ov = load_overlay(map_id)
        layer = copy.deepcopy(layer)
        layer["hash"] = layer_hash(layer)
        ov["layers"][layer["key"]] = layer
        _write_overlay(map_id, ov)
    reload_map(map_id)


def delete_layer(map_id: str, key: str) -> bool:
    from ..geo import reload_map
    with _LOCK:
        ov = load_overlay(map_id)
        if ov["layers"].pop(key, None) is None:
            return False
        _write_overlay(map_id, ov)
    reload_map(map_id)
    return True


def update_layer(map_id: str, key: str, changes: dict) -> dict:
    """Change a layer's question setup or wording (not its places)."""
    from ..geo import reload_map
    allowed = {"questions", "label", "singular", "plural", "quality"}
    with _LOCK:
        ov = load_overlay(map_id)
        layer = ov["layers"].get(key)
        if layer is None:
            raise KeyError(key)
        for k, v in changes.items():
            if k in allowed:
                layer[k] = v
        _write_overlay(map_id, ov)
    reload_map(map_id)
    return layer
