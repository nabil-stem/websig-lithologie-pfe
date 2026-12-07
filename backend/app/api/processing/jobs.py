"""PFE 2 — generic job endpoints shared by M3 and M4 tasks."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, status

from app.schemas.jobs import JobAccepted, JobCancellation, JobStatus, JobSummary
from app.services import jobs
from app.worker.tasks.system import demo_task

router = APIRouter(prefix="/api/processing", tags=["processing · jobs"])


@router.post("/demo", status_code=status.HTTP_202_ACCEPTED, response_model=JobAccepted)
def start_demo(seconds: float = Query(3.0, ge=0, le=60), steps: int = Query(10, ge=1, le=100)):
    """Tâche factice avec progression — vérifie la chaîne API → Redis → worker → interface."""
    job_id = jobs.submit(demo_task, "demo", {"seconds": seconds, "steps": steps})
    return JobAccepted(job_id=job_id, kind="demo", status_url=f"/api/processing/jobs/{job_id}")


@router.get("/jobs", response_model=list[JobSummary])
def list_jobs(include_demo: bool = False):
    return jobs.activity(include_demo=include_demo)


@router.delete("/jobs", status_code=status.HTTP_202_ACCEPTED, response_model=JobCancellation)
def cancel_all_jobs():
    return JobCancellation(requested=jobs.cancel_all())


@router.get("/jobs/{job_id}", response_model=JobStatus)
def get_job(job_id: str):
    try:
        st = jobs.status(job_id)
    except ValueError:
        st = None
    if st is None:
        raise HTTPException(status_code=404, detail="Tâche introuvable")
    return st


@router.delete("/jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def cancel_job(job_id: str):
    try:
        found = jobs.cancel(job_id)
    except ValueError:
        found = False
    if not found:
        raise HTTPException(status_code=404, detail="Tâche introuvable")
