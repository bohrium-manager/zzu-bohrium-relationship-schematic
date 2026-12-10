#!/usr/bin/env python3
"""Bind native PowerPoint chart cells to literal source rows, without inventing statistics."""
from __future__ import annotations

import argparse
import json
import math
from typing import Any

from common import CHART_SCHEMA, ContractError, normalize_sources, read_json, write_json


def number(raw: Any, owner: str) -> float:
    if isinstance(raw, bool) or isinstance(raw, complex):
        raise ContractError(f"{owner}: source value is not numeric")
    if isinstance(raw, str) and not raw.strip():
        raise ContractError(f"{owner}: missing source value, not zero")
    try:
        value = float(raw)
    except (ValueError, TypeError) as exception:
        raise ContractError(f"{owner}: cannot coerce source value {raw!r} without assuming a meaning") from exception
    if not math.isfinite(value):
        raise ContractError(f"{owner}: NaN/Infinity are not plottable measurements")
    return value


def worksheet_records(source: dict[str, Any], request: dict[str, Any]) -> list[dict[str, Any]]:
    name, header_row = request.get("worksheet"), request.get("header_row")
    if not isinstance(name, str) or not isinstance(header_row, int) or isinstance(header_row, bool) or header_row < 1:
        raise ContractError("XLSX plotting requires an exact worksheet and positive integer header_row")
    sheets = [sheet for sheet in source.get("worksheets", []) if sheet.get("name") == name]
    if len(sheets) != 1:
        raise ContractError(f"Worksheet does not resolve uniquely: {name}")
    headers = [row for row in sheets[0].get("rows", []) if row.get("row_number") == header_row]
    if len(headers) != 1:
        raise ContractError(f"Declared header_row {header_row} is absent")
    mapping = []
    for column, raw in headers[0].get("cells", {}).items():
        if headers[0].get("formulas", {}).get(column + str(header_row)):
            raise ContractError("A formula header requires explicit review; no column identity is guessed from an unevaluated formula")
        if raw is None or not str(raw).strip():
            continue
        mapping.append((column, str(raw)))
    names = [field_name.strip().casefold() for _, field_name in mapping]
    if not mapping or len(names) != len(set(names)):
        raise ContractError("Worksheet headers are empty or ambiguous; do not guess between near-duplicate columns")
    result = []
    for row in sheets[0].get("rows", []):
        if row["row_number"] == header_row:
            continue
        values, cells = {}, {}
        for column, field in mapping:
            address = column + str(row["row_number"])
            formula = row.get("formulas", {}).get(address)
            cached = formula.get("cached_value") if formula else None
            values[field] = cached if formula and cached is not None else None if formula else row.get("cells", {}).get(column)
            cells[field] = {"worksheet": name, "cell": address,
                            "kind": "cached_formula" if formula and cached is not None else "formula_without_cached_result" if formula else "literal",
                            "formula": formula.get("formula") if formula else None}
        result.append({"source_row": row["row_number"], "values": values, "cell_map": cells})
    return result


def cell_value(record: dict[str, Any], field: str) -> Any:
    locator = record.get("cell_map", {}).get(field, {})
    if locator.get("kind") == "formula_without_cached_result":
        raise ContractError(f"{locator.get('worksheet')}!{locator.get('cell')}: formula cached result is missing; this converter does not evaluate source formulas")
    return record["values"].get(field)


