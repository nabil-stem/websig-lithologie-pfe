"""Job registry on disk + Celery state mapping.

Each job owns `data/jobs/<job_id>/` with `job.json` (kind, params, created_at). The folder
is the source of truth for "does this job exist" — Celery reports unknown ids as PENDING.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from celery import Task

from app.core.config import get_settings
from app.schemas.jobs import AcquisitionRetry, JobState, JobStatus, JobSummary
from app.services import worker_activity
from app.worker.celery_app import celery_app

log = logging.getLogger(__name__)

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
    record = {"job_id": job_id, "kind": kind, "params": params, "tracked": True,
              "created_at": datetime.now(UTC).isoformat()}
    _write_record(folder, record)
    try:
        task.apply_async(kwargs={**params}, task_id=job_id)
    except Exception:
        finish(job_id, "FAILURE", "Impossible de mettre la tâche en file.")
        raise
    return job_id


def _write_record(folder: Path, record: dict) -> None:
    temp = folder / f".{uuid.uuid4().hex}.tmp"
    temp.write_text(json.dumps(record, ensure_ascii=False), "utf-8")
    temp.replace(folder / "job.json")


def read_record(job_id: str) -> dict[str, Any] | None:
    try:
        return json.loads((job_dir(job_id) / "job.json").read_text("utf-8"))
    except FileNotFoundError:
        return None


def finish(job_id: str, state: str, value: Any) -> None:
    """Keep the terminal outcome with the job when Redis eventually expires its result."""
    record = read_record(job_id)
    if record is not None:
        record["outcome"] = {"status": state, "result": str(value) if state == "FAILURE" else value}
        _write_record(job_dir(job_id), record)


def cancellation_requested(job_id: str) -> bool:
    return (job_dir(job_id) / "CANCELLED").exists()


def interrupted(job_id: str) -> bool:
    return (job_dir(job_id) / ".interrupted").exists()


def _reconcile(job_id: str, meta: dict) -> dict:
    if meta["status"] not in {"STARTED", "PROGRESS"} or not worker_activity.is_interrupted(job_id):
        return meta
    latest = celery_app.backend.get_task_meta(job_id, cache=False)
    if latest != meta:
        return latest
    try:
        (job_dir(job_id) / ".interrupted").touch()
    except FileNotFoundError:
        pass  # concurrent retention cleanup
    return latest


def _status(record: dict) -> JobStatus:
    job_id = record["job_id"]
    meta = record.get("outcome") or celery_app.backend.get_task_meta(job_id)
    if not interrupted(job_id):
        meta = _reconcile(job_id, meta)
    state: JobState = _STATE_MAP.get(meta["status"], "queued")
    info = meta.get("result")
    cancelled = cancellation_requested(job_id)
    lost = state in {"queued", "running"} and interrupted(job_id)
    if cancelled and (state == "queued" or meta["status"] == "RETRY" or lost):
        state = "cancelled"
    elif lost:
        state = "failed"
    progress, step, message, result, error = 0.0, "", "", None, None
    if state == "running":
        if isinstance(info, AcquisitionRetry):
            progress, step, message = info.progress, "acquisition_retry", info.message
        elif isinstance(info, dict):
            progress = float(info.get("progress", 0.0))
            step, message = info.get("step", ""), info.get("message", "")
        if cancelled:
            message = f"Annulation demandée · {message or 'Traitement en cours'}"
    elif state == "succeeded":
        progress, step = 1.0, "terminé"
        result = info if isinstance(info, dict) else {"value": info}
    elif state == "failed":
        if lost:
            error, step = "Le traitement a été interrompu sur le serveur.", "interrompu"
        else:
            error, step = str(info) if info else "Erreur inconnue", "échec"
    return JobStatus(job_id=job_id, kind=record["kind"], state=state, progress=progress,
                     step=step, message=message, created_at=record["created_at"],
                     cancel_requested=cancelled and state == "running", result=result, error=error)


def status(job_id: str) -> JobStatus | None:
    record = read_record(job_id)
    return _status(record) if record is not None else None


@lru_cache(maxsize=2048)
def _activity_record(path: Path, modified_ns: int) -> dict:
    # The atomic record replacement invalidates this cache via its modification time.
    # Keep seeds, notes and generated report contents out of the polling hot path.
    record = json.loads(path.read_text("utf-8"))
    summary = {key: record[key] for key in ("job_id", "kind", "created_at")}
    summary["tracked"] = record.get("tracked", False)
    if "outcome" in record:
        summary["outcome"] = {"status": record["outcome"]["status"]}
    return summary


def activity(*, include_demo: bool = False) -> list[JobSummary]:
    """All running and queued jobs, followed by the ten most recently submitted final jobs."""
    active, recent = [], []
    legacy_cutoff = datetime.now(UTC) - timedelta(seconds=celery_app.conf.result_expires)
    for path in get_settings().jobs_dir.glob("*/job.json"):
        job_id = path.parent.name
        if not job_id.isalnum():
            continue
        try:
            record = _activity_record(path, path.stat().st_mtime_ns)
        except (FileNotFoundError, KeyError, json.JSONDecodeError):
            continue  # concurrent cleanup or incomplete legacy record
        if record["kind"] == "demo" and not include_demo:
            continue
        st = _status(record)
        if st.state == "queued" and not record.get("tracked") and st.created_at < legacy_cutoff:
            continue  # old Redis-only results become indistinguishable from PENDING on expiry
        (active if st.state in {"running", "queued"} else recent).append(st)
    active.sort(key=lambda st: (st.state == "running", st.created_at), reverse=True)
    recent.sort(key=lambda st: st.created_at, reverse=True)
    return [JobSummary.model_validate(st, from_attributes=True) for st in active + recent[:10]]


def cancel(job_id: str) -> bool:
    job = status(job_id)
    if job is None:
        return False
    _request_cancellations([job_id] if _can_cancel(job) else [])
    return True


def cancel_all() -> int:
    return _request_cancellations([
        job.job_id for job in activity(include_demo=True) if _can_cancel(job)
    ])


def _can_cancel(job: JobSummary) -> bool:
    return job.state in {"queued", "running"} and not job.cancel_requested


def _request_cancellations(job_ids: list[str]) -> int:
    requested = []
    for job_id in job_ids:
        try:
            (job_dir(job_id) / "CANCELLED").touch(exist_ok=False)
        except (FileExistsError, FileNotFoundError):
            continue
        requested.append(job_id)
    if requested:
        try:
            celery_app.control.revoke(requested, terminate=False)
        except Exception:
            # Workers also consult the persistent marker before work and at checkpoints.
            log.exception("Could not broadcast revocation for %d jobs", len(requested))
    return len(requested)
