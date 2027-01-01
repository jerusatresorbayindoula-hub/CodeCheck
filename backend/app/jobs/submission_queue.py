from fastapi import BackgroundTasks
from redis import Redis
from redis.exceptions import RedisError
from rq import Queue, Retry

from app import config
from app.orchestrator import process_submission_pipeline


def enqueue_submission(submission_id: str, background_tasks: BackgroundTasks | None = None) -> str:
    if config.REDIS_URL:
        try:
            redis = Redis.from_url(config.REDIS_URL)
            redis.ping()
            queue = Queue("codecheck", connection=redis)
            queue.enqueue(
                process_submission_pipeline,
                submission_id,
                job_timeout="10m",
                retry=Retry(max=3, interval=[10, 30, 60]),
            )
            return "redis"
        except RedisError as exc:
            if config.is_production():
                raise RuntimeError("Redis indisponible en production.") from exc

    if config.is_production():
        raise RuntimeError("REDIS_URL doit être défini en production.")
    if background_tasks is None:
        raise RuntimeError("BackgroundTasks requis lorsque Redis est indisponible.")
    background_tasks.add_task(process_submission_pipeline, submission_id)
    return "background"