def selected_records(source: dict[str, Any], rows: Any, request: dict[str, Any]) -> list[dict[str, Any]]:
    records = worksheet_records(source, request) if source.get("document_type") == "xlsx" else source.get("records") or []
    if not records:
        raise ContractError(f"{source.get('id')}: no original data records were indexed")
    if rows is not None:
        if not isinstance(rows, list) or not rows or any(not isinstance(row, int) or isinstance(row, bool) for row in rows):
            raise ContractError("source_rows must be a nonempty list of physical source row integers, or omitted to select all rows")
        if len(set(rows)) != len(rows):
            raise ContractError("Duplicated source_rows cannot silently overweight a plotted value")
    wanted = set(rows) if rows is not None else None
    chosen = [record for record in records if wanted is None or record["source_row"] in wanted]
    if not chosen or wanted and len(chosen) != len(wanted):
        raise ContractError("A requested source row is missing or the selected table is empty")
    return chosen


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", required=True)
    parser.add_argument("--request", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        request = read_json(args.request)
        sources = normalize_sources(read_json(args.sources))
        source = sources.get(request.get("source_id"))
        if source is None or source.get("document_type") not in {"csv", "tsv", "json", "xlsx"}:
            raise ContractError("Chart source must be an indexed CSV/TSV/flat-JSON/XLSX table")
        records = selected_records(source, request.get("source_rows"), request)
        chart_type = request.get("type")
        if chart_type not in {"bar", "grouped_bar", "line", "scatter"}:
            raise ContractError("Native editable charts support bar/grouped_bar/line/scatter. A heatmap needs an explicit native-table plan; no flat image chart is substituted.")
        if not isinstance(request.get("unit_y"), str) or not request.get("unit_y").strip():
            raise ContractError("unit_y must be explicitly declared from the source; do not infer units from numbers")
        category = request.get("category_column")
        if not isinstance(category, str):
            raise ContractError("category_column is required and, for scatter, contains source x values")
        raw_categories, x_values = [], []
        for record in records:
            raw = cell_value(record, category)
            if raw is None or str(raw).strip() == "":
                raise ContractError(f"Missing category/x at physical source row {record['source_row']}")
            raw_categories.append(str(raw))
            if chart_type == "scatter":
                x_values.append(number(raw, f"row {record['source_row']} {category}"))
        kinds = {"bar", "grouped_bar", "line", "scatter"}
        series_specs = request.get("series")
        if not isinstance(series_specs, list) or not series_specs:
            raise ContractError("At least one source-bound series is required")
        series, error_specs = [], []
        for spec in series_specs:
            if not isinstance(spec, dict) or not isinstance(spec.get("name"), str) or not spec["name"].strip() or not isinstance(spec.get("column"), str):
                raise ContractError("Each series needs a nonempty name and source column")
            column = spec["column"]
            pairs = [{"source_row": record["source_row"], "raw": cell_value(record, column),
                      "value": number(cell_value(record, column), f"row {record['source_row']} {column}")} for record in records]
            if "cell_map" in records[0]:
                for pair, source_record in zip(pairs, records):
                    pair["cell_map"] = source_record["cell_map"].get(column, {})
            unit_column = spec.get("unit_column")
            if unit_column:
                units = [str(cell_value(record, unit_column)) for record in records]
                if not all(units) or len(set(units)) != 1 or units[0] != request["unit_y"]:
                    raise ContractError(f"{spec['name']}: source units conflict or vary within a single axis")
            record = {"name": spec["name"], "column": column, "unit_column": unit_column, "values": pairs}
            if spec.get("error_column"):
                errors = [number(cell_value(row, spec["error_column"]), f"{spec['error_column']} row {row['source_row']}") for row in records]
                if any(value < 0 for value in errors):
                    raise ContractError("Uncertainty magnitudes must be nonnegative; lower/upper bounds are not interchangeable with magnitudes")
                meaning = spec.get("error_meaning") if isinstance(spec.get("error_meaning"), str) else ""
                if not meaning.strip() or spec.get("error_unit") != request["unit_y"]:
                    raise ContractError("Error-bar meaning and unit must be explicit and compatible with the y axis")
                record["error"] = {"magnitudes": errors, "source_column": spec["error_column"],
                                   "meaning": meaning.strip(), "unit": spec["error_unit"]}
                error_specs.append(record["error"])
            series.append(record)
        if chart_type == "bar" and len(series) != 1:
            raise ContractError("bar has one series; use grouped_bar for multiple series")
        output = {"schema": CHART_SCHEMA, "type": chart_type, "source_id": source["id"], "source_sha256": source["sha256"],
                  "category_column": category, "categories": raw_categories, "x_values": x_values,
                  "unit_y": request["unit_y"], "unit_x": request.get("unit_x"), "series": series,
                  "source_records": records, "source_rows": [record["source_row"] for record in records], "raw_source_row_mapping": True,
                  "assumptions": ["one source row to one plotted category/point", "no automatic aggregation, imputation, normalization or significance inference"],
                  "statistics_summary": "Values and uncertainty are plotted as provided. No error-bar meaning, p value, confidence interval or causal interpretation is inferred by this conversion check."}
        if source.get("document_type") == "xlsx":
            output["worksheet"] = request["worksheet"]
            output["header_row"] = request["header_row"]
        if chart_type == "scatter" and not request.get("unit_x"):
            raise ContractError("A scatter chart needs explicit source x units, including 'dimensionless' when established")
        write_json(args.out, output)
        print(json.dumps({"chart": str(args.out), "series": len(series), "source_rows": len(records), "status": "source_values_validated"}, ensure_ascii=False))
    except ContractError as error:
        parser.exit(2, f"error: {error}")

if __name__ == "__main__":
    main()
