import pytest
from datetime import datetime, timedelta, timezone
from app.models.event import Event
from app.models.slot import Slot
from app.models.enums import SlotStatus
from tests.conftest import TestAsyncSession


@pytest.mark.asyncio
async def test_ai_natural_language_search(client):
    """
    Validates that natural language and voice queries like
    'Find me evening slots' correctly filter slots by category and time window.
    """
    # Create sample events and slots
    async with TestAsyncSession() as session:
        event_turf = Event(
            title="Downtown 5-a-side Turf",
            category="turf",
            location="Sports Hub",
            total_slots=2,
        )
        session.add(event_turf)
        await session.flush()

        now = datetime.now(timezone.utc)
        evening_slot = Slot(
            event_id=event_turf.id,
            slot_number="TURF-EVENING-1",
            start_time=datetime(now.year, now.month, now.day, 19, 0, tzinfo=timezone.utc),
            end_time=datetime(now.year, now.month, now.day, 20, 0, tzinfo=timezone.utc),
            price=45.0,
            status=SlotStatus.AVAILABLE,
            version=1,
        )
        morning_slot = Slot(
            event_id=event_turf.id,
            slot_number="TURF-MORNING-1",
            start_time=datetime(now.year, now.month, now.day, 9, 0, tzinfo=timezone.utc),
            end_time=datetime(now.year, now.month, now.day, 10, 0, tzinfo=timezone.utc),
            price=30.0,
            status=SlotStatus.AVAILABLE,
            version=1,
        )
        session.add_all([evening_slot, morning_slot])
        await session.commit()

    # Query AI search
    resp = await client.get("/api/v1/ai/search-slots", params={"q": "Find me evening turf slots under 50"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["parsed_intent"]["category"] == "turf"
    assert data["parsed_intent"]["max_price"] == 50.0
    assert len(data["slots"]) >= 1
    assert data["slots"][0]["slot_number"] == "TURF-EVENING-1"


@pytest.mark.asyncio
async def test_speech_to_slots_endpoint(client):
    """
    Validates the speech-to-booking endpoint with transcribed voice text.
    """
    resp = await client.post(
        "/api/v1/ai/speech-to-slots",
        json={"transcript": "Book me a doctor appointment tomorrow"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["parsed_intent"]["category"] == "doctor"
