import csv
import io
from dataclasses import dataclass, field
from typing import Optional

from app.schemas import CsvError

REQUIRED_COLUMNS = {"name", "address"}
ALLOWED_COLUMNS = REQUIRED_COLUMNS | {"phone"}


@dataclass
class HospitalRow:
    number: int
    name: str
    address: str
    phone: Optional[str]


@dataclass
class ParsedCsv:
    total_rows: int = 0
    rows: list[HospitalRow] = field(default_factory=list)
    errors: list[CsvError] = field(default_factory=list)


def parse_csv(content: bytes, max_rows: int) -> ParsedCsv:
    try:
        text = content.decode("utf-8-sig")
        lines = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except UnicodeDecodeError:
        return _rejected("File must be UTF-8 encoded")
    except csv.Error as exc:
        return _rejected(f"Malformed CSV: {exc}")

    lines = [[cell.strip() for cell in line] for line in lines]
    lines = [line for line in lines if any(line)]
    if not lines:
        return _rejected("File is empty")

    header = [column.lower() for column in lines[0]]
    records = lines[1:]

    header_error = _check_header(header)
    if header_error:
        return _rejected(header_error, len(records))
    if not records:
        return _rejected("File has no hospital rows")
    if len(records) > max_rows:
        return _rejected(
            f"File has {len(records)} hospitals, the maximum is {max_rows}",
            len(records),
        )

    return _parse_records(header, records)


def _rejected(message: str, total_rows: int = 0) -> ParsedCsv:
    return ParsedCsv(total_rows=total_rows, errors=[CsvError(message=message)])


def _check_header(header: list[str]) -> Optional[str]:
    missing = REQUIRED_COLUMNS - set(header)
    if missing:
        return f"Missing columns: {', '.join(sorted(missing))}"
    unknown = set(header) - ALLOWED_COLUMNS
    if unknown:
        return f"Unknown columns: {', '.join(repr(c) for c in sorted(unknown))}"
    if len(header) != len(set(header)):
        return "Header has repeated columns"
    return None


def _parse_records(header: list[str], records: list[list[str]]) -> ParsedCsv:
    result = ParsedCsv(total_rows=len(records))
    seen: dict[tuple[str, str], int] = {}

    for number, record in enumerate(records, start=1):
        if len(record) > len(header):
            message = "Too many values, quote any field that contains a comma"
            result.errors.append(CsvError(row=number, message=message))
            continue

        values = dict(zip(header, record))
        name = values.get("name", "")
        address = values.get("address", "")

        blank = [c for c, v in (("name", name), ("address", address)) if not v]
        if blank:
            message = f"{' and '.join(blank)} cannot be blank"
            result.errors.append(CsvError(row=number, message=message))
            continue

        key = (name.casefold(), address.casefold())
        if key in seen:
            message = f"Duplicate of row {seen[key]}"
            result.errors.append(CsvError(row=number, message=message))
            continue

        seen[key] = number
        phone = values.get("phone") or None
        result.rows.append(HospitalRow(number, name, address, phone))

    return result
