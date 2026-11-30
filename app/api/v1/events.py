from typing import List, Optional
from fastapi import APIRouter, Depends, Query, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.event import Event
from app.models.slot import Slot
from app.schemas.event import EventResponse, SlotResponse

router = APIRouter(prefix="/events", tags=["Events & Slots"])


@router.get("", response_model=List[EventResponse])
async def list_events(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    category: Optional[str] = Query(None, description="Filter by event category"),
    search: Optional[str] = Query(None, description="Search title"),
    db: AsyncSession = Depends(get_db),
):
    """Lists events with pagination and filtering."""
    stmt = select(Event).options(selectinload(Event.slots)).offset(skip).limit(limit)
    if category:
        stmt = stmt.where(Event.category == category)
    if search:
        stmt = stmt.where(Event.title.ilike(f"%{search}%"))

    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/{event_id}", response_model=EventResponse)
async def get_event(event_id: int, db: AsyncSession = Depends(get_db)):
    """Fetches single event details and all associated slots."""
    stmt = select(Event).options(selectinload(Event.slots)).where(Event.id == event_id)
    result = await db.execute(stmt)
    event = result.scalar_one_or_none()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    return event


@router.get("/{event_id}/slots", response_model=List[SlotResponse])
async def list_event_slots(
    event_id: int,
    status: Optional[str] = Query(None, description="Filter by slot status (available/held/booked)"),
    db: AsyncSession = Depends(get_db),
):
    """Lists all slots for a given event."""
    stmt = select(Slot).where(Slot.event_id == event_id)
    if status:
        stmt = stmt.where(Slot.status == status)
    result = await db.execute(stmt)
    return result.scalars().all()
