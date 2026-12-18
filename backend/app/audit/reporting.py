from collections.abc import Iterable, Sequence
from datetime import datetime
from enum import Enum
from zoneinfo import ZoneInfo

from fastapi.responses import Response

from app.core.csv_export import export_csv


class SortDirection(str, Enum):
    ASC = "asc"
    DESC = "desc"


def philippine_time(value: datetime | None) -> str:
    return value.astimezone(ZoneInfo("Asia/Manila")).strftime("%Y-%m-%d %H:%M:%S%z") if value else ""


def audit_csv_response(headers: Sequence[str], rows: Iterable[Sequence[object]], filename: str) -> Response:
    return Response(
        export_csv(headers, rows), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )
