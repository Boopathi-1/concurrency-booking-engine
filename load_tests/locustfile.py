import random
import uuid
from locust import HttpUser, task, between, events


class HighContentionBookingUser(HttpUser):
    """
    Locust Load Test Suite for Concurrency-Safe Booking API.
    Simulates high-contention flash ticket sale scenario:
    Hundreds of simultaneous users trying to hold and book the same pool of slots.
    """
    wait_time = between(0.1, 0.5)

    def on_start(self):
        """Register and login unique user to get JWT."""
        self.user_email = f"loadtest_{uuid.uuid4().hex[:8]}@example.com"
        self.password = "LoadPass123!"

        # Register
        self.client.post(
            "/api/v1/auth/register",
            json={
                "email": self.user_email,
                "password": self.password,
                "full_name": "Locust Tester",
                "role": "user",
            },
        )

        # Login
        resp = self.client.post(
            "/api/v1/auth/login",
            data={"username": self.user_email, "password": self.password},
        )
        if resp.status_code == 200:
            token = resp.json()["access_token"]
            self.headers = {"Authorization": f"Bearer {token}"}
        else:
            self.headers = {}

    @task(3)
    def browse_events(self):
        """Simulate browsing available events."""
        self.client.get("/api/v1/events?limit=10")

    @task(10)
    def attempt_hot_seat_booking(self):
        """
        Hot Seat Contention:
        All users contest for slot_id=1.
        Expectation: Exactly one 201 Created per release cycle, all others receive 409 Conflict.
        Zero 500 Internal Server Errors permitted.
        """
        if not self.headers:
            return

        idempotency_key = f"locust-{self.user_email}-{uuid.uuid4().hex[:8]}"
        target_slot_id = 1

        with self.client.post(
            "/api/v1/bookings/hold",
            json={"slot_id": target_slot_id, "idempotency_key": idempotency_key},
            headers=self.headers,
            catch_response=True,
        ) as response:
            if response.status_code == 201:
                # Successfully acquired hold! Now proceed to confirm
                booking_id = response.json().get("booking_id")
                response.success()

                # Confirm booking
                if booking_id:
                    self.client.post(
                        "/api/v1/bookings/confirm",
                        json={
                            "booking_id": booking_id,
                            "payment_reference": f"PAY-{uuid.uuid4().hex[:10]}",
                            "idempotency_key": f"confirm-{idempotency_key}",
                        },
                        headers=self.headers,
                    )
            elif response.status_code == 409:
                # Expected concurrency conflict (Seat already held/booked)
                response.success()
            else:
                response.failure(f"Unexpected status code {response.status_code}: {response.text}")
