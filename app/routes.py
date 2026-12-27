from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile

from app.config import settings
from app.csv_parser import ParsedCsv, parse_csv
from app.schemas import BatchResult, BatchStatus, ValidationResult
from app.service import Batch, BulkService

router = APIRouter(prefix="/hospitals/bulk", tags=["bulk"])


def get_service(request: Request) -> BulkService:
    return request.app.state.service


async def read_csv(file: UploadFile) -> ParsedCsv:
    content = await file.read(settings.max_csv_bytes + 1)
    if len(content) > settings.max_csv_bytes:
        raise HTTPException(413, "File is too large")
    return parse_csv(content, settings.max_csv_rows)


Service = Annotated[BulkService, Depends(get_service)]
Csv = Annotated[ParsedCsv, Depends(read_csv)]


def find_batch(batch_id: UUID, service: Service) -> Batch:
    batch = service.get(batch_id)
    if batch is None:
        raise HTTPException(404, "Batch not found")
    return batch


ExistingBatch = Annotated[Batch, Depends(find_batch)]


@router.post("", response_model=BatchResult, response_model_exclude_none=True)
async def bulk_create(
    csv: Csv, service: Service, response: Response, background: bool = False
):
    if csv.errors:
        raise HTTPException(422, [e.model_dump(exclude_none=True) for e in csv.errors])

    batch = service.start(csv.rows)
    if background:
        response.status_code = 202
    else:
        await service.wait(batch)
    return batch.to_result()


@router.post("/validate", response_model=ValidationResult)
async def validate(csv: Csv):
    return ValidationResult(
        valid=not csv.errors, total_rows=csv.total_rows, errors=csv.errors
    )


@router.get("/{batch_id}", response_model=BatchResult, response_model_exclude_none=True)
async def get_progress(batch: ExistingBatch):
    return batch.to_result()


@router.post(
    "/{batch_id}/resume", response_model=BatchResult, response_model_exclude_none=True
)
async def resume(
    batch: ExistingBatch,
    service: Service,
    response: Response,
    background: bool = False,
):
    if batch.status == BatchStatus.PROCESSING:
        raise HTTPException(409, "Batch is still processing")
    if batch.status == BatchStatus.COMPLETED:
        return batch.to_result()

    service.resume(batch)
    if background:
        response.status_code = 202
    else:
        await service.wait(batch)
    return batch.to_result()
