"""Infrastructure tasks: prove the API → Redis → worker → UI progress loop end to end."""

from __future__ import annotations

import time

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
    return {"message": "Tâche de démonstration terminée", "steps": steps}
