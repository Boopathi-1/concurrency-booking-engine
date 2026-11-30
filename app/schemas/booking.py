from datetime import datetime
from typing import Optional
from pydantic import BaseModel, Field
from app.models.enums import BookingStatus


class BookingHoldRequest(BaseModel):
    slot_id: int
    idempotency_key: str = Field(
        ...,
        min_length=8,
        max_length=100,
        description="Unique request key to guarantee idempotent hold attempts",
    )


class BookingHoldResponse(BaseModel):
    booking_id: int
    slot_id: int
    user_id: int
    status: BookingStatus
    hold_expires_at: datetime
    expires_in_seconds: int
    idempotency_key: str
    message: str

    class Config:
        from_attributes = True


class BookingConfirmRequest(BaseModel):
    booking_id: int
    payment_reference: str = Field(..., min_length=4, max_length=100)
    idempotency_key: str = Field(
        ...,
        min_length=8,
        max_length=100,
        description="Unique request key to guarantee idempotent payment confirmation",
    )


class BookingResponse(BaseModel):
    id: int
    user_id: int
    slot_id: int
    status: BookingStatus
    idempotency_key: str
    paid_amount: float
    hold_expires_at: Optional[datetime] = None
    confirmed_at: Optional[datetime] = None
    created_at: datetime

    class Config:
        from_attributes = True
