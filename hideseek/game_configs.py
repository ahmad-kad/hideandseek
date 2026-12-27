"""Ready-made games. Add one by editing data/game_configs.json; `settings` takes any key of
`rules.model.default_settings`, and every entry is checked by tests/test_game_configs.py."""
import json
from pathlib import Path

CONFIGS: dict[str, dict] = json.loads((Path(__file__).parent / "data" / "game_configs.json").read_text(encoding="utf-8"))
