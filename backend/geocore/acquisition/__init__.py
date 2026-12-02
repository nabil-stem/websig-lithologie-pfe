"""PFE 1 / M1 acquisition: EMIT search (CMR), Sentinel-2 search and windowed reads (STAC),
resilient downloads, EMIT-first pair recommendation and cloud-free Sentinel-2 composites.
Pure library: no FastAPI / Celery / app imports."""

from .cmr_emit import EmitGranule, search_emit
from .composite import CompositeResult, composite_s2
from .download import DEFAULT_AUTH_HOSTS, DownloadError, download_file
from .pairs import ScenePair, recommend_pairs
from .stac_s2 import S2Item, dn_offset, read_s2_window, search_s2

__all__ = [
    "DEFAULT_AUTH_HOSTS", "CompositeResult", "DownloadError", "EmitGranule", "S2Item",
    "ScenePair", "composite_s2", "dn_offset", "download_file", "read_s2_window",
    "recommend_pairs", "search_emit", "search_s2",
]
