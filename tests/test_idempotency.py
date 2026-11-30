import pytest


@pytest.mark.asyncio
async def test_idempotent_booking_hold(client, user_token, test_slot):
    """
    Validates that re-submitting the exact same booking hold request with the same
    idempotency key returns the original response without executing duplicate logic.
    """
    headers = {"Authorization": f"Bearer {user_token}"}
    payload = {
        "slot_id": test_slot.id,
        "idempotency_key": "unique-idempotency-key-abc-123",
    }

    # First submission
    resp1 = await client.post("/api/v1/bookings/hold", json=payload, headers=headers)
    assert resp1.status_code == 201
    data1 = resp1.json()

    # Second submission (identical key)
    resp2 = await client.post("/api/v1/bookings/hold", json=payload, headers=headers)
    assert resp2.status_code in [200, 201]
    data2 = resp2.json()

    assert data1["booking_id"] == data2["booking_id"]
    assert data1["slot_id"] == data2["slot_id"]
    assert data1["idempotency_key"] == data2["idempotency_key"]
