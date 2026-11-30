import asyncio
import time
import uuid
import sys
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from httpx import AsyncClient, ASGITransport
import fakeredis.aioredis as fakeredis_aio

# Ensure project root is in sys.path
import os
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.main import app
from app.database import Base, create_async_engine, async_sessionmaker, AsyncSession, get_db
from app.models.event import Event
from app.models.slot import Slot
from app.models.booking import Booking
from app.models.user import User
from app.models.enums import SlotStatus, BookingStatus, UserRole
from app.core.security import create_access_token, get_password_hash
import app.redis_client as rc

BENCHMARK_DB_URL = "sqlite+aiosqlite:///:memory:"


async def run_benchmark(concurrency: int = 100):
    print("=" * 70)
    print(f"  CONCURRENCY STRESS BENCHMARK: {concurrency} SIMULTANEOUS USERS")
    print("  Testing: Zero Double-Booking Guarantee Under Heavy Contention")
    print("=" * 70)

    # Setup isolated in-memory DB and FakeRedis
    engine = create_async_engine(BENCHMARK_DB_URL, connect_args={"check_same_thread": False})
    SessionLocal = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    fake_r = fakeredis_aio.FakeRedis(decode_responses=True)
    rc.redis_pool = fake_r

    # Seed 1 single hot slot
    async with SessionLocal() as session:
        ev = Event(
            title="Coldplay World Tour 2026",
            category="event",
            location="Wembley Stadium",
            total_slots=1,
        )
        session.add(ev)
        await session.flush()

        now = datetime.now(timezone.utc)
        slot = Slot(
            event_id=ev.id,
            slot_number="VIP-FRONT-ROW-1",
            start_time=now + timedelta(days=10),
            end_time=now + timedelta(days=10, hours=3),
            price=350.0,
            status=SlotStatus.AVAILABLE,
            version=1,
        )
        session.add(slot)

        # Seed users & tokens (pre-compute hash once for speed)
        common_hash = get_password_hash("Pass123!")
        tokens = []
        for i in range(concurrency):
            u = User(
                email=f"racer_{i}_{uuid.uuid4().hex[:6]}@loadtest.com",
                hashed_password=common_hash,
                role=UserRole.USER,
                is_active=True,
            )
            session.add(u)
            await session.flush()
            t = create_access_token(subject=u.id, role="user")
            tokens.append((u.id, t))

        await session.commit()
        hot_slot_id = slot.id

    print(f"[*] Initialized 1 Slot (#{hot_slot_id}) and {concurrency} active user tokens.")
    print(f"[*] Firing {concurrency} simultaneous POST /api/v1/bookings/hold requests...")

    latencies = []

    async def send_request(user_id: int, token: str):
        async with SessionLocal() as req_db:
            async def override_get_db():
                yield req_db

            app.dependency_overrides[get_db] = override_get_db
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://benchmark") as client:
                headers = {"Authorization": f"Bearer {token}"}
                payload = {
                    "slot_id": hot_slot_id,
                    "idempotency_key": f"bench-req-{user_id}-{uuid.uuid4().hex[:8]}",
                }
                start_t = time.perf_counter()
                resp = await client.post("/api/v1/bookings/hold", json=payload, headers=headers)
                elapsed_ms = (time.perf_counter() - start_t) * 1000
                latencies.append(elapsed_ms)
                return resp.status_code, resp.json()

    t_start = time.perf_counter()
    tasks = [send_request(uid, tok) for uid, tok in tokens]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    total_duration_sec = time.perf_counter() - t_start

    # Analyze results
    success_201 = 0
    conflict_409 = 0
    errors_500 = 0
    other = []

    for r in results:
        if isinstance(r, Exception):
            errors_500 += 1
            other.append(str(r))
            continue
        code, body = r
        if code == 201:
            success_201 += 1
        elif code == 409:
            conflict_409 += 1
        else:
            errors_500 += 1
            other.append((code, body))

    # Verify DB state
    async with SessionLocal() as verify_session:
        s_res = await verify_session.execute(select(Slot).where(Slot.id == hot_slot_id))
        persisted_slot = s_res.scalar_one()

        b_res = await verify_session.execute(
            select(Booking).where(Booking.slot_id == hot_slot_id)
        )
        persisted_bookings = b_res.scalars().all()

    double_bookings = max(0, len(persisted_bookings) - 1)

    latencies.sort()
    avg_latency = sum(latencies) / len(latencies) if latencies else 0
    p50 = latencies[int(len(latencies) * 0.50)] if latencies else 0
    p95 = latencies[int(len(latencies) * 0.95)] if latencies else 0
    p99 = latencies[int(len(latencies) * 0.99)] if latencies else 0

    print("-" * 70)
    print(f"  BENCHMARK RESULTS & METRICS:")
    print("-" * 70)
    print(f"  * Total Concurrent Requests : {concurrency}")
    print(f"  * Successful Holds (201)     : {success_201} (Target: EXACTLY 1)")
    print(f"  * Graceful Conflicts (409)   : {conflict_409} (Target: {concurrency - 1})")
    print(f"  * Server Errors (500)        : {errors_500} (Target: 0)")
    print(f"  * Total Bookings in Database : {len(persisted_bookings)} (Target: 1)")
    print(f"  * Double Bookings Detected   : {double_bookings} (Target: ZERO)")
    print(f"  * Final Slot Status          : {persisted_slot.status}")
    print(f"  * Total Test Duration        : {total_duration_sec:.2f} seconds")
    print(f"  * Avg Latency per Request    : {avg_latency:.2f} ms")
    print(f"  * P50 Latency                : {p50:.2f} ms")
    print(f"  * P95 Latency                : {p95:.2f} ms")
    print(f"  * P99 Latency                : {p99:.2f} ms")
    print("=" * 70)

    if success_201 == 1 and double_bookings == 0 and errors_500 == 0:
        print("  >>> PASSED: 100% ZERO DOUBLE-BOOKINGS ACHIEVED! <<<")
    else:
        print("  >>> FAILED: Concurrency violation detected! <<<")
    print("=" * 70)

    await fake_r.aclose()
    await engine.dispose()


if __name__ == "__main__":
    n = 100
    if len(sys.argv) > 1 and sys.argv[1].isdigit():
        n = int(sys.argv[1])
    asyncio.run(run_benchmark(n))
