"""Reading the Excel and CSV files that a shop brings from its old software."""

import csv
import io
import zipfile
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException, Request
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

MAX_FILE = 5_000_000
MAX_ROWS = 10_000


async def read_file(request: Request, most: int = MAX_FILE) -> bytes:
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > most:
            raise HTTPException(413, f"The file is larger than {most // 1_000_000} MB")
    return bytes(data)


def read_rows(data: bytes, most: int = MAX_ROWS) -> list[tuple]:
    if data.startswith(b"PK"):
        try:
            # A small file can unpack into gigabytes, so look before opening it.
            if sum(f.file_size for f in zipfile.ZipFile(io.BytesIO(data)).infolist()) > 100_000_000:
                raise HTTPException(413, "The Excel file is too large")
            sheet = load_workbook(io.BytesIO(data), read_only=True, data_only=True).worksheets[0]
            rows = []
            for row in sheet.iter_rows(values_only=True, max_col=40):
                rows.append(row)
                if len(rows) > most + 1:
                    break
            return rows
        except (InvalidFileException, zipfile.BadZipFile, KeyError, ValueError, IndexError):
            raise HTTPException(422, "This Excel file could not be read") from None
    try:
        return list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
    except (UnicodeDecodeError, csv.Error):
        raise HTTPException(422, "Use an Excel file (.xlsx) or a CSV file saved as UTF-8") from None


def cell(field: str, value, scale: dict[str, int]):
    """Turn one cell into what the model expects. scale says how many
    of the stored unit make one. Excel stores barcodes and phone numbers as numbers."""
    if field in scale:
        text = str(value).replace(",", "").replace("₹", "").replace("%", "").strip()
        try:
            number = Decimal(text) * scale[field]
        except InvalidOperation:
            raise ValueError(f"'{value}' is not a number") from None
        if not number.is_finite():
            raise ValueError(f"'{value}' is not a number")
        rounded = round(number)
        if abs(number - rounded) > Decimal("0.0001"):
            raise ValueError(f"'{value}' has too many decimal places")
        return rounded
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    if field == "hsn" and isinstance(value, int) and len(text) in (3, 5, 7):
        return "0" + text  # Excel drops the leading zero of codes such as 0402.
    return text
