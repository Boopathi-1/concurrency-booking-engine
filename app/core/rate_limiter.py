import time
from fastapi import Request
from app.redis_client import get_redis
from app.config import settings
from app.core.exceptions import RateLimitExceededException


class RateLimiter:
    """
    Sliding window rate limiter using Redis atomic counter and key expiration.
    Protects the booking endpoint from DDoS, scrapers, and bot storms.
    """
    def __init__(self, requests_per_minute: int = settings.RATE_LIMIT_PER_MINUTE):
        self.requests_per_minute = requests_per_minute

    async def __call__(self, request: Request):
        # Identify caller by Authorization token subject or Client IP
        client_ip = request.client.host if request.client else "127.0.0.1"
        auth_header = request.headers.get("Authorization", "")
        identifier = f"rate_limit:{client_ip}"
        if auth_header:
            identifier = f"rate_limit:auth:{hash(auth_header)}"

        redis = await get_redis()
        current_minute = int(time.time() // 60)
        window_key = f"{identifier}:{current_minute}"

        try:
            current_count = await redis.incr(window_key)
            if current_count == 1:
                # Expire key after 65 seconds
                await redis.expire(window_key, 65)

            if current_count > self.requests_per_minute:
                ttl = await redis.ttl(window_key)
                raise RateLimitExceededException(retry_after=max(1, ttl))
        except RateLimitExceededException:
            raise
        except Exception:
            # If rate limiter storage has transient issues, fail open to avoid service outage
            pass
