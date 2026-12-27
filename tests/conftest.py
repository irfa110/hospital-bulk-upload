import asyncio
import json
from collections import defaultdict

import httpx
import pytest

from app.directory import HospitalDirectory
from app.main import app
from app.service import BulkService


class FakeDirectory:
    """In-memory stand-in for the Hospital Directory API.

    `failures` maps a hospital name, "list" or "activate" to the outcomes of its
    next calls: a status code, "timeout", or "timeout_after_save".
    """

    def __init__(self):
        self.hospitals = []
        self.failures = defaultdict(list)
        self.calls = []
        self.delay = 0
        self.in_flight = 0
        self.max_in_flight = 0

    async def __call__(self, request):
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(self.delay)
            return self.respond(request)
        finally:
            self.in_flight -= 1

    def respond(self, request):
        if request.method == "POST":
            body = json.loads(request.content)
            return self.reply(request, body["name"], lambda: self.save(body))

        batch_id = request.url.path.split("/")[3]
        found = [h for h in self.hospitals if h["creation_batch_id"] == batch_id]
        if request.method == "PATCH":
            return self.reply(request, "activate", lambda: self.activate(found))
        return self.reply(request, "list", lambda: found)

    def reply(self, request, key, action):
        self.calls.append(key)
        outcome = self.failures[key].pop(0) if self.failures[key] else None
        if outcome == "timeout_after_save":
            action()
        if outcome in ("timeout", "timeout_after_save"):
            raise httpx.ReadTimeout("timed out", request=request)
        if outcome:
            return httpx.Response(outcome)

        result = action()
        if isinstance(result, int):
            return httpx.Response(result)
        return httpx.Response(200, json=result) if result else httpx.Response(404)

    def save(self, body):
        hospital = {"id": len(self.hospitals) + 1, "active": False, **body}
        self.hospitals.append(hospital)
        return hospital

    def activate(self, found):
        if any(h["active"] for h in found):
            return 400
        for hospital in found:
            hospital["active"] = True
        return {"activated": len(found)} if found else None


@pytest.fixture
def directory():
    return FakeDirectory()


@pytest.fixture
async def service(directory):
    transport = httpx.MockTransport(directory)
    async with httpx.AsyncClient(transport=transport, base_url="http://fake") as client:
        yield BulkService(HospitalDirectory(client, 5), retry_delay=0)


@pytest.fixture
async def api(service):
    app.state.service = service
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
