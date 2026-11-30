import asyncio
import uuid
import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import select
from app.main import app
from app.database import get_db
from app.models.slot import Slot
from app.models.booking import Booking
from app.models.user import User
from app.models.enums import SlotStatus, BookingStatus, UserRole
from app.core.security import create_access_token, get_password_hash
from tests.conftest import TestAsyncSession


@pytest.mark.asyncio
async def test_high_concurrency_single_seat_booking():
    """
    CONCURRENCY STRESS TEST (RESUME HIGHLIGHT):
    Simulates 30 distinct users simultaneously attempting to hold the EXACT SAME slot
    at the exact same microsecond.

    Guarantees:
      1. Exactly 1 user successfully acquires the hold (HTTP 201).
      2. Exactly 29 users receive HTTP 409 Conflict (Slot Held or Concurrency Conflict).
      3. Exactly 1 booking record is created in the database.
      4. ZERO double-booking occurs.
    """
    CONCURRENT_USERS = 30

    # 1. Create a single slot
    async with TestAsyncSession() as session:
        from app.models.event import Event
        event = Event(
            title="World Cup Final",
            description="Ultra high contention ticket sale",
            category="event",
            location="Stadium A",
            total_slots=1,
        )
        session.add(event)
        await session.flush()

        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        slot = Slot(
            event_id=event.id,
            slot_number="ROW-A-SEAT-01",
            start_time=now + timedelta(days=5),
            end_time=now + timedelta(days=5, hours=2),
            price=250.0,
            status=SlotStatus.AVAILABLE,
            version=1,
        )
        session.add(slot)

        # Create 30 distinct users with access tokens
        users_and_tokens = []
        cached_hash = get_password_hash("Pass123!")
        for i in range(CONCURRENT_USERS):
            u = User(
                email=f"concurrent_fan_{i}_{uuid.uuid4().hex[:6]}@test.com",
                hashed_password=cached_hash,
                role=UserRole.USER,
                is_active=True,
            )
            session.add(u)
            await session.flush()
            token = create_access_token(subject=u.id, role="user")
            users_and_tokens.append((u.id, token))

        await session.commit()
        target_slot_id = slot.id

    # 2. Fire 30 requests simultaneously
    async def override_get_db():
        async with TestAsyncSession() as req_db:
            yield req_db

    app.dependency_overrides[get_db] = override_get_db

    async def attempt_hold(user_id: int, token: str):
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            headers = {"Authorization": f"Bearer {token}"}
            payload = {
                "slot_id": target_slot_id,
                "idempotency_key": f"key-user-{user_id}-{uuid.uuid4().hex[:8]}",
            }
            response = await ac.post("/api/v1/bookings/hold", json=payload, headers=headers)
            return response.status_code, response.json()

    tasks = [attempt_hold(uid, tok) for uid, tok in users_and_tokens]
    results = await asyncio.gather(*tasks, return_exceptions=True)
    app.dependency_overrides.clear()

    # 3. Analyze responses
    success_count = 0
    conflict_count = 0
    other_errors = []

    for r in results:
        if isinstance(r, Exception):
            other_errors.append(str(r))
            continue
        status_code, body = r
        if status_code == 201:
            success_count += 1
        elif status_code == 409:
            conflict_count += 1
        else:
            other_errors.append((status_code, body))

    # Assert exactly 1 winner
    assert success_count == 1, f"Expected exactly 1 successful hold, got {success_count}. Errors: {other_errors}"
    assert conflict_count == CONCURRENT_USERS - 1, f"Expected {CONCURRENT_USERS - 1} conflicts, got {conflict_count}"
    assert len(other_errors) == 0, f"Unexpected errors: {other_errors}"

    # 4. Verify database state
    async with TestAsyncSession() as verify_session:
        # Verify slot is HELD
        slot_res = await verify_session.execute(select(Slot).where(Slot.id == target_slot_id))
        persisted_slot = slot_res.scalar_one()
        assert persisted_slot.status == SlotStatus.HELD

        # Verify exactly 1 booking exists for this slot
        booking_res = await verify_session.execute(
            select(Booking).where(Booking.slot_id == target_slot_id)
        )
        bookings = booking_res.scalars().all()
        assert len(bookings) == 1
        assert bookings[0].status == BookingStatus.HELD
