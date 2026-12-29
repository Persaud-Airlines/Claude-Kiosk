"""CSV downloads that open correctly, and safely, in Excel and Google Sheets."""
from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Sequence
from datetime import date

from fastapi import Response


def safe_cell(value) -> str:
    """Spreadsheet programs run cells that start with these characters as formulas."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def csv_response(name: str, header: Sequence[str], rows: Iterable[Sequence]) -> Response:
    buf = io.StringIO()
    out = csv.writer(buf)
    out.writerow(header)
    out.writerows([safe_cell(c) for c in row] for row in rows)
    filename = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-") or "export"
    # The byte-order mark makes Excel read accented names correctly.
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename}-{date.today().isoformat()}.csv"'})
