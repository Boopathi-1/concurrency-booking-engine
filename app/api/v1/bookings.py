from datetime import datetime, timezone
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.user import User
from app.models.booking import Booking
from app.models.enums import BookingStatus
from app.schemas.booking import (
    BookingHoldRequest,
    BookingHoldResponse,
    BookingConfirmRequest,
    BookingResponse,
)
from app.core.dependencies import get_current_user
from app.core.rate_limiter import RateLimiter
from app.core.idempotency import IdempotencyManager
from app.services.booking_service import BookingService
from app.services.redis_hold_service import RedisHoldService
from app.config import settings

router = APIRouter(
    prefix="/bookings",
    tags=["Booking Engine (Concurrency Safe)"],
    dependencies=[Depends(RateLimiter(settings.RATE_LIMIT_PER_MINUTE))],
)


@router.post("/hold", response_model=BookingHoldResponse, status_code=status.HTTP_201_CREATED)
async def hold_slot(
    payload: BookingHoldRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Attempts to temporarily hold a slot for 5 minutes with atomic locking.
    Prevents race conditions using Redis distributed locks and DB row locks.
    Fully idempotent with unique idempotency_key.
    """
    # 1. Check idempotency
    is_duplicate, cached = await IdempotencyManager.check_key(payload.idempotency_key)
    if is_duplicate and cached:
        return cached

    try:
        booking = await BookingService.hold_slot(
            db=db,
            slot_id=payload.slot_id,
            user_id=current_user.id,
            idempotency_key=payload.idempotency_key,
            hold_seconds=settings.HOLD_DURATION_SECONDS,
        )

        expires_at = booking.hold_expires_at
        now = datetime.now(timezone.utc)
        if expires_at and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        rem_seconds = int((expires_at - now).total_seconds()) if expires_at else settings.HOLD_DURATION_SECONDS

        response_data = {
            "booking_id": booking.id,
            "slot_id": booking.slot_id,
            "user_id": booking.user_id,
            "status": booking.status,
            "hold_expires_at": expires_at.isoformat() if expires_at else "",
            "expires_in_seconds": max(0, rem_seconds),
            "idempotency_key": booking.idempotency_key,
            "message": f"Slot successfully held for {max(0, rem_seconds)} seconds. Please complete payment.",
        }

        # Cache response for duplicate requests
        await IdempotencyManager.save_response(payload.idempotency_key, response_data)
        return response_data

    except Exception:
        # Unlock in-progress lock so user can retry upon validation/DB error
        await IdempotencyManager.release_lock(payload.idempotency_key)
        raise


@router.post("/confirm", response_model=BookingResponse)
async def confirm_booking(
    payload: BookingConfirmRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Completes payment and permanently confirms a held booking.
    Verifies that the hold has not expired and the caller is the holder.
    """
    is_duplicate, cached = await IdempotencyManager.check_key(payload.idempotency_key)
    if is_duplicate and cached:
        return cached

    try:
        booking = await BookingService.confirm_booking(
            db=db,
            booking_id=payload.booking_id,
            user_id=current_user.id,
            payment_reference=payload.payment_reference,
            idempotency_key=payload.idempotency_key,
        )

        response_data = {
            "id": booking.id,
            "user_id": booking.user_id,
            "slot_id": booking.slot_id,
            "status": booking.status,
            "idempotency_key": booking.idempotency_key,
            "paid_amount": booking.paid_amount,
            "hold_expires_at": booking.hold_expires_at.isoformat() if booking.hold_expires_at else None,
            "confirmed_at": booking.confirmed_at.isoformat() if booking.confirmed_at else None,
            "created_at": booking.created_at.isoformat(),
        }

        await IdempotencyManager.save_response(payload.idempotency_key, response_data)
        return booking

    except Exception:
        await IdempotencyManager.release_lock(payload.idempotency_key)
        raise


@router.get("/my-bookings", response_model=List[BookingResponse])
async def list_user_bookings(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetches all bookings belonging to the authenticated user."""
    stmt = (
        select(Booking)
        .where(Booking.user_id == current_user.id)
        .order_by(Booking.created_at.desc())
    )
    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/{booking_id}", response_model=BookingResponse)
async def get_booking_details(
    booking_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fetches details and real-time status of a booking."""
    booking = await db.get(Booking, booking_id)
    if not booking:
        raise HTTPException(status_code=404, detail="Booking not found")

    if booking.user_id != current_user.id and current_user.role.value != "admin":
        raise HTTPException(status_code=403, detail="Forbidden")

    return booking
