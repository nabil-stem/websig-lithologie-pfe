from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

JobState = Literal["queued", "running", "succeeded", "failed", "cancelled"]


class JobAccepted(BaseModel):
    job_id: str
    kind: str
    status_url: str


class JobStatus(BaseModel):
    job_id: str
    kind: str
    state: JobState
    progress: float = Field(ge=0.0, le=1.0)
    step: str = ""
    message: str = ""
    created_at: datetime
    result: dict[str, Any] | None = None
    error: str | None = None
