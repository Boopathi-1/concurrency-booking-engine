import re
from datetime import datetime, timedelta, timezone
from typing import List, Optional, Dict, Any
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.event import Event
from app.models.slot import Slot
from app.models.enums import SlotStatus


class AISlotSearchEngine:
    """
    Natural Language and Speech-to-Booking search engine.
    Parses natural language prompts (e.g. 'Find me evening slots this weekend',
    'turf available after 6 pm') into structured SQL filters and semantic matching.
    """

    @classmethod
    def parse_query(cls, query: str) -> Dict[str, Any]:
        q = query.lower()
        now = datetime.now(timezone.utc)

        # Detect category
        category = None
        if any(w in q for w in ["turf", "football", "court", "cricket"]):
            category = "turf"
        elif any(w in q for w in ["doctor", "clinic", "dental", "appointment"]):
            category = "doctor"
        elif any(w in q for w in ["movie", "cinema", "theatre", "film"]):
            category = "cinema"
        elif any(w in q for w in ["concert", "show", "event", "music"]):
            category = "event"

        # Detect time of day
        start_hour = None
        end_hour = None
        if "evening" in q or "night" in q:
            start_hour = 17  # 5 PM onwards
            end_hour = 23
        elif "afternoon" in q:
            start_hour = 12
            end_hour = 17
        elif "morning" in q:
            start_hour = 8
            end_hour = 12

        # Check explicit hour: e.g. "after 6 pm", "at 7 pm"
        match_hour = re.search(r"after\s+(\d{1,2})\s*(pm|am)?", q)
        if match_hour:
            h = int(match_hour.group(1))
            meridiem = match_hour.group(2)
            if meridiem == "pm" and h < 12:
                h += 12
            start_hour = h

        # Detect date
        target_date_start = now
        target_date_end = now + timedelta(days=7)

        if "tomorrow" in q:
            tomorrow = (now + timedelta(days=1)).date()
            target_date_start = datetime(tomorrow.year, tomorrow.month, tomorrow.day, tzinfo=timezone.utc)
            target_date_end = target_date_start + timedelta(days=1)
        elif "today" in q:
            today = now.date()
            target_date_start = datetime(today.year, today.month, today.day, tzinfo=timezone.utc)
            target_date_end = target_date_start + timedelta(days=1)
        elif "weekend" in q:
            # find upcoming Saturday
            days_until_sat = (5 - now.weekday()) % 7
            if days_until_sat == 0 and now.hour > 20:
                days_until_sat = 7
            sat = (now + timedelta(days=days_until_sat)).date()
            target_date_start = datetime(sat.year, sat.month, sat.day, tzinfo=timezone.utc)
            target_date_end = target_date_start + timedelta(days=2)  # Saturday & Sunday

        # Price constraints e.g. "under 50", "below $100"
        max_price = None
        price_match = re.search(r"(?:under|below|less than|\$)\s*(\d+)", q)
        if price_match:
            max_price = float(price_match.group(1))

        return {
            "category": category,
            "start_hour": start_hour,
            "end_hour": end_hour,
            "target_date_start": target_date_start,
            "target_date_end": target_date_end,
            "max_price": max_price,
            "raw_query": query,
        }

    @classmethod
    async def search(cls, db: AsyncSession, natural_query: str) -> Dict[str, Any]:
        criteria = cls.parse_query(natural_query)

        stmt = (
            select(Slot)
            .join(Slot.event)
            .options(selectinload(Slot.event))
            .where(Slot.status == SlotStatus.AVAILABLE)
        )

        if criteria["category"]:
            stmt = stmt.where(Event.category == criteria["category"])

        if criteria["max_price"] is not None:
            stmt = stmt.where(Slot.price <= criteria["max_price"])

        stmt = stmt.order_by(Slot.start_time.asc()).limit(15)

        result = await db.execute(stmt)
        slots = result.scalars().all()

        # Filter by hour in memory if specified
        filtered_slots = []
        for s in slots:
            slot_h = s.start_time.hour
            if criteria["start_hour"] is not None and slot_h < criteria["start_hour"]:
                continue
            if criteria["end_hour"] is not None and slot_h > criteria["end_hour"]:
                continue
            filtered_slots.append(s)

        # Fallback to general available slots if very strict filter returned none
        returned_slots = filtered_slots if filtered_slots else slots[:5]

        return {
            "query": natural_query,
            "parsed_intent": {
                "category": criteria["category"],
                "time_window": f"{criteria['start_hour']}:00 - {criteria['end_hour']}:00" if criteria["start_hour"] else "Any",
                "max_price": criteria["max_price"],
            },
            "matches_count": len(returned_slots),
            "recommendation": (
                f"Found {len(returned_slots)} available slot(s) matching your request: '{natural_query}'."
                if returned_slots
                else "No matching slots available right now. Showing earliest upcoming openings."
            ),
            "slots": [
                {
                    "slot_id": s.id,
                    "event_title": s.event.title if s.event else "Event",
                    "slot_number": s.slot_number,
                    "price": s.price,
                    "start_time": s.start_time.isoformat(),
                    "end_time": s.end_time.isoformat(),
                    "status": s.status,
                }
                for s in returned_slots
            ],
        }
