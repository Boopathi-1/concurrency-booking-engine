import pytest
from app.workers.tasks import send_booking_confirmation_email


@pytest.mark.asyncio
async def test_my_bookings_and_details(client, user_token, test_slot):
    headers = {"Authorization": f"Bearer {user_token}"}

    # Hold slot
    hold_resp = await client.post(
        "/api/v1/bookings/hold",
        json={"slot_id": test_slot.id, "idempotency_key": "my-booking-test-key"},
        headers=headers,
    )
    assert hold_resp.status_code == 201
    booking_id = hold_resp.json()["booking_id"]

    # List my bookings
    my_resp = await client.get("/api/v1/bookings/my-bookings", headers=headers)
    assert my_resp.status_code == 200
    my_bookings = my_resp.json()
    assert len(my_bookings) >= 1
    assert my_bookings[0]["id"] == booking_id

    # Get single booking details
    detail_resp = await client.get(f"/api/v1/bookings/{booking_id}", headers=headers)
    assert detail_resp.status_code == 200
    assert detail_resp.json()["id"] == booking_id

    # Simulated confirmation email
    await send_booking_confirmation_email(booking_id, "user@test.com", "VIP-01")


@pytest.mark.asyncio
async def test_health_check(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
