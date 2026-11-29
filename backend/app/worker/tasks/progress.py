"""Bridge between geocore progress callbacks and Celery task state."""

from __future__ import annotations

from collections.abc import Callable

from celery import Task

ProgressCallback = Callable[[float, str, str], None]


def celery_progress(task: Task) -> ProgressCallback:
    """Return `report(progress, step, message)` that publishes a PROGRESS state.

    geocore functions accept such a callback and never import Celery themselves.
    """

    def report(progress: float, step: str, message: str = "") -> None:
        task.update_state(
            state="PROGRESS",
            meta={
                "progress": max(0.0, min(1.0, float(progress))),
                "step": step,
                "message": message,
            },
        )

    return report
