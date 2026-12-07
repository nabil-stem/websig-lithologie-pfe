"""Infrastructure tasks: prove the API → Redis → worker → UI progress loop end to end."""

from __future__ import annotations

import json
import shutil
import time
from datetime import UTC, datetime, timedelta

from celery.result import AsyncResult

from app.core.config import get_settings
from app.worker.celery_app import celery_app
from app.worker.tasks.progress import celery_progress


@celery_app.task(bind=True, name="system.demo")
def demo_task(self, seconds: float = 3.0, steps: int = 10) -> dict:
    """Fake long computation that reports progress; used by the UI smoke test."""
    report = celery_progress(self)
    steps = max(1, int(steps))
    for i in range(steps):
        report(i / steps, "calcul", f"Étape {i + 1}/{steps}")
        time.sleep(max(0.0, seconds) / steps)
    report(1.0, "terminé", "Tâche de démonstration terminée")
    return {"message": "Tâche de démonstration terminée", "steps": steps}


@celery_app.task(name="system.cleanup_jobs")
def cleanup_jobs(retention_days: int | None = None) -> dict:
    """Delete finished job folders older than the retention period (never a running job)."""
    settings = get_settings()
    days = settings.job_retention_days if retention_days is None else retention_days
    limit = datetime.now(UTC) - timedelta(days=days)
    removed, kept = [], 0
    for folder in sorted(settings.jobs_dir.glob("*")):
        record = folder / "job.json"
        if not folder.is_dir() or not record.exists():
            continue
        try:
            created = datetime.fromisoformat(json.loads(record.read_text("utf-8"))["created_at"])
        except (ValueError, KeyError, json.JSONDecodeError):
            continue
        state = AsyncResult(folder.name, app=celery_app).state
        if created < limit and state not in {"STARTED", "PROGRESS", "RETRY"}:
            shutil.rmtree(folder, ignore_errors=True)
            removed.append(folder.name)
        else:
            kept += 1
    return {"removed": removed, "kept": kept, "retention_days": days}
