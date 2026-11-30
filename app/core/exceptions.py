from fastapi import HTTPException, status


class SlotAlreadyBookedException(HTTPException):
    def __init__(self, slot_id: int):
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Slot #{slot_id} has already been permanently booked.",
        )


class SlotHeldException(HTTPException):
    def __init__(self, slot_id: int, remaining_seconds: int):
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Slot #{slot_id} is currently held by another user. Try again in {remaining_seconds} seconds.",
        )


class ConcurrencyConflictException(HTTPException):
    def __init__(self, message: str = "Concurrent modification detected. Another request acquired this slot."):
        super().__init__(
            status_code=status.HTTP_409_CONFLICT,
            detail=message,
        )


class HoldExpiredException(HTTPException):
    def __init__(self, booking_id: int):
        super().__init__(
            status_code=status.HTTP_410_GONE,
            detail=f"Temporary hold on booking #{booking_id} has expired. Please re-hold the slot.",
        )


class RateLimitExceededException(HTTPException):
    def __init__(self, retry_after: int):
        super().__init__(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded. Please retry after {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )
