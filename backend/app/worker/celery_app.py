"""Celery application shared by the API (to submit) and the workers (to execute).

Dev on Windows:  celery -A app.worker.celery_app worker --pool=solo -l info
Docker (Linux):  celery -A app.worker.celery_app worker -l info --concurrency=2
"""

from __future__ import annotations

from celery import Celery
from celery.signals import task_postrun

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "websig",
    broker=settings.broker_url,
    backend=settings.result_backend,
    include=["app.worker.tasks.system", "app.worker.tasks.m1_tasks", "app.worker.tasks.m3_tasks",
             "app.worker.tasks.m4_tasks", "app.worker.tasks.m5_tasks",
             "app.worker.tasks.report_tasks"],
)
celery_app.conf.update(
    task_track_started=True,
    task_always_eager=settings.celery_always_eager,
    task_store_eager_result=True,
    task_eager_propagates=False,
    result_extended=True,
    result_expires=7 * 24 * 3600,
    worker_prefetch_multiplier=1,  # heavy tasks: one at a time per process
    task_acks_late=True,
    broker_connection_retry_on_startup=True,
    # Production: long raster jobs must not be redelivered while running (Redis visibility timeout),
    # runaway jobs are stopped, workers recycle to release native (GDAL/NumPy) memory.
    broker_transport_options={"visibility_timeout": settings.task_hard_time_limit_s + 600},
    task_soft_time_limit=settings.task_soft_time_limit_s,
    task_time_limit=settings.task_hard_time_limit_s,
    worker_max_tasks_per_child=20,
    beat_schedule={
        "cleanup-old-jobs": {"task": "system.cleanup_jobs", "schedule": 6 * 3600.0},
    },
)

# Alias so `celery -A app.worker.celery_app` finds the app.
app = celery_app


@task_postrun.connect
def record_outcome(task_id, state, retval, **kwargs):
    if task_id and task_id.isalnum() and state in {"SUCCESS", "FAILURE"}:
        from app.services.jobs import finish

        finish(task_id, state, retval)
