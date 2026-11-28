from functools import lru_cache

from celery import Celery

from .config import Settings
from .runtime import Runtime

settings = Settings()
celery_app = Celery("traffic_audit", broker=settings.redis_url)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": max(3600, settings.lease_seconds * 2)},
    beat_schedule={"dispatch-outbox": {"task": "audit.dispatch", "schedule": 5.0}},
    task_ignore_result=True,
)


@lru_cache
def worker_runtime():
    return Runtime(settings)


@celery_app.task(name="audit.dispatch")
def dispatch():
    # Database rows are the durable outbox. A broker outage cannot lose an accepted job.
    for job_id in worker_runtime().jobs.candidates():
        execute.delay(job_id)


@celery_app.task(name="audit.execute")
def execute(job_id):
    worker_runtime().jobs.run_once(job_id)
