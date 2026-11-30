from fastapi import APIRouter, Depends, Query, Body
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db
from app.services.ai_service import AISlotSearchEngine

router = APIRouter(prefix="/ai", tags=["AI Natural Language & Voice Booking Search"])


@router.get("/search-slots")
async def natural_language_search(
    q: str = Query(
        ...,
        description="Natural language request (e.g., 'Find me evening slots this weekend' or 'turf after 6 pm')",
        examples=["Find me evening slots this weekend", "turf under 50", "doctor appointment tomorrow morning"],
    ),
    db: AsyncSession = Depends(get_db),
):
    """
    Optional AI Touch: Translates natural language queries or voice-to-text transcripts
    into structured database queries to discover available booking slots.
    """
    return await AISlotSearchEngine.search(db, q)


@router.post("/speech-to-slots")
async def speech_to_slots(
    transcript: str = Body(..., embed=True, description="Transcribed audio text from speech recognition"),
    db: AsyncSession = Depends(get_db),
):
    """
    Speech-to-Booking endpoint: Receives recognized voice text transcript
    and returns matched slots with instant hold options.
    """
    return await AISlotSearchEngine.search(db, transcript)
