"""Retention cleanup deletes old finished jobs and never touches recent ones."""

import json
import uuid
from datetime import UTC, datetime, timedelta


def _job(jobs_dir, age_days):
    job_id = uuid.uuid4().hex
    folder = jobs_dir / job_id
    folder.mkdir()
    created = (datetime.now(UTC) - timedelta(days=age_days)).isoformat()
    (folder / "job.json").write_text(json.dumps({"job_id": job_id, "kind": "demo", "params": {},
                                                 "created_at": created}))
    (folder / "fused_cube.tif").write_bytes(b"x" * 10)
    return folder


def test_cleanup_removes_only_expired_jobs(data_dir):
    from app.worker.tasks.system import cleanup_jobs

    old, recent = _job(data_dir / "jobs", 45), _job(data_dir / "jobs", 2)
    out = cleanup_jobs(retention_days=30)
    assert old.name in out["removed"] and not old.exists()
    assert recent.exists() and recent.name not in out["removed"]
