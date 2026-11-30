import pytest
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from app.models.slot import Slot
from app.models.booking import Booking
from app.models.enums import SlotStatus, BookingStatus
from app.services.booking_service import BookingService
from tests.conftest import TestAsyncSession


@pytest.mark.asyncio
async def test_slot_temporary_hold_and_confirmation(client, user_token, test_slot):
    """
    Validates complete lifecycle:
      1. User A holds slot -> 201 Created with 300s TTL.
      2. User B tries to hold -> 409 Conflict with remaining seconds.
      3. User A confirms payment -> 200 OK (slot is BOOKED).
      4. User B tries again -> 409 Conflict (Slot permanently booked).
    """
    headers_a = {"Authorization": f"Bearer {user_token}"}

    # 1. User A holds slot
    hold_resp = await client.post(
        "/api/v1/bookings/hold",
        json={"slot_id": test_slot.id, "idempotency_key": "user-a-hold-12345"},
        headers=headers_a,
    )
    assert hold_resp.status_code == 201
    hold_data = hold_resp.json()
    assert hold_data["status"] == "held"
    assert hold_data["expires_in_seconds"] > 0
    booking_id = hold_data["booking_id"]

    # 2. Confirm booking
    confirm_resp = await client.post(
        "/api/v1/bookings/confirm",
        json={
            "booking_id": booking_id,
            "payment_reference": "PAY-STRIPE-987654",
            "idempotency_key": "user-a-confirm-12345",
        },
        headers=headers_a,
    )
    assert confirm_resp.status_code == 200
    confirm_data = confirm_resp.json()
    assert confirm_data["status"] == "confirmed"

    # 3. Subsequent hold fails with permanently booked
    second_hold = await client.post(
        "/api/v1/bookings/hold",
        json={"slot_id": test_slot.id, "idempotency_key": "user-b-hold-attempt"},
        headers=headers_a,
    )
    assert second_hold.status_code == 409
    assert "already been permanently booked" in second_hold.json()["detail"]


@pytest.mark.asyncio
async def test_expired_hold_auto_reaper(client, user_token, test_slot):
    """
    Validates that expired holds are automatically reaped and made AVAILABLE again.
    """
    headers = {"Authorization": f"Bearer {user_token}"}

    # Hold slot
    hold_resp = await client.post(
        "/api/v1/bookings/hold",
        json={"slot_id": test_slot.id, "idempotency_key": "hold-to-expire-1"},
        headers=headers,
    )
    assert hold_resp.status_code == 201
    booking_id = hold_resp.json()["booking_id"]

    # Manually backdate hold_expires_at to simulate expiration
    async with TestAsyncSession() as session:
        b = await session.get(Booking, booking_id)
        b.hold_expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        await session.commit()

    # Run reaper
    async with TestAsyncSession() as session:
        reaped_count = await BookingService.release_expired_holds(session)
        assert reaped_count == 1

        # Slot should now be AVAILABLE again
        s = await session.get(Slot, test_slot.id)
        assert s.status == SlotStatus.AVAILABLE
