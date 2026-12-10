#!/usr/bin/env python3
"""Index supplied scientific sources without manufacturing an answer layer."""
from __future__ import annotations

import argparse
import csv
import json
import re
import subprocess
from pathlib import Path

from common import CHART_SCHEMA, SOURCE_SCHEMA, ContractError, file_hash, normal_text, write_json

SUPPORTED = {".pdf", ".md", ".txt", ".csv", ".tsv", ".json", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".pptx", ".xlsx"}


def source_documents(materials_dir: Path) -> list[Path]:
    if not materials_dir.is_dir():
        raise ContractError(f"Materials path is not a directory: {materials_dir}")
    return sorted((path for path in materials_dir.rglob("*")
                   if path.is_file() and not path.is_symlink() and path.suffix.lower() in SUPPORTED
                   and path.relative_to(materials_dir).as_posix() not in {"case.json", "task.json", "work_order.json", "task.md"}),
                  key=lambda path: str(path.relative_to(materials_dir)))


def index_pdf(path: Path) -> dict:
    completed = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, timeout=120)
    if completed.returncode:
        raise ContractError(f"pdftotext failed for {path.name}; encrypted or unsupported PDF. Exit={completed.returncode}")
    try:
        text = completed.stdout.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ContractError(f"PDF text output was not UTF-8: {path.name}") from error
    pages = text.split("\f")
    if pages and not pages[-1].strip():
        pages.pop()
    return {"extraction": {"tool": "pdftotext -layout", "ocr_applied": False},
            "pages": [{"page": number, "text": content.rstrip("\n")} for number, content in enumerate(pages, 1)],
            "empty_text_pages": [i for i, page in enumerate(pages, 1) if not normal_text(page)],
            "limits": "OCR was not inferred or applied. Empty/scanned pages require the supplied OCR tool and a separately identified, provenance-linked text index."}


def index_table(path: Path) -> dict:
    if path.suffix.lower() == ".json":
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        records = value if isinstance(value, list) else None
        if not records or not all(isinstance(row, dict) for row in records):
            raise ContractError(f"Only a flat nonempty JSON array of records is supported: {path.name}")
        fields: list[str] = []
        for row in records:
            for field in row:
                if field not in fields:
                    fields.append(field)
        return {"fields": fields, "records": [{"source_row": number, "values": row} for number, row in enumerate(records, 1)]}
    delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        if not reader.fieldnames or len(reader.fieldnames) != len(set(reader.fieldnames)):
            raise ContractError(f"CSV/TSV header missing or repeated: {path.name}")
        records = []
        for row in reader:
            records.append({"source_row": reader.line_num, "values": row})
        return {"fields": reader.fieldnames, "records": records}


def index_workbook(path: Path) -> dict:
    try:
        from openpyxl import load_workbook
    except ImportError as error:
        raise ContractError("XLSX input requires openpyxl; install requirements.txt") from error
    try:
        literal = load_workbook(path, read_only=True, data_only=False, keep_links=False)
        cached = load_workbook(path, read_only=True, data_only=True, keep_links=False)
    except Exception as error:
        raise ContractError(f"Workbook cannot be read as a valid XLSX: {path.name}: {type(error).__name__}: {error}") from error
    def serialize(value):
        if value is None or isinstance(value, (str, int, float, bool)):
            return value
        return value.isoformat() if hasattr(value, "isoformat") else str(value)
    worksheets = []
    try:
        for name in literal.sheetnames:
            sheet, read_cache = literal[name], cached[name]
            maximum_row, maximum_column = sheet.max_row or 0, sheet.max_column or 0
            raw_rows = sheet.iter_rows(min_row=1, max_row=maximum_row, min_col=1, max_col=maximum_column)
            cache_rows = read_cache.iter_rows(min_row=1, max_row=maximum_row, min_col=1, max_col=maximum_column)
            records = []
            for cells, cached_cells in zip(raw_rows, cache_rows):
                entries, formulas = {}, {}
                for cell, stored in zip(cells, cached_cells):
                    if cell.value is None:
                        continue
                    address = cell.column_letter
                    entries[address] = serialize(cell.value)
                    if cell.data_type == "f":
                        formulas[cell.coordinate] = {"formula": str(cell.value), "cached_value": serialize(stored.value)}
                if entries or formulas:
                    records.append({"row_number": cells[0].row, "cells": entries, "formulas": formulas})
            worksheets.append({"name": name, "rows": records})
    finally:
        literal.close()
        cached.close()
    return {"worksheets": worksheets, "use": "Source-bounded spreadsheet data with worksheet and physical row locators",
            "formula_policy": "Do not recalculate formulas. A numerical chart can only use a cached result; the source header row and worksheet must be explicitly declared."}


def make_index(materials_dir: str, output: str) -> dict:
    root = Path(materials_dir).expanduser().resolve()
    if not Path(output).resolve().is_relative_to(root.parent):
        raise ContractError("Index output must be inside the material root's parent/work area")
    index = {"schema": SOURCE_SCHEMA, "root": str(root), "sources": [], "limits": []}
    for path in source_documents(root):
        suffix = path.suffix.lower()
        source = {"id": path.relative_to(root).as_posix(), "path": path.relative_to(root).as_posix(),
                  "sha256": file_hash(path), "document_type": suffix.removeprefix(".")}
        if suffix == ".pdf":
            source.update(index_pdf(path))
            if source["empty_text_pages"]:
                index["limits"].append(f"{source['id']}: pages {source['empty_text_pages']} lack an extracted text layer")
        elif suffix in {".txt", ".md"}:
            text = path.read_text(encoding="utf-8-sig")
            if not normal_text(text):
                raise ContractError(f"Text source is empty: {path.name}")
            source["text"] = text
        elif suffix in {".csv", ".tsv"}:
            source.update(index_table(path))
            if not source["records"]:
                index["limits"].append(f"{source['id']}: contains no data records")
        elif suffix == ".json":
            value = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(value, list) or isinstance(value, dict) and isinstance(value.get("records"), list):
                records = value if isinstance(value, list) else value["records"]
                if not records or not all(isinstance(row, dict) for row in records):
                    raise ContractError(f"JSON chart data must be a flat nonempty record list: {path.name}")
                fields = []
                for row in records:
                    for field in row:
                        if field not in fields:
                            fields.append(field)
                source.update({"fields": fields, "records": [{"source_row": number, "values": row} for number, row in enumerate(records, 1)]})
                if not source["records"]:
                    index["limits"].append(f"{source['id']}: contains no data records")
            else:
                source["text"] = path.read_text(encoding="utf-8-sig")
                source["limits"] = "Structured JSON text is preserved verbatim with character-offset locators; no scientific answer structure is inferred."
        elif suffix == ".pptx":
            source["use"] = "starting_deck_or_template; validate with template_audit.py, not as a paper text layer"
        elif suffix == ".xlsx":
            source.update(index_workbook(path))
            if not any(sheet["rows"] for sheet in source["worksheets"]):
                index["limits"].append(f"{source['id']}: no worksheet cells with row locators were available")
        else:
            source["use"] = "original visual material; cite the page/region and do not reinterpret a schematic as measurement"
        index["sources"].append(source)
    if not index["sources"]:
        raise ContractError(f"No supported scientific materials found under {root}")
    write_json(output, index)
    return {"index": str(Path(output).resolve()), "sources": len(index["sources"]), "limits": index["limits"]}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--materials", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(make_index(args.materials, args.out), ensure_ascii=False, indent=2))
    except ContractError as error:
        parser.exit(2, f"error: {error}")

if __name__ == "__main__":
    main()
