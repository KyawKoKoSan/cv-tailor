"""SAQ queue configuration shared by the API and worker."""

from __future__ import annotations

import os

from saq.queue.redis import RedisQueue


def redis_url() -> str:
    return os.environ.get("SAQ_REDIS_URL", "redis://localhost:6379/0")


def item_timeout_seconds() -> int:
    # A CV draft can make several model calls, and each call may take up to 90 seconds.
    return _positive_setting("BATCH_ITEM_TIMEOUT_SECONDS", 600, allow_zero=False)


def max_retries() -> int:
    return _positive_setting("BATCH_MAX_RETRIES", 2, allow_zero=True)


def worker_concurrency() -> int:
    return _positive_setting("BATCH_WORKER_CONCURRENCY", 3, allow_zero=False)


def create_queue() -> RedisQueue:
    return RedisQueue.from_url(redis_url())


def _positive_setting(name: str, default: int, *, allow_zero: bool) -> int:
    raw_value = os.environ.get(name)
    try:
        value = default if raw_value is None else int(raw_value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer.") from exc
    minimum = 0 if allow_zero else 1
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}.")
    return value
