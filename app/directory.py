import asyncio
from typing import Any, Optional
from uuid import UUID

import httpx


class DirectoryError(Exception):
    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code

    @property
    def retryable(self) -> bool:
        code = self.status_code
        return code is None or code == 429 or code >= 500


class HospitalDirectory:
    def __init__(self, client: httpx.AsyncClient, max_concurrent_requests: int):
        self._client = client
        self._slots = asyncio.Semaphore(max_concurrent_requests)

    async def create(
        self, batch_id: UUID, name: str, address: str, phone: Optional[str]
    ) -> int:
        payload = {
            "name": name,
            "address": address,
            "phone": phone,
            "creation_batch_id": str(batch_id),
        }
        hospital = await self._request("POST", "/hospitals/", json=payload)
        try:
            return hospital["id"]
        except (KeyError, TypeError):
            raise DirectoryError("Directory returned an unexpected response")

    async def list_batch(self, batch_id: UUID) -> list[dict]:
        try:
            return await self._request("GET", f"/hospitals/batch/{batch_id}")
        except DirectoryError as exc:
            # The directory answers 404 when nothing has been saved for a batch.
            if exc.status_code == 404:
                return []
            raise

    async def activate(self, batch_id: UUID) -> None:
        await self._request("PATCH", f"/hospitals/batch/{batch_id}/activate")

    async def _request(self, method: str, path: str, **kwargs) -> Any:
        async with self._slots:
            try:
                response = await self._client.request(method, path, **kwargs)
            except httpx.TimeoutException:
                raise DirectoryError("Directory timed out")
            except httpx.RequestError:
                raise DirectoryError("Could not reach the directory")

        if not response.is_success:
            raise DirectoryError(
                f"Directory returned {response.status_code}", response.status_code
            )
        try:
            return response.json()
        except ValueError:
            raise DirectoryError("Directory returned an unexpected response")
