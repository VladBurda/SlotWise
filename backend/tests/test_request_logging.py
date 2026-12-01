import json
import logging
from types import SimpleNamespace
from uuid import UUID

import pytest
from starlette.types import Message, Receive, Scope, Send

from slotwise.core.logging import JsonFormatter, RequestLoggingMiddleware


@pytest.mark.asyncio
@pytest.mark.parametrize("fail", [False, True])
async def test_request_log_uses_template_and_never_request_secrets(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch, fail: bool
) -> None:
    monkeypatch.setattr(logging.getLogger("slotwise.http"), "handlers", [caplog.handler])
    monkeypatch.setattr(logging.getLogger("slotwise.http"), "propagate", False)

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        scope["route"] = SimpleNamespace(path="/users/{user_id}")
        if fail:
            raise ValueError("private exception content")
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    messages: list[Message] = []

    async def send(message: Message) -> None:
        messages.append(message)

    async def receive() -> Message:
        return {"type": "http.disconnect"}

    scope: Scope = {
        "type": "http",
        "method": "GET",
        "path": "/users/private-name",
        "query_string": b"token=private-token",
        "headers": [(b"x-request-id", b"untrusted-id")],
    }
    with caplog.at_level(logging.INFO, logger="slotwise.http"):
        if fail:
            with pytest.raises(ValueError):
                await RequestLoggingMiddleware(app)(scope, receive, send)
        else:
            await RequestLoggingMiddleware(app)(scope, receive, send)
    record = caplog.records[-1]
    encoded = JsonFormatter().format(record)
    data = json.loads(encoded)
    assert data["route"] == "/users/{user_id}"
    assert data["status"] == (500 if fail else 200)
    assert data["duration_ms"] >= 0
    assert UUID(data["request_id"])
    assert "private" not in encoded and "untrusted" not in encoded
    if not fail:
        assert (b"x-request-id", data["request_id"].encode()) in messages[0]["headers"]
