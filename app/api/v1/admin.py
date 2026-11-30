from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.user import User
from app.models.event import Event
from app.models.slot import Slot
from app.models.enums import SlotStatus
from app.schemas.event import EventCreate, EventResponse, SlotCreate, SlotResponse
from app.core.dependencies import require_admin
from app.services.booking_service import BookingService

router = APIRouter(prefix="/admin", tags=["Admin Operations (RBAC Protected)"])


@router.post("/events", response_model=EventResponse, status_code=status.HTTP_201_CREATED)
async def create_event(
    payload: EventCreate,
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Creates a new event with optional initial slots (Admin only)."""
    event = Event(
        title=payload.title,
        description=payload.description,
        category=payload.category,
        location=payload.location,
        total_slots=len(payload.initial_slots) if payload.initial_slots else 0,
    )
    db.add(event)
    await db.flush()

    if payload.initial_slots:
        for s in payload.initial_slots:
            slot = Slot(
                event_id=event.id,
                slot_number=s.slot_number,
                start_time=s.start_time,
                end_time=s.end_time,
                price=s.price,
                status=SlotStatus.AVAILABLE,
                version=1,
            )
            db.add(slot)

    await db.commit()
    await db.refresh(event)
    return event


@router.post("/events/{event_id}/slots", response_model=List[SlotResponse], status_code=status.HTTP_201_CREATED)
async def add_slots_to_event(
    event_id: int,
    slots_data: List[SlotCreate],
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Adds slots to an existing event (Admin only)."""
    event = await db.get(Event, event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")

    created_slots = []
    for s in slots_data:
        slot = Slot(
            event_id=event.id,
            slot_number=s.slot_number,
            start_time=s.start_time,
            end_time=s.end_time,
            price=s.price,
            status=SlotStatus.AVAILABLE,
            version=1,
        )
        db.add(slot)
        created_slots.append(slot)

    event.total_slots += len(slots_data)
    await db.commit()
    for s in created_slots:
        await db.refresh(s)
    return created_slots


@router.post("/reap-expired-holds")
async def trigger_reap_expired_holds(
    current_admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    """Admin endpoint to manually trigger reaping of expired seat holds."""
    released_count = await BookingService.release_expired_holds(db)
    return {
        "status": "success",
        "released_slots_count": released_count,
        "message": f"Successfully reaped {released_count} expired holds back to available.",
    }
