import asyncio

from celery import Celery  # type: ignore[import-untyped]
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from slotwise.core.config import get_settings
from slotwise.notifications.delivery import deliver_notice
from slotwise.notifications.monitoring import HEARTBEAT_KEY
from slotwise.notifications.waitlist import match_one

settings = get_settings()
app = Celery("slotwise", broker=settings.redis_url.get_secret_value())
app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    broker_transport_options={"global_keyprefix": "slotwise:celery:"},
    beat_schedule={
        "dispatch": {"task": "slotwise.dispatch", "schedule": 5.0, "options": {"expires": 10}}
    },
)


async def dispatch() -> None:
    engine = create_async_engine(settings.database_url.get_secret_value())
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        for _ in range(25):
            if not await match_one(factory, settings):
                break
        for _ in range(50):
            if not await deliver_notice(factory, settings):
                break
        async with Redis.from_url(settings.redis_url.get_secret_value()) as redis:
            await redis.set(HEARTBEAT_KEY, "ok", ex=120)
    finally:
        await engine.dispose()


@app.task(name="slotwise.dispatch")  # type: ignore[untyped-decorator]
def run_dispatch() -> None:
    asyncio.run(dispatch())
