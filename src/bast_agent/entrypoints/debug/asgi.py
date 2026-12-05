"""Shared ASGI message handling for the local debug console."""

import json
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[Message], Awaitable[None]]


async def serve_lifespan(receive: Receive, send: Send, stop_all: Callable[[], None] | None) -> None:
    """Acknowledge startup and stop local services at shutdown."""
    while True:
        message = await receive()
        if message["type"] == "lifespan.startup":
            await send({"type": "lifespan.startup.complete"})
        elif message["type"] == "lifespan.shutdown":
            if stop_all is not None:
                stop_all()
            await send({"type": "lifespan.shutdown.complete"})
            return


async def read_body(receive: Receive) -> bytes:
    """Read the request body across ASGI messages."""
    chunks: list[bytes] = []
    while True:
        message = await receive()
        if message["type"] != "http.request":
            break
        chunks.append(bytes(message.get("body", b"")))
        if not message.get("more_body", False):
            break
    return b"".join(chunks)


async def respond(send: Send, status: int, content_type: str, body: object) -> None:
    """Send a JSON response with the given status and content type."""
    await respond_bytes(send, status, content_type, json.dumps(body).encode("utf-8"))


async def respond_bytes(send: Send, status: int, content_type: str, body: bytes) -> None:
    """Send the response headers followed by the body."""
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", content_type.encode("ascii"))],
        }
    )
    await send({"type": "http.response.body", "body": body})
