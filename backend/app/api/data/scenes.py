"""PFE 1 territory — STUB kept by PFE 2 until the ingestion routes land.

Lists the prepared scenes whose manifest follows `SceneProduct`. PFE 1 will replace this
module; PFE 2 code must only depend on the response shape, not on this implementation.
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter
from pydantic import ValidationError

from app.core.config import get_settings
from app.schemas.scene import SceneProduct

router = APIRouter(prefix="/api/data", tags=["data (PFE 1 — stub)"])
log = logging.getLogger(__name__)


@router.get("/scenes", response_model=list[SceneProduct])
def list_scenes():
    """Scènes préparées disponibles (lecture des `data/interim/*/manifest.json`)."""
    scenes: list[SceneProduct] = []
    for manifest in sorted(get_settings().interim_dir.glob("*/manifest.json")):
        try:
            scenes.append(SceneProduct.model_validate(json.loads(manifest.read_text("utf-8"))))
        except (ValidationError, json.JSONDecodeError) as exc:
            log.warning("Manifest ignoré %s : %s", manifest, exc)
    return scenes
