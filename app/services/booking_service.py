from datetime import datetime, timedelta, timezone
from typing import Optional
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi import HTTPException, status
from app.config import settings
from app.models.slot import Slot
from app.models.booking import Booking
from app.models.enums import SlotStatus, BookingStatus
from app.services.redis_hold_service import RedisHoldService
from app.core.exceptions import (
    SlotAlreadyBookedException,
    SlotHeldException,
    ConcurrencyConflictException,
    HoldExpiredException,
)


class BookingService:

    @staticmethod
    async def hold_slot(
        db: AsyncSession,
        slot_id: int,
        user_id: int,
        idempotency_key: str,
        hold_seconds: int = settings.HOLD_DURATION_SECONDS,
    ) -> Booking:
        """
        Locks a slot and creates a temporary hold.
        Protected by:
          1. Redis distributed mutex to serialize concurrent attempts.
          2. Redis TTL hold.
          3. Database row-level locking (SELECT ... FOR UPDATE).
          4. Optimistic concurrency check (version increments).
        """
        # Step 1: Acquire Redis distributed mutex for this slot
        acquired = await RedisHoldService.acquire_slot_mutex(slot_id, timeout_seconds=5)
        if not acquired:
            raise ConcurrencyConflictException(
                "High contention: Another request is currently locking this slot. Please retry."
            )

        try:
            # Step 2: Check Redis fast-path hold
            holder_id, ttl = await RedisHoldService.get_hold_holder(slot_id)
            if holder_id is not None and holder_id != user_id:
                raise SlotHeldException(slot_id=slot_id, remaining_seconds=ttl)

            # Step 3: Database transaction with Row-Level Locking (Pessimistic)
            # with_for_update() locks the row in PostgreSQL
            stmt = select(Slot).where(Slot.id == slot_id).with_for_update()
            result = await db.execute(stmt)
            slot = result.scalar_one_or_none()

            if not slot:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Slot #{slot_id} does not exist.",
                )

            if slot.status == SlotStatus.BOOKED:
                raise SlotAlreadyBookedException(slot_id=slot_id)

            if slot.status == SlotStatus.HELD:
                # Check if there is an active valid hold in DB
                active_booking_stmt = (
                    select(Booking)
                    .where(
                        Booking.slot_id == slot_id,
                        Booking.status == BookingStatus.HELD,
                    )
                    .order_by(Booking.created_at.desc())
                )
                active_booking_res = await db.execute(active_booking_stmt)
                active_booking = active_booking_res.scalars().first()

                now = datetime.now(timezone.utc)
                if active_booking and active_booking.hold_expires_at:
                    hold_exp = active_booking.hold_expires_at
                    if hold_exp.tzinfo is None:
                        hold_exp = hold_exp.replace(tzinfo=timezone.utc)

                    if hold_exp > now and active_booking.user_id != user_id:
                        rem = int((hold_exp - now).total_seconds())
                        raise SlotHeldException(slot_id=slot_id, remaining_seconds=rem)
                    elif hold_exp <= now:
                        # Expired hold: mark old booking expired
                        active_booking.status = BookingStatus.EXPIRED

            # Step 4: Optimistic Concurrency Update
            current_version = slot.version
            slot.status = SlotStatus.HELD
            slot.version = current_version + 1

            # Step 5: Place temporary hold in Redis
            redis_held = await RedisHoldService.hold_slot(
                slot_id, user_id, duration_seconds=hold_seconds
            )
            if not redis_held and holder_id != user_id:
                # If Redis hold failed because another thread slipped in
                raise ConcurrencyConflictException("Slot was just claimed by another user.")

            expires_at = datetime.now(timezone.utc) + timedelta(seconds=hold_seconds)

            booking = Booking(
                user_id=user_id,
                slot_id=slot_id,
                status=BookingStatus.HELD,
                idempotency_key=idempotency_key,
                hold_expires_at=expires_at,
                paid_amount=slot.price,
            )
            db.add(booking)
            await db.commit()
            await db.refresh(booking)
            return booking

        finally:
            # Always release the distributed mutex
            await RedisHoldService.release_slot_mutex(slot_id)

    @staticmethod
    async def confirm_booking(
        db: AsyncSession,
        booking_id: int,
        user_id: int,
        payment_reference: str,
        idempotency_key: str,
    ) -> Booking:
        """
        Confirms a held slot into a permanent booking upon payment completion.
        Validates hold expiry, user ownership, and updates slot state to BOOKED.
        """
        # Lock booking row
        stmt = (
            select(Booking)
            .where(Booking.id == booking_id)
            .with_for_update()
        )
        result = await db.execute(stmt)
        booking = result.scalar_one_or_none()

        if not booking:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Booking #{booking_id} not found.",
            )

        if booking.user_id != user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You are not authorized to confirm this booking.",
            )

        if booking.status == BookingStatus.CONFIRMED:
            return booking  # Idempotent response

        if booking.status != BookingStatus.HELD:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot confirm booking with status '{booking.status}'.",
            )

        # Check expiration
        now = datetime.now(timezone.utc)
        hold_exp = booking.hold_expires_at
        if hold_exp and hold_exp.tzinfo is None:
            hold_exp = hold_exp.replace(tzinfo=timezone.utc)

        if hold_exp and hold_exp < now:
            booking.status = BookingStatus.EXPIRED
            # Revert slot status to AVAILABLE
            slot_stmt = select(Slot).where(Slot.id == booking.slot_id).with_for_update()
            slot_res = await db.execute(slot_stmt)
            slot = slot_res.scalar_one_or_none()
            if slot and slot.status == SlotStatus.HELD:
                slot.status = SlotStatus.AVAILABLE
                slot.version += 1
            await db.commit()
            await RedisHoldService.release_hold(booking.slot_id)
            raise HoldExpiredException(booking_id=booking_id)

        # Lock and update slot row
        slot_stmt = select(Slot).where(Slot.id == booking.slot_id).with_for_update()
        slot_res = await db.execute(slot_stmt)
        slot = slot_res.scalar_one_or_none()

        if not slot:
            raise HTTPException(status_code=404, detail="Associated slot not found.")

        slot.status = SlotStatus.BOOKED
        slot.version += 1

        booking.status = BookingStatus.CONFIRMED
        booking.confirmed_at = now
        await db.commit()
        await db.refresh(booking)

        # Release Redis hold key since slot is permanently booked
        await RedisHoldService.release_hold(booking.slot_id)
        return booking

    @staticmethod
    async def release_expired_holds(db: AsyncSession) -> int:
        """
        Reconciliation background task: Scans for any HELD bookings
        past their hold_expires_at time and reverts their slots to AVAILABLE.
        """
        now = datetime.now(timezone.utc)
        stmt = (
            select(Booking)
            .where(
                Booking.status == BookingStatus.HELD,
                Booking.hold_expires_at < now,
            )
            .with_for_update()
        )
        res = await db.execute(stmt)
        expired_bookings = res.scalars().all()

        count = 0
        for b in expired_bookings:
            b.status = BookingStatus.EXPIRED
            # Free up slot
            slot_res = await db.execute(
                select(Slot).where(Slot.id == b.slot_id).with_for_update()
            )
            slot = slot_res.scalar_one_or_none()
            if slot and slot.status == SlotStatus.HELD:
                slot.status = SlotStatus.AVAILABLE
                slot.version += 1
            await RedisHoldService.release_hold(b.slot_id)
            count += 1

        if count > 0:
            await db.commit()
        return count
