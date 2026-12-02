"""FastAPI entry point. Run: uvicorn app.main:app --reload --app-dir backend"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.data import scenes
from app.api.processing import coregistration, segmentation, spectrum, unmixing
from app.api.processing import jobs as processing_jobs
from app.core.config import get_settings
from app.services.sites import load_sites
from app.worker.celery_app import celery_app

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    load_sites()   # a malformed site catalogue (WEBSIG_SITES_FILE) fails at startup
    yield


app = FastAPI(
    lifespan=lifespan,
    title=settings.app_name,
    version=settings.version,
    description=(
        "WebSIG de traitement géospatial et de segmentation lithologique. "
        "`/api/data/*` : PFE 1 (acquisition, préparation). "
        "`/api/processing/*` : PFE 2 (recalage, segmentation, hyperspectral direct, démélange)."
    ),
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(scenes.router)
app.include_router(processing_jobs.router)
app.include_router(coregistration.router)
app.include_router(spectrum.router)
app.include_router(segmentation.router)
app.include_router(unmixing.router)


@app.get("/api/health", tags=["system"])
def health():
    """État de l'API et de la file de tâches."""
    broker = settings.broker_url
    if broker.startswith("memory://"):
        queue = "memory"
    else:
        try:
            with celery_app.connection_for_write() as conn:
                conn.ensure_connection(max_retries=1, timeout=1)
            queue = "ok"
        except Exception:  # noqa: BLE001 — any broker failure means "unavailable"
            queue = "unavailable"
    return {"status": "ok", "version": settings.version, "queue": queue,
            "data_dir_exists": settings.data_dir.exists()}
