"""Lookup of prepared scenes (PFE 1 → PFE 2 hand-off) by id."""

from __future__ import annotations

import json
import re

from app.core.config import get_settings
from app.schemas.scene import SceneProduct

_ID = re.compile(r"^[A-Za-z0-9_.\-]+$")


class SceneNotFound(LookupError):
    pass


def load_scene(scene_id: str) -> SceneProduct:
    if not _ID.match(scene_id) or scene_id in {".", ".."}:
        raise SceneNotFound(scene_id)
    path = get_settings().interim_dir / scene_id / "manifest.json"
    if not path.exists():
        raise SceneNotFound(scene_id)
    return SceneProduct.model_validate(json.loads(path.read_text("utf-8")))
