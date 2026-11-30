import json
from typing import Optional, Tuple
from fastapi import HTTPException, status
from app.redis_client import get_redis


class IdempotencyManager:
    """
    Guarantees that multiple identical booking requests from a client
    (due to network retries, double-clicks, or timeouts) do not create duplicate bookings.
    Uses Redis keys with atomic locking and response caching.
    """
    CACHE_TTL_SECONDS = 86400  # 24 hours

    @staticmethod
    async def check_key(idempotency_key: str) -> Tuple[bool, Optional[dict]]:
        """
        Returns (is_duplicate, cached_response).
        If currently being processed by another worker, raises 409.
        """
        redis = await get_redis()
        cache_key = f"idempotency:{idempotency_key}"
        val = await redis.get(cache_key)

        if val is None:
            # Try to acquire lock for this idempotency key
            acquired = await redis.set(
                f"idempotency_lock:{idempotency_key}", "locked", nx=True, ex=30
            )
            if not acquired:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="A request with this idempotency key is currently being processed. Please wait.",
                )
            return False, None

        # Key was already processed, return stored payload
        try:
            return True, json.loads(val)
        except Exception:
            return True, {"detail": "Already processed", "status": "cached"}

    @staticmethod
    async def save_response(idempotency_key: str, response_data: dict) -> None:
        """Saves the completed response into Redis for subsequent duplicate calls."""
        redis = await get_redis()
        cache_key = f"idempotency:{idempotency_key}"
        await redis.set(
            cache_key, json.dumps(response_data, default=str), ex=IdempotencyManager.CACHE_TTL_SECONDS
        )
        # Release in-flight lock
        await redis.delete(f"idempotency_lock:{idempotency_key}")

    @staticmethod
    async def release_lock(idempotency_key: str) -> None:
        """Releases the in-flight lock if transaction failed so the user can retry."""
        redis = await get_redis()
        await redis.delete(f"idempotency_lock:{idempotency_key}")
