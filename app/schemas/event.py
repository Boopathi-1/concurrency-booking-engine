from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel, Field
from app.models.enums import SlotStatus


class SlotCreate(BaseModel):
    slot_number: str = Field(..., max_length=50)
    start_time: datetime
    end_time: datetime
    price: float = Field(0.0, ge=0.0)


class SlotResponse(BaseModel):
    id: int
    event_id: int
    slot_number: str
    start_time: datetime
    end_time: datetime
    price: float
    status: SlotStatus
    version: int

    class Config:
        from_attributes = True


class EventCreate(BaseModel):
    title: str = Field(..., min_length=2, max_length=255)
    description: Optional[str] = None
    category: str = Field("event", max_length=50)
    location: str = Field("Main Arena", max_length=255)
    initial_slots: Optional[List[SlotCreate]] = None


class EventResponse(BaseModel):
    id: int
    title: str
    description: Optional[str]
    category: str
    location: str
    total_slots: int
    created_at: datetime
    slots: Optional[List[SlotResponse]] = None

    class Config:
        from_attributes = True


class SlotFilterParams(BaseModel):
    category: Optional[str] = None
    date: Optional[str] = None
    status: Optional[SlotStatus] = None
    min_price: Optional[float] = None
    max_price: Optional[float] = None
