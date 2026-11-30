import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import settings
from app.database import engine, Base
from app.redis_client import get_redis, close_redis
from app.api.v1 import api_router
from app.workers.tasks import run_hold_reaper_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Create tables if not exist (useful for testing and instant spinup)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Initialize Redis connection
    await get_redis()

    # Launch background hold reaper task
    reaper_task = asyncio.create_task(run_hold_reaper_loop(interval_seconds=20))

    yield

    # Shutdown
    reaper_task.cancel()
    try:
        await reaper_task
    except asyncio.CancelledError:
        pass
    await close_redis()
    await engine.dispose()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description="""
## High-Throughput Concurrency-Safe Booking & Ticketing Engine

Designed to eliminate double-booking under extreme concurrent loads.

### Key Architectural Highlights:
* **Row-Level Locking:** Pessimistic `FOR UPDATE` and optimistic `version` columns.
* **Temporary Seat Hold:** 5-minute Redis TTL hold with distributed mutex serialization.
* **Idempotency Guarantees:** Strict duplicate request filtering using `idempotency_key`.
* **Rate Limiting:** Redis atomic sliding-window protection.
* **Background Reaper:** Auto-releasing unconfirmed holds.
* **AI Search & Speech-to-Booking:** Natural language query parser for instant slot discovery.
    """,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", tags=["Health & Status"])
async def health_check():
    """Service health and readiness check."""
    return {
        "status": "healthy",
        "service": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "environment": settings.ENVIRONMENT,
    }


# Include V1 API Router
app.include_router(api_router, prefix=settings.API_V1_STR)
