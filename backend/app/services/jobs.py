"""Job registry on disk + Celery state mapping.

Each job owns `data/jobs/<job_id>/` with `job.json` (kind, params, created_at). The folder
is the source of truth for "does this job exist" — Celery reports unknown ids as PENDING.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from celery import Task
from celery.result import AsyncResult

from app.core.config import get_settings
from app.schemas.jobs import JobState, JobStatus
from app.worker.celery_app import celery_app

_STATE_MAP: dict[str, JobState] = {
    "PENDING": "queued",
    "RECEIVED": "queued",
    "STARTED": "running",
    "PROGRESS": "running",
    "RETRY": "running",
    "SUCCESS": "succeeded",
    "FAILURE": "failed",
    "REVOKED": "cancelled",
}


def job_dir(job_id: str) -> Path:
    if not job_id.isalnum():  # uuid hex only — blocks path traversal
        raise ValueError("invalid job id")
    return get_settings().jobs_dir / job_id


def submit(task: Task, kind: str, params: dict[str, Any]) -> str:
    job_id = uuid.uuid4().hex
    folder = job_dir(job_id)
    folder.mkdir(parents=True, exist_ok=False)
    record = {"job_id": job_id, "kind": kind, "params": params,
              "created_at": datetime.now(UTC).isoformat()}
    (folder / "job.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), "utf-8")
    task.apply_async(kwargs={**params}, task_id=job_id)
    return job_id


def read_record(job_id: str) -> dict[str, Any] | None:
    path = job_dir(job_id) / "job.json"
    if not path.exists():
        return None
    return json.loads(path.read_text("utf-8"))


def status(job_id: str) -> JobStatus | None:
    record = read_record(job_id)
    if record is None:
        return None
    if (job_dir(job_id) / "CANCELLED").exists():
        state: JobState = "cancelled"
        res = None
    else:
        res = AsyncResult(job_id, app=celery_app)
        state = _STATE_MAP.get(res.state, "queued")
    progress, step, message, result, error = 0.0, "", "", None, None
    if res is not None:
        info = res.info
        if state == "running" and isinstance(info, dict):
            progress = float(info.get("progress", 0.0))
            step, message = info.get("step", ""), info.get("message", "")
        elif state == "succeeded":
            progress, step = 1.0, "terminé"
            result = res.result if isinstance(res.result, dict) else {"value": res.result}
        elif state == "failed":
            error = str(info) if info else "Erreur inconnue"
            step = "échec"
    return JobStatus(job_id=job_id, kind=record["kind"], state=state, progress=progress,
                     step=step, message=message, created_at=record["created_at"],
                     result=result, error=error)


def cancel(job_id: str) -> bool:
    if read_record(job_id) is None:
        return False
    celery_app.control.revoke(job_id, terminate=False)
    (job_dir(job_id) / "CANCELLED").touch()
    return True
