#!/usr/bin/env python3
"""Index actual CSV/TSV/JSON/XLSX data with stable source row locators."""
from __future__ import annotations

import argparse
import csv
import importlib.util
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from common import dump_json, issue, load_json, sha256_file, utc_now


def delimited(path: Path) -> tuple[list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    text = path.read_text(encoding="utf-8-sig", errors="strict")
    suffix = path.suffix.lower()
    try:
        dialect = csv.Sniffer().sniff(text[:8192], delimiters=",\t;") if suffix not in {".csv", ".tsv"} else csv.excel_tab if suffix == ".tsv" else csv.excel
    except csv.Error:
        dialect = csv.excel_tab if suffix == ".tsv" else csv.excel
    reader = csv.DictReader(text.splitlines(), dialect=dialect)
    headers = list(reader.fieldnames or [])
    rows: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    if not headers or any(header is None or not str(header).strip() for header in headers):
        errors.append(issue("headers_invalid", "A non-empty first-row header is required"))
    for values in reader:
        values.pop(None, None)
        rows.append({"source_row": reader.line_num, "locator": f"row={reader.line_num}", "values": {str(key): value for key, value in values.items() if key is not None}})
    if not rows:
        errors.append(issue("data_rows_empty", "No data rows found"))
    return headers, rows, errors


def json_table(path: Path) -> tuple[list[str], list[dict[str, Any]], list[dict[str, Any]]]:
    data = load_json(path)
    if isinstance(data, dict):
        for key in ("records", "data", "items", "rows"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
    if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
        return [], [], [issue("json_shape", "Expected a list of flat objects or an object containing records/data/items/rows")]
    headers = list(dict.fromkeys(str(key) for row in data for key in row))
    rows = [{"source_row": index, "locator": f"record={index}", "values": {str(key): value for key, value in row.items()}} for index, row in enumerate(data, 1)]
    return headers, rows, [] if rows else [issue("data_rows_empty", "No JSON records found")]


def xlsx_table(path: Path) -> tuple[list[str], list[dict[str, Any]], list[dict[str, Any]], str | None]:
    if importlib.util.find_spec("openpyxl") is None:
        return [], [], [issue("xlsx_dependency", "openpyxl is required for actual XLSX input")], None
    from openpyxl import load_workbook
    workbook = load_workbook(path, read_only=True, data_only=True)
    sheet = workbook[workbook.sheetnames[0]]
    iterator = sheet.iter_rows(values_only=True)
    try:
        header_row = next(iterator)
    except StopIteration:
        return [], [], [issue("data_rows_empty", "The first XLSX sheet is empty")], sheet.title
    headers = [str(value).strip() if value is not None else "" for value in header_row]
    rows = [{"source_row": index, "locator": f"{sheet.title}!row={index}", "values": dict(zip(headers, values))} for index, values in enumerate(iterator, 2)]
    errors = [] if all(headers) else [issue("headers_invalid", "XLSX first-row headers must be non-empty")]
    return headers, rows, errors, sheet.title


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", default=[], help="Actual data file; repeatable")
    parser.add_argument("--out")
    parser.add_argument("--check-env", action="store_true")
    args = parser.parse_args()
    if args.check_env:
        print(json.dumps({"python": sys.version.split()[0], "openpyxl": importlib.util.find_spec("openpyxl") is not None, "cairosvg": importlib.util.find_spec("cairosvg") is not None, "libreoffice": shutil.which("libreoffice"), "pdftoppm": shutil.which("pdftoppm"), "fc-match": shutil.which("fc-match")}, indent=2))
        return 0
    if not args.input or not args.out:
        parser.error("--input and --out are required unless --check-env is used")
    tables = []
    for raw in args.input:
        path = Path(raw).resolve()
        record: dict[str, Any] = {"path": path.name, "input_path": str(path), "format": path.suffix.lower(), "status": "pending", "headers": [], "rows": [], "errors": [], "version": None}
        try:
            if not path.is_file():
                raise FileNotFoundError(path)
            record["sha256"] = sha256_file(path)
            record["size_bytes"] = path.stat().st_size
            suffix = path.suffix.lower()
            if suffix in {".csv", ".tsv", ".txt"}:
                headers, rows, errors = delimited(path)
                sheet = None
            elif suffix == ".json":
                headers, rows, errors = json_table(path)
                sheet = None
            elif suffix in {".xlsx", ".xlsm"}:
                headers, rows, errors, sheet = xlsx_table(path)
            else:
                raise ValueError("Unsupported data format; use actual CSV, TSV, JSON records, or XLSX")
            record.update(headers=headers, rows=rows, errors=errors, sheet=sheet, status="ok" if not errors else "error", row_count=len(rows))
        except Exception as exc:
            record["status"] = "error"
            record["errors"].append(issue("source_read_failed", f"{type(exc).__name__}: {exc}"))
        tables.append(record)
    report = {"schema_version": "graphical-abstract-data-index/v1", "created_at_utc": utc_now(), "tables": tables, "summary": {"tables": len(tables), "rows": sum(len(row["rows"]) for row in tables), "errors": sum(row["status"] == "error" for row in tables)}}
    dump_json(args.out, report)
    print(json.dumps({"out": str(Path(args.out).resolve()), "summary": report["summary"], "tables": [{"path": row["path"], "status": row["status"], "rows": len(row["rows"]), "headers": row["headers"], "errors": row["errors"]} for row in tables]}, ensure_ascii=False, indent=2))
    return 1 if report["summary"]["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
