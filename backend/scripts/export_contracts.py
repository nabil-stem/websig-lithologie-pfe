"""Regenerate the PFE 1 ↔ PFE 2 contract files from the Pydantic models.

Usage (from backend/):  .venv/Scripts/python.exe scripts/export_contracts.py
CI fails (tests/unit/test_contracts.py) if docs/contracts/ is out of date.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.schemas.scene import SceneProduct

CONTRACTS = Path(__file__).resolve().parents[2] / "docs" / "contracts"


def scene_schema() -> dict:
    schema = SceneProduct.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    schema["$id"] = "websig-lithologie/scene_product.schema.json"
    schema["description"] = ("Manifest written by PFE 1 next to each prepared scene "
                             "(data/interim/<scene_id>/manifest.json), read by PFE 2.")
    return schema


def render() -> dict[str, str]:
    text = json.dumps(scene_schema(), indent=2, ensure_ascii=False) + "\n"
    return {"scene_product.schema.json": text}


if __name__ == "__main__":
    CONTRACTS.mkdir(parents=True, exist_ok=True)
    for name, text in render().items():
        (CONTRACTS / name).write_text(text, encoding="utf-8")
        print("written", CONTRACTS / name)
