from enum import Enum
from typing import Optional
from uuid import UUID

from pydantic import BaseModel


class RowStatus(str, Enum):
    PENDING = "pending"
    CREATED = "created"
    ACTIVATED = "created_and_activated"
    FAILED = "failed"


class BatchStatus(str, Enum):
    PROCESSING = "processing"
    COMPLETED = "completed"
    INCOMPLETE = "incomplete"


class HospitalResult(BaseModel):
    row: int
    hospital_id: Optional[int] = None
    name: str
    status: RowStatus
    error: Optional[str] = None


class BatchResult(BaseModel):
    batch_id: UUID
    status: BatchStatus
    total_hospitals: int
    processed_hospitals: int
    failed_hospitals: int
    processing_time_seconds: float
    batch_activated: bool
    activation_error: Optional[str] = None
    hospitals: list[HospitalResult]


class CsvError(BaseModel):
    row: Optional[int] = None
    message: str


class ValidationResult(BaseModel):
    valid: bool
    total_rows: int
    errors: list[CsvError]
