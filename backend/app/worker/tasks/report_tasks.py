"""Report task: segmentation job → HTML report + ZIP dossier (figures, CSV, GIS layers)."""

from __future__ import annotations

from app.services.jobs import job_dir
from app.services.report_builder import build_report
from app.worker.celery_app import celery_app
from app.worker.tasks.progress import celery_progress


@celery_app.task(bind=True, name="m4.report")
def report_task(self, segmentation_job_id: str, title: str, author: str = "",
                organisation: str = "", notes: str = "") -> dict:
    return build_report(segmentation_job_id, title=title, author=author,
                        organisation=organisation, notes=notes,
                        out_dir=job_dir(self.request.id), progress=celery_progress(self))
