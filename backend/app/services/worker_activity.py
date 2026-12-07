"""Reconcile retained Celery progress with workers' active requests."""

from __future__ import annotations

import logging
from threading import Lock
from time import monotonic

from app.worker.celery_app import celery_app

log = logging.getLogger(__name__)
_POLL_INTERVAL = 5.0
_ABSENCE_GRACE = 15.0
_lock = Lock()
_checked_at = float("-inf")
_active: set[str] = set()
_responding = False
_missing_since: dict[str, float] = {}


def is_interrupted(job_id: str) -> bool:
    """Require repeated healthy inspections before declaring a job absent."""
    if celery_app.conf.task_always_eager:
        return False

    global _checked_at, _active, _responding
    with _lock:
        now = monotonic()
        if now - _checked_at >= _POLL_INTERVAL:
            # The workers' main processes answer even during long raster stages in prefork.
            try:
                replies = celery_app.control.inspect(timeout=0.5).active(safe=True) or {}
            except Exception:
                log.debug("Could not inspect active jobs", exc_info=True)
                replies = {}
            if not replies or now - _checked_at > _ABSENCE_GRACE:
                _missing_since.clear()
            _checked_at = now
            _responding = bool(replies)
            _active = {task["id"] for tasks in replies.values() for task in tasks}
            for active_id in _active:
                _missing_since.pop(active_id, None)

        if not _responding or job_id in _active:
            return False
        since = _missing_since.setdefault(job_id, now)
        if _checked_at - since < _ABSENCE_GRACE:
            return False
        _missing_since.pop(job_id, None)
        return True
