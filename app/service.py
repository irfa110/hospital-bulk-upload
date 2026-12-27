import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Optional
from uuid import UUID, uuid4

from app.csv_parser import HospitalRow
from app.directory import DirectoryError, HospitalDirectory
from app.schemas import BatchResult, BatchStatus, HospitalResult, RowStatus

logger = logging.getLogger(__name__)


@dataclass
class Hospital:
    row: HospitalRow
    status: RowStatus = RowStatus.PENDING
    hospital_id: Optional[int] = None
    error: Optional[str] = None

    def mark_created(self, hospital_id: int) -> None:
        self.status = RowStatus.CREATED
        self.hospital_id = hospital_id
        self.error = None

    def mark_pending(self) -> None:
        self.status = RowStatus.PENDING
        self.hospital_id = None


@dataclass
class Batch:
    hospitals: list[Hospital]
    id: UUID = field(default_factory=uuid4)
    status: BatchStatus = BatchStatus.PROCESSING
    activation_error: Optional[str] = None
    started_at: float = 0
    elapsed: float = 0
    task: Optional[asyncio.Task] = None

    def with_status(self, status: RowStatus) -> list[Hospital]:
        return [h for h in self.hospitals if h.status == status]

    def to_result(self) -> BatchResult:
        elapsed = self.elapsed
        if self.status == BatchStatus.PROCESSING:
            elapsed += time.monotonic() - self.started_at

        return BatchResult(
            batch_id=self.id,
            status=self.status,
            total_hospitals=len(self.hospitals),
            processed_hospitals=sum(h.hospital_id is not None for h in self.hospitals),
            failed_hospitals=len(self.with_status(RowStatus.FAILED)),
            processing_time_seconds=round(elapsed, 2),
            batch_activated=self.status == BatchStatus.COMPLETED,
            activation_error=self.activation_error,
            hospitals=[
                HospitalResult(
                    row=h.row.number,
                    hospital_id=h.hospital_id,
                    name=h.row.name,
                    status=h.status,
                    error=h.error,
                )
                for h in self.hospitals
            ],
        )


class BulkService:
    def __init__(
        self,
        directory: HospitalDirectory,
        max_attempts: int = 3,
        retry_delay: float = 1,
        max_stored_batches: int = 500,
    ):
        self._directory = directory
        self._max_attempts = max_attempts
        self._retry_delay = retry_delay
        self._max_stored_batches = max_stored_batches
        self._batches: dict[UUID, Batch] = {}

    def get(self, batch_id: UUID) -> Optional[Batch]:
        return self._batches.get(batch_id)

    def start(self, rows: list[HospitalRow]) -> Batch:
        batch = Batch(hospitals=[Hospital(row) for row in rows])
        self._batches[batch.id] = batch
        self._drop_old_batches()
        self._run(batch)
        return batch

    def resume(self, batch: Batch) -> None:
        for hospital in batch.with_status(RowStatus.FAILED):
            hospital.mark_pending()
        self._run(batch, resuming=True)

    async def wait(self, batch: Batch) -> None:
        # shield keeps the batch going if the client disconnects while waiting.
        await asyncio.shield(batch.task)

    async def finish_running(self) -> None:
        tasks = [b.task for b in self._batches.values() if not b.task.done()]
        await asyncio.gather(*tasks, return_exceptions=True)

    def _drop_old_batches(self) -> None:
        excess = len(self._batches) - self._max_stored_batches
        finished = [
            b.id for b in self._batches.values() if b.status != BatchStatus.PROCESSING
        ]
        for batch_id in finished[: max(excess, 0)]:
            del self._batches[batch_id]

    def _run(self, batch: Batch, resuming: bool = False) -> None:
        batch.status = BatchStatus.PROCESSING
        batch.started_at = time.monotonic()
        batch.task = asyncio.create_task(self._process(batch, resuming))

    async def _process(self, batch: Batch, resuming: bool) -> None:
        activated = False
        try:
            await self._create_hospitals(batch, resuming)
            if len(batch.with_status(RowStatus.CREATED)) == len(batch.hospitals):
                activated = await self._activate(batch)
        finally:
            batch.elapsed += time.monotonic() - batch.started_at
            batch.status = (
                BatchStatus.COMPLETED if activated else BatchStatus.INCOMPLETE
            )
            logger.info("Batch %s finished as %s", batch.id, batch.status.value)

    async def _create_hospitals(self, batch: Batch, resuming: bool) -> None:
        in_sync = await self._sync(batch) if resuming else True

        for attempt in range(self._max_attempts):
            if in_sync:
                pending = batch.with_status(RowStatus.PENDING)
                await asyncio.gather(*(self._create(batch.id, h) for h in pending))
                if not batch.with_status(RowStatus.PENDING):
                    return
            await asyncio.sleep(self._retry_delay * 2**attempt)
            in_sync = await self._sync(batch)

        for hospital in batch.with_status(RowStatus.PENDING):
            hospital.status = RowStatus.FAILED
            hospital.error = hospital.error or "Could not reach the directory"

    async def _create(self, batch_id: UUID, hospital: Hospital) -> None:
        row = hospital.row
        try:
            hospital_id = await self._directory.create(
                batch_id, row.name, row.address, row.phone
            )
        except DirectoryError as exc:
            hospital.error = str(exc)
            if not exc.retryable:
                hospital.status = RowStatus.FAILED
        else:
            hospital.mark_created(hospital_id)

    async def _sync(self, batch: Batch) -> bool:
        """Match our rows to what the directory has saved.

        A create that timed out may still have gone through, so this has to
        succeed before anything is sent again.
        """
        try:
            saved = await self._directory.list_batch(batch.id)
        except DirectoryError as exc:
            logger.warning("Could not check batch %s: %s", batch.id, exc)
            return False

        ids = {(h["name"], h["address"]): h["id"] for h in saved}
        for hospital in batch.hospitals:
            hospital_id = ids.get((hospital.row.name, hospital.row.address))
            if hospital_id is not None:
                hospital.mark_created(hospital_id)
            elif hospital.status == RowStatus.CREATED:
                hospital.mark_pending()
        return True

    async def _activate(self, batch: Batch) -> bool:
        for attempt in range(self._max_attempts):
            if attempt:
                await asyncio.sleep(self._retry_delay * 2 ** (attempt - 1))
            try:
                await self._directory.activate(batch.id)
            except DirectoryError as exc:
                # The directory rejects a second activation, so an earlier call
                # that timed out may be the reason this one failed.
                if not await self._is_active(batch):
                    batch.activation_error = str(exc)
                    if exc.retryable:
                        continue
                    return False

            batch.activation_error = None
            for hospital in batch.hospitals:
                hospital.status = RowStatus.ACTIVATED
            return True
        return False

    async def _is_active(self, batch: Batch) -> bool:
        try:
            saved = await self._directory.list_batch(batch.id)
        except DirectoryError:
            return False
        return len(saved) == len(batch.hospitals) and all(h["active"] for h in saved)
