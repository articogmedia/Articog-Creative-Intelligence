from celery import Celery

from app.db.models import ReviewJob
from app.db.session import SessionLocal
from app.services.jobs.queue import create_celery_app

celery_app: Celery = create_celery_app()


@celery_app.task(name="articog.process_review", max_retries=0)
def process_review_job(job_id: str) -> None:
    session = SessionLocal()
    try:
        job = session.get(ReviewJob, job_id)
        if job is None or job.status == "cancelled":
            return
        job.status = "failed"
        job.stage = "processor_unavailable"
        job.error_code = "REVIEW_PROCESSOR_NOT_CONFIGURED"
        job.progress = 0
        session.commit()
        raise RuntimeError("Review pipeline is not configured; no findings were generated.")
    finally:
        session.close()
