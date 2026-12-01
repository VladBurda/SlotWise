import asyncio
import os
from datetime import date

import pytest
from sqlalchemy import func, select
from test_identity_integration import Harness

from slotwise.demo import EMAIL, PASSWORD, seed
from slotwise.scheduling.models import Allocation, Appointment

pytestmark = pytest.mark.skipif(
    os.getenv("SLOTWISE_INTEGRATION") != "1", reason="PostgreSQL required"
)


def test_demo_counts_outcomes_and_repeat_guard(harness: Harness) -> None:
    async def check() -> None:
        async with harness.factory() as db:
            settings = harness.settings.model_copy(update={"environment": "development"})
            report = await seed(db, settings, date(2026, 11, 16))
            assert report["appointments"] == 240
            counts = dict(
                (
                    await db.execute(
                        select(Appointment.status, func.count()).group_by(Appointment.status)
                    )
                ).all()
            )
            assert sum(counts.values()) == 240
            assert set(counts) == {"confirmed", "cancelled", "completed", "no_show"}
            assert (
                await db.scalar(select(func.count(func.distinct(Appointment.customer_name)))) == 50
            )
            assert (
                await db.scalar(select(func.count()).select_from(Allocation))
                == (240 - counts["cancelled"]) * 2
            )
            with pytest.raises(ValueError, match="already exists"):
                await seed(db, settings, date(2026, 11, 16))
            assert await db.scalar(select(func.count()).select_from(Appointment)) == 240
            with pytest.raises(ValueError, match="only in development"):
                await seed(
                    db,
                    settings.model_copy(update={"environment": "production"}),
                    date(2026, 11, 16),
                )

    asyncio.run(check())
    client = harness.client()
    response = harness.post(client, "/auth/login", {"email": EMAIL, "password": PASSWORD})
    assert response.status_code == 200, response.text
