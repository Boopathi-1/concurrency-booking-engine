import logging
from typing import Optional
import redis.asyncio as aioredis
from app.config import settings

logger = logging.getLogger(__name__)

redis_pool: Optional[aioredis.Redis] = None


async def get_redis() -> aioredis.Redis:
    """
    Returns an async Redis client.
    If Redis connection fails or USE_FAKE_REDIS is enabled, falls back
    to fakeredis.aioredis so tests and local dev run seamlessly without external servers.
    """
    global redis_pool
    if redis_pool is None:
        if settings.USE_FAKE_REDIS:
            try:
                import fakeredis.aioredis as fakeredis_aio
                redis_pool = fakeredis_aio.FakeRedis(decode_responses=True)
                logger.info("Using fakeredis (in-memory async mock) for Redis.")
                return redis_pool
            except Exception as e:
                logger.warning(f"Could not initialize fakeredis: {e}. Attempting real redis.")

        try:
            client = aioredis.from_url(
                settings.REDIS_URL,
                encoding="utf-8",
                decode_responses=True,
                socket_timeout=2.0,
                socket_connect_timeout=2.0,
            )
            # Ping test
            await client.ping()
            redis_pool = client
            logger.info("Connected successfully to Redis server at %s", settings.REDIS_URL)
        except Exception as exc:
            logger.warning(
                f"Redis server connection failed ({exc}). Falling back to in-memory FakeRedis."
            )
            import fakeredis.aioredis as fakeredis_aio
            redis_pool = fakeredis_aio.FakeRedis(decode_responses=True)
    return redis_pool


async def close_redis() -> None:
    global redis_pool
    if redis_pool is not None:
        try:
            await redis_pool.aclose()
        except Exception:
            pass
        redis_pool = None
