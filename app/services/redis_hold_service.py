import logging
from typing import Optional, Tuple
from app.redis_client import get_redis
from app.config import settings

logger = logging.getLogger(__name__)


class RedisHoldService:
    """
    Manages high-performance distributed locks and temporary seat holds.
    Guarantees that while a user is entering credit card / payment details,
    no other user can steal or hold the same slot.
    """

    @staticmethod
    def _slot_hold_key(slot_id: int) -> str:
        return f"slot_hold:{slot_id}"

    @staticmethod
    def _slot_lock_key(slot_id: int) -> str:
        return f"slot_mutex:{slot_id}"

    @classmethod
    async def acquire_slot_mutex(
        cls, slot_id: int, timeout_seconds: int = settings.REDIS_LOCK_TIMEOUT_SECONDS
    ) -> bool:
        """
        Acquires a short-lived atomic distributed lock (mutex) on a specific slot
        to eliminate race conditions across multiple application server instances.
        """
        redis = await get_redis()
        lock_key = cls._slot_lock_key(slot_id)
        # SET key value NX EX timeout
        acquired = await redis.set(lock_key, "locked", nx=True, ex=timeout_seconds)
        return bool(acquired)

    @classmethod
    async def release_slot_mutex(cls, slot_id: int) -> None:
        """Releases the slot mutex."""
        redis = await get_redis()
        lock_key = cls._slot_lock_key(slot_id)
        await redis.delete(lock_key)

    @classmethod
    async def hold_slot(
        cls, slot_id: int, user_id: int, duration_seconds: int = settings.HOLD_DURATION_SECONDS
    ) -> bool:
        """
        Places a temporary hold on the slot for the specified user with automatic TTL expiration.
        Returns True if hold was successfully placed, False if already held by someone else.
        """
        redis = await get_redis()
        hold_key = cls._slot_hold_key(slot_id)
        held = await redis.set(hold_key, str(user_id), nx=True, ex=duration_seconds)
        return bool(held)

    @classmethod
    async def get_hold_holder(cls, slot_id: int) -> Tuple[Optional[int], int]:
        """
        Returns (user_id_of_holder, ttl_remaining_seconds).
        If not held or expired, returns (None, -1).
        """
        redis = await get_redis()
        hold_key = cls._slot_hold_key(slot_id)
        val = await redis.get(hold_key)
        if val is None:
            return None, -1
        ttl = await redis.ttl(hold_key)
        return int(val), max(0, ttl)

    @classmethod
    async def release_hold(cls, slot_id: int) -> None:
        """Explicitly removes the temporary hold (e.g. after confirmation or cancellation)."""
        redis = await get_redis()
        hold_key = cls._slot_hold_key(slot_id)
        await redis.delete(hold_key)
