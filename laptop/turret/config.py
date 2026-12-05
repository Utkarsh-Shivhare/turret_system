"""Loads config/config.yaml so no tunable lives in code."""
from pathlib import Path
from typing import Any, Dict, Optional

import yaml

DEFAULT_PATH = Path(__file__).resolve().parent.parent / "config" / "config.yaml"


def load_config(path: Optional[Path] = None) -> Dict[str, Any]:
    with open(path or DEFAULT_PATH, "r") as f:
        return yaml.safe_load(f)
