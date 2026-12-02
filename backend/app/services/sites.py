"""Study-site catalogue: built-in sites plus an optional operator file, validated at load time.

Sites are data, not code. ``app/resources/sites.json`` ships the validated sites; the file named
by ``WEBSIG_SITES_FILE`` (same format: ``{"<id>": {…}}``) is merged on top of it, so an operator
can add a region, replace a box or hide a site (``"<id>": null``) without changing the code.

Every entry is checked once, when the catalogue is first read: a malformed site fails loudly with
its file and id instead of producing a broken menu or an acquisition the API would later refuse.
"""

from __future__ import annotations

import datetime as dt
import json
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.core.config import get_settings
from app.schemas.acquisition import check_acquisition_bbox

BUILTIN_SITES_FILE = Path(__file__).resolve().parents[1] / "resources" / "sites.json"
# Same as AcquireRequest.label: the site id is the default acquisition label.
SITE_ID_PATTERN = r"^[a-z0-9][a-z0-9\-]{1,40}$"


class Site(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., pattern=SITE_ID_PATTERN)
    name: str = Field(..., min_length=1, max_length=80)
    basin: str = Field(..., min_length=1, max_length=80,
                       description="Groupe du menu (bassin, région)")
    bbox: tuple[float, float, float, float] = Field(..., description="[O, S, E, N] WGS 84")
    status: Literal["validated", "provisional"] = Field(
        "validated",
        description="« provisional » : emprise à confirmer avec l'encadrant ou la cliente")
    date: dt.date | None = Field(None, description="Date EMIT de référence pour ce site")
    geology: str | None = Field(None, max_length=400, description="Contexte lithologique attendu")
    note: str | None = Field(None, max_length=400)

    @field_validator("bbox")
    @classmethod
    def _bbox(cls, value):
        return check_acquisition_bbox(value)


class SiteCatalogError(ValueError):
    """The site catalogue (built-in or operator file) is malformed."""


def _read(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text("utf-8"))
    except FileNotFoundError as exc:
        raise SiteCatalogError(f"Fichier de sites introuvable : {path}") from exc
    except json.JSONDecodeError as exc:
        raise SiteCatalogError(f"{path} : JSON invalide ({exc})") from exc
    if not isinstance(raw, dict):
        raise SiteCatalogError(f"{path} : un objet {{identifiant: site}} est attendu")
    return raw


def _validate(path: Path, site_id: str, entry: object) -> Site:
    if not isinstance(entry, dict):
        raise SiteCatalogError(f"{path} : site « {site_id} » : un objet est attendu")
    try:
        return Site(id=site_id, **entry)
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'site'} : {e['msg']}"
                             for e in exc.errors())
        raise SiteCatalogError(f"{path} : site « {site_id} » invalide — {problems}") from exc


def read_catalog(builtin: Path = BUILTIN_SITES_FILE, extra: Path | None = None) -> dict[str, Site]:
    """Built-in sites, then ``extra`` on top: same id replaces, ``null`` removes, new id adds."""
    sites = {sid: _validate(builtin, sid, entry) for sid, entry in _read(builtin).items()}
    if extra is not None:
        for sid, entry in _read(extra).items():
            if entry is None:
                sites.pop(sid, None)
            else:
                sites[sid] = _validate(extra, sid, entry)
    return sites


@lru_cache
def load_sites() -> dict[str, dict]:
    """Validated catalogue as JSON-ready dicts (``id`` excluded: it is the key)."""
    catalog = read_catalog(extra=get_settings().sites_file)
    return {sid: site.model_dump(mode="json", exclude={"id"}, exclude_none=True)
            for sid, site in catalog.items()}
