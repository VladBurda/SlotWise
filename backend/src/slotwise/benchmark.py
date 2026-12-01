"""Read-only measurements against the local synthetic demo, never a production load test."""

import argparse
import asyncio
import json
import platform
import statistics
from datetime import date
from time import perf_counter
from types import SimpleNamespace
from typing import Any

from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from starlette.requests import Request

from slotwise.auth.dependencies import Identity
from slotwise.auth.models import Session, User
from slotwise.business.models import Location
from slotwise.core.config import Settings
from slotwise.demo import EMAIL, SLUG
from slotwise.scheduling.analytics import AnalyticsQuery
from slotwise.scheduling.analytics_routes import report
from slotwise.scheduling.bookings import BookingService
from slotwise.tenants.models import Workspace


async def benchmark(start: date, end: date) -> dict[str, Any]:
    settings = Settings()
    if settings.environment != "development":
        raise ValueError("Benchmark requires a local development demo")
    engine = create_async_engine(settings.database_url.get_secret_value())
    statements: list[str] = []

    def capture(
        conn: Any, cursor: Any, statement: str, params: Any, context: Any, many: bool
    ) -> None:
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", capture)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            owner = await db.scalar(select(User).where(User.email == EMAIL))
            workspace = await db.scalar(select(Workspace).where(Workspace.slug == SLUG))
            if owner is None or workspace is None:
                raise ValueError("Seed the local demo first")
            identity = Identity(owner, Session())
            service = BookingService(db, settings, identity)
            locations = list(
                await db.scalars(select(Location).where(Location.workspace_id == workspace.id))
            )
            statements.clear()
            for loc in locations:
                await service.location_view(loc)
            previous = len(statements)
            statements.clear()
            await service.location_views(workspace.id, locations)
            batched = len(statements)
            request = Request(
                {"type": "http", "app": SimpleNamespace(state=SimpleNamespace(settings=settings))}
            )
            samples = []
            queries = []
            for _ in range(10):
                statements.clear()
                started = perf_counter()
                result = await report(
                    workspace.id, AnalyticsQuery(start=start, end=end), request, db, identity
                )
                samples.append(round((perf_counter() - started) * 1000, 3))
                queries.append(len(statements))
            return {
                "python": platform.python_version(),
                "platform": platform.platform(),
                "range": [str(start), str(end)],
                "appointments": result["total"],
                "locations": len(locations),
                "samples_ms": samples,
                "median_ms": statistics.median(samples),
                "max_ms": max(samples),
                "select_counts": queries,
                "schedule_queries_before": previous,
                "schedule_queries_after": batched,
                "scope": "Local service + PostgreSQL; excludes HTTP/TLS/browser; no concurrency",
            }
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    print(json.dumps(asyncio.run(benchmark(args.start, args.end)), indent=2))


if __name__ == "__main__":
    main()
