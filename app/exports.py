"""
Excel (.xlsx) export helper for the reports.

Builds a workbook in memory from a column spec + rows and returns it as a Flask
download response, so the report routes stay one-liners.
"""

import io
from datetime import date, datetime
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Font, Alignment
from flask import send_file

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _cell_value(row, key):
    val = row.get(key)
    if isinstance(val, Decimal):
        return float(val)
    if isinstance(val, (date, datetime)):
        return val
    return val


def xlsx_response(filename, sheet_title, columns, rows):
    """
    columns: list of (header, key) tuples.
    rows: list of dict rows.
    Returns a Flask send_file response downloading an .xlsx file.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = (sheet_title or "Report")[:31]

    headers = [c[0] for c in columns]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="left")

    for row in rows:
        ws.append([_cell_value(row, key) for _, key in columns])

    # Reasonable column widths based on header + content length.
    for idx, (header, key) in enumerate(columns, start=1):
        longest = len(str(header))
        for row in rows:
            longest = max(longest, len(str(row.get(key, ""))))
        ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = min(longest + 4, 50)

    ws.freeze_panes = "A2"

    bio = io.BytesIO()
    wb.save(bio)
    bio.seek(0)
    return send_file(bio, as_attachment=True, download_name=filename, mimetype=XLSX_MIME)
