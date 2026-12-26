"""The request body for a route that takes a file or raw data."""

from fastapi import Request


async def whole_body(request: Request) -> bytes:
    """`data: bytes = Depends(whole_body)`. Only this waits for the upload, so the route itself is a plain `def` and
    runs in a thread, where its database and picture work holds nobody else up."""
    return await request.body()
