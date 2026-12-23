import json
import logging
import os
from functools import lru_cache
from uuid import uuid4

from redis import Redis, RedisError

logger = logging.getLogger(__name__)
PREFIX = "civicassist:dashboard:v1"
TTL = 30


@lru_cache
def redis_client():
    return Redis.from_url(
        os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        socket_connect_timeout=1,
        socket_timeout=1,
    )


def cached_dashboard(group, scope, load):
    if not TTL:
        return load()
    try:
        store = redis_client()
        # A slow read may finish after invalidation. Its old generation stays unreachable.
        namespace = f"{PREFIX}:{group}"
        token = uuid4().hex.encode()
        generation = store.set(namespace, token, nx=True, get=True, ex=TTL * 2)
        key = f"{namespace}:{(generation or token).decode()}:{scope}"
        cached = store.get(key)
        if cached is not None:
            data = json.loads(cached)
            if isinstance(data, dict):
                return data
    except (RedisError, ValueError):
        logger.warning("Dashboard cache read failed")
        return load()

    result = load()
    try:
        store.set(key, json.dumps(result), ex=TTL)
    except RedisError:
        logger.warning("Dashboard cache write failed")
    return result


def invalidate_dashboard(owner_id=None):
    if not TTL:
        return
    keys = [f"{PREFIX}:staff"]
    if owner_id:
        keys.append(f"{PREFIX}:{owner_id}")
    try:
        redis_client().delete(*keys)
    except (RedisError, ValueError):
        logger.warning("Dashboard invalidation failed; entries will expire")
