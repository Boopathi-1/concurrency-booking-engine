import asyncio
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from app.config import settings
from app.database import Base, get_db
from app.redis_client import get_redis, close_redis
from app.main import app
from app.core.security import create_access_token, get_password_hash
from app.models.user import User
from app.models.event import Event
from app.models.slot import Slot
from app.models.enums import UserRole, SlotStatus
from datetime import datetime, timedelta, timezone
import fakeredis.aioredis as fakeredis_aio

# Use an isolated test database
import os
from sqlalchemy.pool import NullPool

TEST_DB_FILE = "./test_temp.db"
TEST_DB_URL = f"sqlite+aiosqlite:///{TEST_DB_FILE}"

test_engine = create_async_engine(
    TEST_DB_URL,
    connect_args={"check_same_thread": False},
    poolclass=NullPool,
)
TestAsyncSession = async_sessionmaker(
    bind=test_engine, class_=AsyncSession, expire_on_commit=False
)


@pytest.fixture(scope="session")
def event_loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture(autouse=True)
async def setup_database_and_redis():
    """Sets up schema before each test and cleans up after."""
    # Setup tables
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Setup fake redis
    fake_r = fakeredis_aio.FakeRedis(decode_responses=True)
    import app.redis_client as rc
    rc.redis_pool = fake_r

    yield

    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await fake_r.flushall()
    await fake_r.aclose()


@pytest_asyncio.fixture
async def db_session():
    async with TestAsyncSession() as session:
        yield session


@pytest_asyncio.fixture
async def client():
    async def override_get_db():
        async with TestAsyncSession() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def admin_user(db_session: AsyncSession) -> User:
    admin = User(
        email="admin@booking.com",
        hashed_password=get_password_hash("AdminPass123!"),
        full_name="Admin User",
        role=UserRole.ADMIN,
        is_active=True,
    )
    db_session.add(admin)
    await db_session.commit()
    await db_session.refresh(admin)
    return admin


@pytest_asyncio.fixture
async def regular_user(db_session: AsyncSession) -> User:
    user = User(
        email="user@booking.com",
        hashed_password=get_password_hash("UserPass123!"),
        full_name="Standard User",
        role=UserRole.USER,
        is_active=True,
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user


@pytest_asyncio.fixture
def user_token(regular_user: User) -> str:
    return create_access_token(subject=regular_user.id, role=regular_user.role.value)


@pytest_asyncio.fixture
def admin_token(admin_user: User) -> str:
    return create_access_token(subject=admin_user.id, role=admin_user.role.value)


@pytest_asyncio.fixture
async def test_slot(db_session: AsyncSession) -> Slot:
    event = Event(
        title="Premier League Final: Arsenal vs Man City",
        description="VIP Box Stadium Seats",
        category="event",
        location="Emirates Stadium",
        total_slots=1,
    )
    db_session.add(event)
    await db_session.flush()

    now = datetime.now(timezone.utc)
    slot = Slot(
        event_id=event.id,
        slot_number="VIP-01",
        start_time=now + timedelta(days=2, hours=19),
        end_time=now + timedelta(days=2, hours=21),
        price=150.0,
        status=SlotStatus.AVAILABLE,
        version=1,
    )
    db_session.add(slot)
    await db_session.commit()
    await db_session.refresh(slot)
    return slot
