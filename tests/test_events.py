import pytest


@pytest.mark.asyncio
async def test_events_api_flow(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}

    # 1. Admin creates event with slots
    create_payload = {
        "title": "Championship Match",
        "description": "Quarter finals",
        "category": "turf",
        "location": "Pitch 3",
        "initial_slots": [
            {
                "slot_number": "P3-01",
                "start_time": "2026-12-05T18:00:00Z",
                "end_time": "2026-12-05T19:00:00Z",
                "price": 60.0,
            }
        ],
    }
    create_resp = await client.post("/api/v1/admin/events", json=create_payload, headers=headers)
    assert create_resp.status_code == 201
    event_id = create_resp.json()["id"]

    # 2. List events with pagination and category filter
    list_resp = await client.get("/api/v1/events", params={"category": "turf", "skip": 0, "limit": 10})
    assert list_resp.status_code == 200
    events = list_resp.json()
    assert len(events) >= 1

    # 3. Get single event
    get_resp = await client.get(f"/api/v1/events/{event_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["title"] == "Championship Match"

    # 4. List slots for event
    slots_resp = await client.get(f"/api/v1/events/{event_id}/slots")
    assert slots_resp.status_code == 200
    assert len(slots_resp.json()) == 1

    # 5. Add more slots as admin
    add_slots_payload = [
        {
            "slot_number": "P3-02",
            "start_time": "2026-12-05T19:00:00Z",
            "end_time": "2026-12-05T20:00:00Z",
            "price": 70.0,
        }
    ]
    add_resp = await client.post(
        f"/api/v1/admin/events/{event_id}/slots", json=add_slots_payload, headers=headers
    )
    assert add_resp.status_code == 201
    assert len(add_resp.json()) == 1
