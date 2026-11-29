"""The published PFE 1 ↔ PFE 2 contract must match the code, and real manifests must validate."""

import json
import sys
from pathlib import Path

import pytest

from app.schemas.scene import SceneProduct

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend" / "scripts"))
from export_contracts import CONTRACTS, render  # noqa: E402


def test_published_contract_is_up_to_date():
    for name, text in render().items():
        published = (CONTRACTS / name).read_text("utf-8").replace("\r\n", "\n")
        hint = "lancer scripts/export_contracts.py"
        assert published == text, f"docs/contracts/{name} obsolète : {hint}"


@pytest.mark.realdata
@pytest.mark.parametrize("manifest", sorted((ROOT / "data" / "interim").glob("*/manifest.json")))
def test_real_manifests_validate(manifest):
    SceneProduct.model_validate(json.loads(manifest.read_text("utf-8")))
