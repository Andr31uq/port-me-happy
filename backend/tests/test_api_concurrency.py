"""The API under simultaneous requests (several dashboard tabs, or a page that loads while another one polls)."""

from __future__ import annotations

import asyncio
from collections import Counter

import httpx

from api.main import app

from .test_api_routes import api_db  # noqa: F401 - pytest fixture

PATHS = ["/api/mentions", "/api/retention?brand=orange", "/api/geo", "/api/migrations", "/api/matrix", "/api/overview"]


def test_simultaneous_requests(api_db):  # noqa: F811
    async def run() -> Counter:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            responses = await asyncio.gather(*(client.get(path) for path in PATHS * 25))
        return Counter(r.status_code for r in responses)

    assert asyncio.run(run()) == {200: len(PATHS) * 25}
