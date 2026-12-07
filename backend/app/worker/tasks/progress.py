"""Bridge between geocore progress callbacks and Celery task state."""

from __future__ import annotations

from collections.abc import Callable

from celery import Task
from celery.exceptions import Ignore

from app.services.jobs import cancellation_requested, finish, interrupted

ProgressCallback = Callable[[float, str, str], None]


def celery_progress(task: Task) -> ProgressCallback:
    """Return `report(progress, step, message)` that publishes a PROGRESS state.

    geocore functions accept such a callback and never import Celery themselves.
    """

    job_id = task.request.id

    def check_cancelled() -> None:
        if job_id and cancellation_requested(job_id):
            task.backend.mark_as_revoked(job_id, request=task.request)
            finish(job_id, "REVOKED", None)
            raise Ignore()
        if job_id and interrupted(job_id):
            raise Ignore()

    def report(progress: float, step: str, message: str = "") -> None:
        check_cancelled()
        task.update_state(
            state="PROGRESS",
            meta={
                "progress": max(0.0, min(1.0, float(progress))),
                "step": step,
                "message": message,
            },
        )

    check_cancelled()
    return report
