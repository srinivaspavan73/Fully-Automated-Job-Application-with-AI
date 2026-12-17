"""Concurrency-safe Excel (.xlsx) reader and atomic writer powered by openpyxl."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

ILLEGAL_XML_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def sanitize_excel_value(val: Any) -> Any:
    """Remove characters illegal in XML 1.0 before writing to .xlsx."""
    if isinstance(val, str):
        return ILLEGAL_XML_CHARS_RE.sub("", val)
    return val


def read_xlsx_sheets(path: Path) -> dict[str, list[dict[str, str]]]:
    """Read all sheets of an .xlsx file into {sheet_name: [row_dict, ...]}."""
    result: dict[str, list[dict[str, str]]] = {}
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        for name in wb.sheetnames:
            ws = wb[name]
            rows_iter = ws.iter_rows(values_only=True)
            try:
                raw_headers = next(rows_iter)
            except StopIteration:
                result[name] = []
                continue

            headers = [
                str(h).strip() if h is not None and str(h).strip() else f"col_{i}"
                for i, h in enumerate(raw_headers)
            ]
            parsed_rows: list[dict[str, str]] = []
            for row_vals in rows_iter:
                row_dict = {h: "" for h in headers}
                has_val = False
                for idx, val in enumerate(row_vals):
                    if idx < len(headers) and val is not None:
                        s_val = str(val).strip()
                        if s_val:
                            has_val = True
                        row_dict[headers[idx]] = s_val
                if has_val:
                    parsed_rows.append(row_dict)
            result[name] = parsed_rows
    finally:
        wb.close()
    return result


def write_xlsx_atomic(output_path: Path, sheets: list[dict[str, Any]], timeout_sec: float = 5.0) -> Path:
    """Write a native styled .xlsx workbook using a lockfile and atomic temp replacement."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = output_path.with_suffix(output_path.suffix + ".lock")
    tmp_path = output_path.with_name(f".{output_path.stem}.tmp.xlsx")

    deadline = time.monotonic() + timeout_sec
    while True:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            break
        except FileExistsError:
            if time.monotonic() > deadline:
                raise TimeoutError(f"Timed out waiting for workbook lock: {lock_path}")
            time.sleep(0.1)

    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
    header_align = Alignment(horizontal="left", vertical="center", wrap_text=True)

    body_font = Font(name="Calibri", size=11)
    body_align = Alignment(horizontal="left", vertical="top", wrap_text=True)
    num_align = Alignment(horizontal="right", vertical="top")
    thin_side = Side(style="thin", color="D9D9D9")
    thin_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    try:
        wb = Workbook()
        default_ws = wb.active
        wb.remove(default_ws)

        for sheet in sheets:
            ws = wb.create_sheet(title=sheet["name"][:31])
            headers = sheet["headers"]
            rows = sheet["rows"]
            widths = sheet.get("widths", [])

            ws.append([sanitize_excel_value(h) for h in headers])
            ws.row_dimensions[1].height = 24
            for col_idx in range(1, len(headers) + 1):
                cell = ws.cell(row=1, column=col_idx)
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = header_align
                cell.border = thin_border
                if col_idx - 1 < len(widths):
                    ws.column_dimensions[get_column_letter(col_idx)].width = widths[col_idx - 1]

            for r_idx, row in enumerate(rows, start=2):
                ws.append([sanitize_excel_value(v) for v in row])
                ws.row_dimensions[r_idx].height = 28
                for col_idx, val in enumerate(row, start=1):
                    cell = ws.cell(row=r_idx, column=col_idx)
                    cell.font = body_font
                    cell.border = thin_border
                    if isinstance(val, float) and not isinstance(val, bool):
                        cell.number_format = "0.00"
                        cell.alignment = num_align
                    elif isinstance(val, int) and not isinstance(val, bool):
                        cell.alignment = num_align
                    else:
                        cell.alignment = body_align

            ws.freeze_panes = "A2"
            last_col = get_column_letter(max(1, len(headers)))
            last_row = max(1, len(rows) + 1)
            ws.auto_filter.ref = f"A1:{last_col}{last_row}"

        wb.save(tmp_path)
        os.replace(tmp_path, output_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        if lock_path.exists():
            try:
                lock_path.unlink()
            except OSError:
                pass

    return output_path
