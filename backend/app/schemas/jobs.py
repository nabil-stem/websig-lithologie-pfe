from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

JobState = Literal["queued", "running", "succeeded", "failed", "cancelled"]


class AcquisitionRetry(Exception):
    """Serializable Celery retry detail displayed while waiting for the next attempt."""

    def __init__(self, progress: float, message: str):
        super().__init__(progress, message)
        self.progress = progress
        self.message = message

    def __str__(self) -> str:
        return self.message


class JobAccepted(BaseModel):
    job_id: str
    kind: str
    status_url: str


class JobSummary(BaseModel):
    job_id: str
    kind: str
    state: JobState
    progress: float = Field(ge=0.0, le=1.0)
    step: str = ""
    message: str = ""
    created_at: datetime
    cancel_requested: bool = False


class JobCancellation(BaseModel):
    requested: int


class JobStatus(JobSummary):
    result: dict[str, Any] | None = None
    error: str | None = None
