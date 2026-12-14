from celery import Celery

from app.core.config import get_settings


class QueueUnavailable(RuntimeError):
    pass


def create_celery_app() -> Celery:
    settings = get_settings()
    if not settings.redis_url:
        raise QueueUnavailable("Redis is not configured.")
    app = Celery(
        "articog",
        broker=settings.redis_url,
        include=["app.services.jobs.tasks"],
    )
    app.conf.update(
        task_acks_late=True,
        task_reject_on_worker_lost=True,
        worker_prefetch_multiplier=1,
        task_track_started=True,
        result_expires=3600,
        beat_schedule={
            "purge-expired-project-assets-daily": {
                "task": "articog.retention.cleanup_expired_assets",
                "schedule": 60 * 60 * 24,
            },
        },
    )
    return app


def enqueue_review(job_id: str) -> str:
    app = create_celery_app()
    result = app.send_task("articog.process_review", args=[job_id])
    return str(result.id)


def cancel_review(task_id: str) -> None:
    app = create_celery_app()
    app.control.revoke(task_id, terminate=False)
