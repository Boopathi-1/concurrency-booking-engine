import asyncio
import logging
from datetime import datetime, timezone
from app.database import async_session_factory
from app.services.booking_service import BookingService

logger = logging.getLogger(__name__)


async def run_hold_reaper_loop(interval_seconds: int = 15):
    """
    Background worker loop that runs periodically to release slots
    whose 5-minute temporary hold has elapsed without payment confirmation.
    """
    logger.info("Starting background Hold Reaper worker (interval: %ds)...", interval_seconds)
    while True:
        try:
            async with async_session_factory() as db:
                count = await BookingService.release_expired_holds(db)
                if count > 0:
                    logger.info("Reaped and released %d expired holds back to available pool.", count)
        except asyncio.CancelledError:
            logger.info("Hold Reaper worker cancelled.")
            break
        except Exception as exc:
            logger.error("Error during hold reaping loop: %s", exc)

        await asyncio.sleep(interval_seconds)


async def send_booking_confirmation_email(booking_id: int, user_email: str, slot_number: str):
    """
    Simulates asynchronous notification / confirmation email dispatch.
    Executes in background without blocking API response latency.
    """
    await asyncio.sleep(0.1)  # Simulate I/O
    logger.info(
        "Email dispatched to %s: Confirmation for Booking #%d (Slot %s).",
        user_email,
        booking_id,
        slot_number,
    )
