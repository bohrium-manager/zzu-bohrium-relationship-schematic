#!/usr/bin/env python3
"""Validate a source-referencing chart specification and build its data map."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

from common import CHART_SCHEMA_VERSION as SCHEMA_VERSION, dump_json, finite_number, issue, load_json, norm_text, utc_now

CHART_TYPES = {"bar", "grouped_bar", "line", "scatter", "heatmap"}


def nice_number(value: float, do_round: bool) -> float:
    if value <= 0:
        return 1.0
    exponent = math.floor(math.log10(value))
    fraction = value / (10 ** exponent)
    if do_round:
        nice = 1 if fraction < 1.5 else 2 if fraction < 3 else 5 if fraction < 7 else 10
    else:
        nice = 1 if fraction <= 1 else 2 if fraction <= 2 else 5 if fraction <= 5 else 10
    return nice * (10 ** exponent)


def numeric_domain(values: list[float], field: dict[str, Any], include_zero: bool) -> dict[str, float]:
    explicit = field.get("domain")
    if explicit is not None:
        if not isinstance(explicit, list) or len(explicit) != 2:
            raise ValueError("domain must be [min, max]")
        low, high = finite_number(explicit[0]), finite_number(explicit[1])
        if low is None or high is None or high <= low:
            raise ValueError("domain must contain two finite values with max > min")
        step = nice_number((high - low) / 5, True)
        return {"min": low, "max": high, "step": step}
    low, high = min(values), max(values)
    if include_zero:
        low, high = min(0.0, low), max(0.0, high)
    if low == high:
        pad = max(1.0, abs(low) * 0.1)
        low, high = low - pad, high + pad
    else:
        pad = (high - low) * 0.05
        low, high = low - pad, high + pad
        if include_zero:
            low, high = min(0.0, low), max(0.0, high)
    step = nice_number((high - low) / 5, True)
    low = math.floor(low / step) * step
    high = math.ceil(high / step) * step
    return {"min": low, "max": high, "step": step}


def ticks(domain: dict[str, float]) -> list[float]:
    count = int(round((domain["max"] - domain["min"]) / domain["step"]))
    if count > 100:
        return [domain["min"], domain["max"]]
    return [domain["min"] + index * domain["step"] for index in range(count + 1)]


def get_table(spec: dict[str, Any], index: dict[str, Any]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    errors: list[dict[str, Any]] = []
    source = spec.get("source", {})
    matches = [row for row in index.get("tables", []) if source.get("path") in {row.get("path"), row.get("input_path")}]
    if len(matches) != 1:
        return None, [issue("source_not_unique", f"Expected exactly one indexed table for {source.get('path')!r}, found {len(matches)}", "source.path")]
    table = matches[0]
    if table.get("status") != "ok":
        errors.append(issue("source_status", f"Source table status is {table.get('status')}", "source.path"))
    if source.get("sha256") != table.get("sha256"):
        errors.append(issue("source_hash_mismatch", "Specification hash differs from the actual indexed data", "source.sha256"))
    return table, errors


def build_prepared(spec: dict[str, Any], index: dict[str, Any]) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    chart_type = spec.get("chart_type")
    if spec.get("schema_version") != SCHEMA_VERSION:
        errors.append(issue("schema_version", f"Expected {SCHEMA_VERSION}", "schema_version"))
    if not spec.get("case_id"):
        errors.append(issue("case_id_missing", "case_id is required", "case_id"))
    if not norm_text(spec.get("title")):
        errors.append(issue("title_missing", "A non-empty title is required", "title"))
    if chart_type not in CHART_TYPES:
        errors.append(issue("chart_type", f"Supported types: {sorted(CHART_TYPES)}", "chart_type"))
        chart_type = "bar"
    table, source_errors = get_table(spec, index)
    errors.extend(source_errors)
    encoding = spec.get("encoding") if isinstance(spec.get("encoding"), dict) else {}
    required = ["x", "y"] + (["value"] if chart_type == "heatmap" else [])
    if chart_type == "heatmap" and encoding.get("series"):
        errors.append(issue("heatmap_series", "Heatmap uses x/y/value and does not accept a series encoding"))
    for name in required:
        field = encoding.get(name)
        if not isinstance(field, dict) or not field.get("field"):
            errors.append(issue("encoding_missing", f"{name}.field is required", f"encoding.{name}"))
    if table is None:
        return {"ok": False, "errors": errors, "warnings": warnings, "marks": [], "mapping": [], "incomplete": True}
    headers = set(table.get("headers", []))
    for name in required + (["series", "error"] if encoding.get("series") or encoding.get("error") else []):
        field = encoding.get(name)
        if isinstance(field, dict) and field.get("field") and field["field"] not in headers:
            errors.append(issue("source_column_missing", field["field"], f"encoding.{name}.field"))
    x_def = encoding.get("x", {})
    y_def = encoding.get("y", {})
    series_def = encoding.get("series") if isinstance(encoding.get("series"), dict) else None
    error_def = encoding.get("error") if isinstance(encoding.get("error"), dict) else None
    value_def = encoding.get("value") if isinstance(encoding.get("value"), dict) else None
    x_type = x_def.get("type", "category" if chart_type in {"bar", "grouped_bar", "heatmap"} else "number")
    if x_type not in {"category", "number"}:
        errors.append(issue("x_type", x_type, "encoding.x.type"))
    if chart_type in {"bar", "grouped_bar", "heatmap"} and x_type != "category":
        errors.append(issue("x_type_semantics", "Bar and heatmap x encoding must be categorical", "encoding.x.type"))
    if error_def and not norm_text(error_def.get("meaning")):
        warnings.append(issue("error_meaning_missing", "Error field is plotted but its source-defined meaning is not specified", "encoding.error.meaning"))
    for name, field in (("x", x_def), ("y", y_def), ("value", value_def)):
        if field and field.get("unit") and field.get("label") and str(field["unit"]) not in str(field["label"]):
            warnings.append(issue("unit_not_in_label", f"Unit {field['unit']!r} is not visible in label {field['label']!r}", f"encoding.{name}.label"))

    rows = table.get("rows", [])
    filters = spec.get("filters", [])
    if not isinstance(filters, list):
        errors.append(issue("filters_shape", "filters must be a list", "filters"))
        filters = []
    selected = []
    for row in rows:
        values = row.get("values", {})
        keep = True
        for pos, rule in enumerate(filters):
            if not isinstance(rule, dict) or rule.get("field") not in headers:
                errors.append(issue("filter_field", f"Invalid filter at index {pos}", f"filters[{pos}]"))
                keep = False
                continue
            actual = values.get(rule["field"])
            operation = rule.get("op", "eq")
            if operation == "eq":
                keep = keep and norm_text(actual) == norm_text(rule.get("value"))
            elif operation == "in":
                keep = keep and norm_text(actual) in {norm_text(v) for v in rule.get("value", [])}
            elif operation == "not_empty":
                keep = keep and norm_text(actual) != ""
            else:
                errors.append(issue("filter_operator", str(operation), f"filters[{pos}].op"))
                keep = False
        if keep:
            selected.append(row)
    if not selected:
        errors.append(issue("selected_rows_empty", "No source rows survive the declared filters"))

    marks: list[dict[str, Any]] = []
    mapping: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen_bars: set[tuple[str, str]] = set()
    for row in selected:
        values = row.get("values", {})
        source_row = row.get("source_row")
        pointer = f"{table['path']}#{row.get('locator')}"
        raw_x = values.get(x_def.get("field"))
        raw_y = values.get(y_def.get("field"))
        series = norm_text(values.get(series_def.get("field"))) if series_def else "series"
        y_num = finite_number(raw_y) if chart_type != "heatmap" else None
        x_num = finite_number(raw_x) if x_type == "number" else None
        x_cat = norm_text(raw_x) if x_type == "category" else None
        reasons = []
        if chart_type != "heatmap" and y_num is None:
            reasons.append("y_missing_or_non_numeric")
        if x_type == "number" and x_num is None:
            reasons.append("x_missing_or_non_numeric")
        if x_type == "category" and not x_cat:
            reasons.append("x_category_empty")
        if series_def and not series:
            reasons.append("series_empty")
        y_cat = None
        value_num = None
        raw_value = None
        if chart_type == "heatmap":
            y_cat = norm_text(raw_y)
            raw_value = values.get(value_def.get("field"))
            value_num = finite_number(raw_value)
            if not y_cat:
                reasons.append("heatmap_y_category_empty")
            if value_num is None:
                reasons.append("value_missing_or_non_numeric")
        if reasons:
            skipped.append(issue("row_not_plotted", ", ".join(reasons), pointer, source_row=source_row))
            warnings.append(issue("row_not_plotted", ", ".join(reasons), pointer, source_row=source_row))
            continue
        raw_error = values.get(error_def.get("field")) if error_def else None
        error_num = finite_number(raw_error) if error_def else None
        if error_def and error_num is None:
            warnings.append(issue("error_value_unavailable", "Mark retained but its error bar is omitted because the selected source value is not numeric", pointer, source_row=source_row))
        if error_num is not None and error_num < 0:
            errors.append(issue("negative_error", "Error-bar magnitude cannot be negative", pointer, source_row=source_row))
        if chart_type in {"bar", "grouped_bar"}:
            key = (str(x_cat), series)
            if key in seen_bars:
                errors.append(issue("duplicate_bar_key", f"Duplicate category/series at {pointer}; pre-aggregation is outside this Skill", pointer))
            seen_bars.add(key)
        mark = {
            "id": f"mark-r{source_row}", "source_row": source_row, "locator": row.get("locator"),
            "x": x_num if x_type == "number" else x_cat, "x_raw": raw_x, "y": y_cat if chart_type == "heatmap" else y_num,
            "y_raw": raw_y, "series": series, "error": error_num, "error_raw": raw_error,
            "value": value_num, "value_raw": raw_value,
        }
        marks.append(mark)
        map_row = {
            "mark_id": mark["id"], "source": table["path"], "source_sha256": table["sha256"],
            "source_row": source_row, "locator": row.get("locator"),
            "series": series if series_def else None,
            "fields": {
                "x": {"field": x_def.get("field"), "raw_value": raw_x, "parsed_value": mark["x"]},
                "y": {"field": y_def.get("field"), "raw_value": raw_y, "parsed_value": mark["y"]},
            },
        }
        if series_def:
            map_row["fields"]["series"] = {"field": series_def.get("field"), "raw_value": values.get(series_def.get("field")), "parsed_value": series}
        if error_def:
            map_row["fields"]["error"] = {"field": error_def.get("field"), "raw_value": raw_error, "parsed_value": error_num, "meaning": error_def.get("meaning")}
        if value_def:
            map_row["fields"]["value"] = {"field": value_def.get("field"), "raw_value": raw_value, "parsed_value": value_num}
        mapping.append(map_row)
    if not marks:
        errors.append(issue("valid_marks_empty", "No valid marks can be generated from the selected source rows"))

    def ordered(values: list[str], requested: Any, path: str) -> list[str]:
        observed = list(dict.fromkeys(values))
        if requested is None:
            return observed
        if not isinstance(requested, list) or not all(isinstance(v, str) for v in requested):
            errors.append(issue("order_shape", "Order must be a list of source category strings", path))
            return observed
        missing = sorted(set(observed) - set(requested))
        if missing:
            errors.append(issue("order_missing_category", f"Declared order omits selected categories: {missing}", path))
        return requested

    categories = ordered([str(mark["x"]) for mark in marks], x_def.get("categories"), "encoding.x.categories") if x_type == "category" else []
    y_categories = ordered([str(mark["y"]) for mark in marks], y_def.get("categories"), "encoding.y.categories") if chart_type == "heatmap" else []
    series_values = ordered([mark["series"] for mark in marks], series_def.get("order"), "encoding.series.order") if series_def else (["series"] if chart_type != "heatmap" else [])
    if len(series_values) > 8:
        errors.append(issue("series_palette", "More than 8 series require an explicit reviewed palette extension"))
    x_domain = numeric_domain([mark["x"] for mark in marks], x_def, False) if x_type == "number" and marks else None
    if chart_type == "heatmap":
        y_domain = None
        value_domain = numeric_domain([mark["value"] for mark in marks], value_def or {}, False) if marks else None
    else:
        values = [mark["y"] for mark in marks]
        for mark in marks:
            if mark["error"] is not None:
                values.extend([mark["y"] - mark["error"], mark["y"] + mark["error"]])
        y_domain = numeric_domain(values, y_def, chart_type in {"bar", "grouped_bar"}) if marks else None
        value_domain = None
    for axis, domain, values in (("x", x_domain, [mark["x"] for mark in marks] if x_type == "number" else []), ("y", y_domain, [mark["y"] for mark in marks] if chart_type != "heatmap" else []), ("value", value_domain, [mark["value"] for mark in marks] if chart_type == "heatmap" else [])):
        if domain:
            outside = [value for value in values if value < domain["min"] - 1e-12 or value > domain["max"] + 1e-12]
            if outside:
                errors.append(issue("out_of_domain", f"Selected {axis} domain excludes source values; refusing silent clipping", f"encoding.{axis}.domain", values=outside[:20]))
    return {
        "ok": not errors, "errors": errors, "warnings": warnings,
        "incomplete": bool(skipped), "skipped_rows": skipped, "marks": marks, "mapping": mapping,
        "x_type": x_type, "categories": categories, "y_categories": y_categories,
        "series": series_values, "x_domain": x_domain, "y_domain": y_domain, "value_domain": value_domain,
        "x_ticks": ticks(x_domain) if x_domain else [], "y_ticks": ticks(y_domain) if y_domain else [],
        "value_ticks": ticks(value_domain) if value_domain else [],
        "source": {"path": table.get("path"), "input_path": table.get("input_path"), "sha256": table.get("sha256"), "version": table.get("version")},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chart")
    parser.add_argument("--index", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    prepared = build_prepared(load_json(args.chart), load_json(args.index))
    report = {"schema_version": "graphical-abstract-chart-check/v1", "checked_at_utc": utc_now(), "chart": str(Path(args.chart).resolve()), "data_index": str(Path(args.index).resolve()), **prepared}
    dump_json(args.out, report)
    print(json.dumps({"ok": report["ok"], "incomplete": report["incomplete"], "marks": len(report["marks"]), "errors": report["errors"], "warnings": report["warnings"]}, ensure_ascii=False, indent=2))
    return 1 if not report["ok"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
