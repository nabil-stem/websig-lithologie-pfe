"""PFE 1 / M1 acquisition: EMIT search (CMR), Sentinel-2 search and windowed reads (STAC),
resilient downloads and pair recommendation. Pure library: no FastAPI / Celery / app imports."""

from .cmr_emit import EmitGranule, search_emit
from .download import DEFAULT_AUTH_HOSTS, DownloadError, download_file
from .pairs import ScenePair, recommend_pairs
from .stac_s2 import S2Item, dn_offset, read_s2_window, search_s2

__all__ = [
    "DEFAULT_AUTH_HOSTS", "DownloadError", "EmitGranule", "S2Item", "ScenePair", "dn_offset",
    "download_file", "read_s2_window", "recommend_pairs", "search_emit", "search_s2",
]
