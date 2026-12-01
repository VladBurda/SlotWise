from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from starlette.requests import Request

from slotwise.auth.dependencies import rate_limit
from slotwise.core.config import Settings


@pytest.mark.asyncio
async def test_public_slugs_share_bounded_route_bucket() -> None:
    redis = SimpleNamespace(execute_command=AsyncMock(return_value=1))
    app = SimpleNamespace(state=SimpleNamespace(settings=Settings(), redis=redis))
    for slug in ("demo", "another-nonexistent-slug"):
        request = Request(
            {
                "type": "http",
                "app": app,
                "path": f"/public/{slug}",
                "route": SimpleNamespace(path="/public/{slug}"),
                "client": ("127.0.0.1", 1234),
            }
        )
        await rate_limit(request)
    calls = redis.execute_command.call_args_list
    assert calls[0].args[3] == calls[1].args[3]
    assert "another-nonexistent-slug" not in calls[1].args[3]
