"""Celery application shared by the API (to submit) and the workers (to execute).

Dev on Windows:  celery -A app.worker.celery_app worker --pool=solo -l info
Docker (Linux):  celery -A app.worker.celery_app worker -l info --concurrency=2
"""

from __future__ import annotations

from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "websig",
    broker=settings.broker_url,
    backend=settings.result_backend,
    include=["app.worker.tasks.system", "app.worker.tasks.m3_tasks", "app.worker.tasks.m4_tasks"],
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
)

# Alias so `celery -A app.worker.celery_app` finds the app.
app = celery_app
