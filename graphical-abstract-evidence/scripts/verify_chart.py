#!/usr/bin/env python3
"""Independently read SVG geometry back to source values and validate labels."""
from __future__ import annotations

import argparse
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from chart_check import build_prepared
from common import dump_json, finite_number, issue, load_json, norm_text, utc_now

SVG_NS = "http://www.w3.org/2000/svg"


def q(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def text_of(row: ET.Element | None) -> str:
    return norm_text(" ".join(row.itertext())) if row is not None else ""


def close(actual: float, expected: float, scale: float = 1.0) -> bool:
    return math.isclose(actual, expected, rel_tol=1e-9, abs_tol=max(1e-6, abs(scale) * 1e-8))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chart")
    parser.add_argument("--index", required=True)
    parser.add_argument("--svg", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    spec = load_json(args.chart)
    prepared = build_prepared(spec, load_json(args.index))
    errors = list(prepared["errors"])
    warnings = list(prepared["warnings"])
    style = load_json(Path(__file__).resolve().parent.parent / "styles" / "journal.json")
    style.update({key: value for key, value in spec.get("style", {}).items() if key != "series_colors"})
    try:
        root = ET.parse(args.svg).getroot()
    except Exception as exc:
        root = ET.Element(q("svg"))
        errors.append(issue("svg_unreadable", f"{type(exc).__name__}: {exc}"))
    if root.tag != q("svg"):
        errors.append(issue("svg_root", "Root is not SVG"))
    if root.get("data-schema-version") != spec.get("schema_version"):
        errors.append(issue("svg_schema", "SVG schema differs from chart specification"))
    if str(root.get("data-case-id")) != str(spec.get("case_id")):
        errors.append(issue("svg_case", "SVG case_id differs from chart specification"))
    if root.get("data-chart-type") != spec.get("chart_type"):
        errors.append(issue("svg_chart_type", "SVG chart type differs from chart specification"))
    if root.findall(f".//{q('image')}"):
        errors.append(issue("raster_embedded", "Editable data chart must not embed a whole-chart raster"))
    plot = root.find(f".//{q('g')}[@id='plot-area']")
    if plot is None:
        errors.append(issue("plot_area_missing", "plot-area and its scale metadata are required"))
        plot = ET.Element(q("g"))
    def attr_float(name: str) -> float:
        value = finite_number(plot.get(name))
        if value is None:
            raise ValueError(f"Missing/invalid plot numeric attribute {name}")
        return value
    try:
        x0, x1, y0, y1 = (attr_float(f"data-{name}") for name in ("x0", "x1", "y0", "y1"))
        plot_width, plot_height = x1 - x0, y1 - y0
        if plot_width <= 0 or plot_height <= 0:
            raise ValueError("Plot bounds must have positive extent")
    except ValueError as exc:
        errors.append(issue("plot_bounds", str(exc)))
        x0 = x1 = y0 = y1 = 0.0
        plot_width = plot_height = 0.0
    actual_categories = json.loads(plot.get("data-x-categories", "[]"))
    actual_y_categories = json.loads(plot.get("data-y-categories", "[]"))
    if actual_categories != prepared["categories"]:
        errors.append(issue("x_category_order", "SVG category order differs from source-derived specification", expected=prepared["categories"], actual=actual_categories))
    if actual_y_categories != prepared["y_categories"]:
        errors.append(issue("y_category_order", "SVG heatmap row order differs from source-derived specification"))
    domains: dict[str, dict[str, float] | None] = {}
    for axis in ("x", "y", "value"):
        expected = prepared.get(f"{axis}_domain")
        if expected is None:
            domains[axis] = None
            continue
        actual = {name: finite_number(plot.get(f"data-{axis}-{name}")) for name in ("min", "max", "step")}
        if any(value is None for value in actual.values()):
            errors.append(issue("axis_scale_missing", f"Missing valid {axis} scale metadata"))
            domains[axis] = expected
            continue
        actual = {key: float(value) for key, value in actual.items()}
        domains[axis] = actual
        for key in ("min", "max", "step"):
            if not close(actual[key], expected[key], max(1.0, abs(expected[key]))):
                errors.append(issue("axis_scale_changed", f"SVG {axis}.{key} differs from source-derived scale", expected=expected[key], actual=actual[key]))
    def sx(value: Any) -> float:
        if prepared["x_type"] == "number":
            domain = domains["x"]
            return x0 + (float(value) - domain["min"]) / (domain["max"] - domain["min"]) * plot_width
        return x0 + (actual_categories.index(str(value)) + .5) / len(actual_categories) * plot_width
    def sy(value: Any) -> float:
        if spec["chart_type"] == "heatmap":
            return y0 + (actual_y_categories.index(str(value)) + .5) / len(actual_y_categories) * plot_height
        domain = domains["y"]
        return y1 - (float(value) - domain["min"]) / (domain["max"] - domain["min"]) * plot_height
    def inverse_y(pixel: float) -> float:
        domain = domains["y"]
        return domain["min"] + (y1 - pixel) / plot_height * (domain["max"] - domain["min"])

    series_colors = {name: style["palette"][index % len(style["palette"])] for index, name in enumerate(prepared["series"])}
    series_colors.update(spec.get("style", {}).get("series_colors", {}))
    legend = root.find(f".//{q('g')}[@id='layer-legend']")
    try:
        actual_colors = json.loads(legend.get("data-series-colors", "{}")) if legend is not None else {}
    except json.JSONDecodeError:
        actual_colors = {}
    if actual_colors != series_colors:
        errors.append(issue("legend_color_mapping", "Series/color map differs from specification", expected=series_colors, actual=actual_colors))
    legend_items = [text_of(row) for row in root.findall(f".//{q('text')}[@data-role='legend-item']")]
    expected_legend_items = prepared["series"] if spec.get("encoding", {}).get("series") else []
    if legend_items != expected_legend_items:
        errors.append(issue("legend_series_coverage", "Legend items differ from selected source series", expected=expected_legend_items, actual=legend_items))
    for role, expected in (("chart-title", spec.get("title")), ("x-axis-label", spec.get("encoding", {}).get("x", {}).get("label", spec.get("encoding", {}).get("x", {}).get("field"))), ("y-axis-label", spec.get("encoding", {}).get("y", {}).get("label", spec.get("encoding", {}).get("y", {}).get("field")))):
        actual = text_of(root.find(f".//{q('text')}[@data-role='{role}']"))
        if expected and actual != norm_text(expected):
            errors.append(issue("label_mismatch", role, expected=expected, actual=actual))

    category_text = {row.get("data-category"): text_of(row) for row in root.findall(f".//{q('text')}[@data-role='x-tick-label'][@data-category]")}
    if spec["chart_type"] in {"bar", "grouped_bar"}:
        if set(category_text) != set(prepared["categories"]):
            errors.append(issue("category_label_coverage", "Not every source category has a visible independently readable axis label", expected=prepared["categories"], actual=sorted(category_text)))
        for category, text in category_text.items():
            if text.replace(" ", "") != str(category).replace(" ", ""):
                errors.append(issue("category_label_changed", str(category), actual=text))

    mark_elements = [*root.findall(f".//{q('rect')}[@data-mark-id]"), *root.findall(f".//{q('circle')}[@data-mark-id]")]
    actual_marks = {row.get("data-mark-id"): row for row in mark_elements}
    expected_marks = {row["id"]: row for row in prepared["marks"]}
    if len(actual_marks) != len(mark_elements):
        errors.append(issue("duplicate_mark_id", "SVG contains duplicate data-mark-id values"))
    for mark_id in sorted(set(expected_marks) - set(actual_marks)):
        errors.append(issue("mark_missing", mark_id))
    for mark_id in sorted(set(actual_marks) - set(expected_marks)):
        errors.append(issue("mark_extra", mark_id))
    max_value_delta = 0.0
    numeric_checked = 0
    for mark_id, mark in expected_marks.items():
        row = actual_marks.get(mark_id)
        if row is None:
            continue
        for attr, expected in (("data-source", prepared["source"]["path"]), ("data-source-sha256", prepared["source"]["sha256"]), ("data-source-row", str(mark["source_row"])), ("data-series", mark["series"]), ("data-field-x", spec["encoding"]["x"]["field"]), ("data-field-y", spec["encoding"]["y"]["field"])):
            if row.get(attr) != expected:
                errors.append(issue("mark_provenance_mismatch", f"{attr} differs", mark_id, expected=expected, actual=row.get(attr)))
        if norm_text(row.get("data-value-x")) != norm_text(mark["x_raw"]) or norm_text(row.get("data-value-y")) != norm_text(mark["y_raw"]):
            errors.append(issue("mark_raw_value_mismatch", "SVG raw field value differs from actual source row", mark_id))
        kind = row.get("data-geometry")
        if spec["chart_type"] in {"bar", "grouped_bar"}:
            if kind != "bar" or row.tag != q("rect"):
                errors.append(issue("bar_geometry_type", "Expected rect bar", mark_id))
                continue
            top, height = float(row.get("y")), float(row.get("height"))
            recovered = inverse_y(top) if mark["y"] >= 0 else inverse_y(top + height)
            baseline = top + height if mark["y"] >= 0 else top
            if not close(baseline, sy(0), 1.0):
                errors.append(issue("bar_baseline", "Bar does not terminate at zero baseline", mark_id))
            step = plot_width / len(actual_categories)
            group_width = step * .72
            bar_width = group_width / len(prepared["series"])
            expected_x = x0 + actual_categories.index(str(mark["x"])) * step + (step - group_width) / 2 + prepared["series"].index(mark["series"]) * bar_width
            if not close(float(row.get("x")), expected_x, 1.0) or not close(float(row.get("width")), bar_width, 1.0):
                errors.append(issue("bar_category_series_geometry", "Bar x/width does not match category and series mapping", mark_id))
            delta = abs(recovered - mark["y"])
        elif spec["chart_type"] == "heatmap":
            if kind != "heat-cell" or row.tag != q("rect"):
                errors.append(issue("heat_geometry_type", "Expected rect heat cell", mark_id))
                continue
            expected_x = sx(mark["x"]) - plot_width / len(actual_categories) / 2
            expected_y = sy(mark["y"]) - plot_height / len(actual_y_categories) / 2
            if not close(float(row.get("x")), expected_x, 1.0) or not close(float(row.get("y")), expected_y, 1.0):
                errors.append(issue("heat_cell_position", "Heat cell is not at its source category intersection", mark_id))
            if norm_text(row.get("data-value")) != norm_text(mark["value_raw"]) or row.get("data-field-value") != spec["encoding"]["value"]["field"]:
                errors.append(issue("heat_source_value", "Heat cell source value/field mismatch", mark_id))
            ratio = (mark["value"] - domains["value"]["min"]) / (domains["value"]["max"] - domains["value"]["min"])
            bins = root.findall(f".//{q('rect')}[@data-legend-bin]")
            colors = [bin_row.get("fill") for bin_row in sorted(bins, key=lambda item: int(item.get("data-legend-bin")))]
            if colors != style["heatmap_colors"]:
                errors.append(issue("heat_legend_palette", "Rendered heat legend palette differs from style"))
            index = min(len(colors) - 1, max(0, int(ratio * len(colors))))
            if colors and row.get("fill") != colors[index]:
                errors.append(issue("heat_value_color", "Heat cell color does not encode its source value", mark_id, expected=colors[index], actual=row.get("fill")))
            delta = 0.0
        else:
            if kind != "point" or row.tag != q("circle"):
                errors.append(issue("point_geometry_type", "Expected circle point", mark_id))
                continue
            if not close(float(row.get("cx")), sx(mark["x"]), 1.0):
                errors.append(issue("point_x_geometry", "Point x coordinate does not match source x mapping", mark_id))
            recovered = inverse_y(float(row.get("cy")))
            delta = abs(recovered - mark["y"])
        max_value_delta = max(max_value_delta, delta)
        numeric_checked += 1 if spec["chart_type"] != "heatmap" else 0
        tolerance = max(1e-7, (domains["y"]["max"] - domains["y"]["min"]) * 1e-8) if domains["y"] else 0
        if delta > tolerance:
            errors.append(issue("source_value_geometry_mismatch", "Read-back numeric value differs from actual source value", mark_id, source_value=mark["y"], recovered_value=recovered, tolerance=tolerance))
        if row.get("fill") != series_colors.get(mark["series"]) and spec["chart_type"] != "heatmap":
            errors.append(issue("series_mark_color", "Mark color differs from series legend mapping", mark_id))
    actual_errors = {row.get("data-error-for"): row for row in root.findall(f".//{q('g')}[@data-error-for]")}
    expected_errors = {row["id"]: row for row in prepared["marks"] if row["error"] is not None and spec["chart_type"] != "heatmap"}
    for mark_id in sorted(set(expected_errors) - set(actual_errors)):
        errors.append(issue("error_bar_missing", mark_id))
    for mark_id in sorted(set(actual_errors) - set(expected_errors)):
        errors.append(issue("error_bar_extra", mark_id))
    for mark_id, mark in expected_errors.items():
        group = actual_errors.get(mark_id)
        if group is None:
            continue
        if group.get("data-field-error") != spec["encoding"]["error"]["field"] or norm_text(group.get("data-value-error")) != norm_text(mark["error_raw"]):
            errors.append(issue("error_source_mapping", "Error bar field/value differs from source row", mark_id))
        if group.get("data-error-meaning") != spec["encoding"]["error"].get("meaning", ""):
            errors.append(issue("error_meaning", "Error bar meaning differs from specification", mark_id))
        geometry = group.find(q("line"))
        if geometry is not None:
            low_value, high_value = inverse_y(float(geometry.get("y1"))), inverse_y(float(geometry.get("y2")))
            recovered_mid = (low_value + high_value) / 2
            recovered_error = abs(high_value - low_value) / 2
            if not close(recovered_mid, mark["y"], domains["y"]["max"] - domains["y"]["min"]) or not close(recovered_error, mark["error"], max(1.0, mark["error"])):
                errors.append(issue("error_bar_geometry", "Error bar length/center differs from source field", mark_id, expected=mark["error"], actual=recovered_error))
    width, height = finite_number(root.get("width")) or 0, finite_number(root.get("height")) or 0
    category_bottoms: list[tuple[float, float]] = []
    axis_label_y: float | None = None
    for row in root.findall(f".//{q('text')}"):
        if row.get("transform"):
            warnings.append(issue("rotated_label_visual_review", "Rotated labels require an actual rendered-pixel review", row.get("data-role"), text=text_of(row)))
            continue
        x = finite_number(row.get("x")) or 0
        size = finite_number(row.get("font-size")) or 15
        spans = row.findall(q("tspan")) if row.findall(q("tspan")) else [row]
        anchor = row.get("text-anchor", "start")
        max_width = 0.0
        for span in spans:
            text = text_of(span)
            units = sum(1 if ord(char) < 128 else 1.8 for char in text)
            estimated_width = units * size * .52
            left = x - estimated_width / 2 if anchor == "middle" else x - estimated_width if anchor == "end" else x
            right = left + estimated_width
            max_width = max(max_width, ((finite_number(span.get("dy")) or 0) if span is not row else 0))
            if left < -2 or right > width + 2:
                warnings.append(issue("possible_text_overflow", "Approximate label extent exceeds canvas; inspect real preview", row.get("data-role"), text=text))
        if row.get("data-category") is not None:
            baseline = (finite_number(row.get("y")) or 0) + max_width
            category_bottoms.append((baseline, baseline + size * .25))
        if row.get("data-role") == "x-axis-label":
            axis_label_y = (finite_number(row.get("y")) or 0) - size * .85
            if (finite_number(row.get("y")) or 0) > height + 1:
                warnings.append(issue("axis_label_below_canvas", "Axis label baseline is below the canvas", row.get("data-role")))
    if axis_label_y is not None:
        for baseline, bottom in category_bottoms:
            if bottom > axis_label_y - 2:
                warnings.append(issue("category_axis_overlap", "Category multiline text approaches the axis title", top=baseline, label_top=axis_label_y))
    report = {
        "schema_version": "graphical-abstract-chart-svg-verification/v1", "checked_at_utc": utc_now(),
        "chart": str(Path(args.chart).resolve()), "svg": str(Path(args.svg).resolve()),
        "ok": not errors, "incomplete": prepared["incomplete"],
        "summary": {"marks": len(expected_marks), "numeric_marks_read_back": numeric_checked, "max_abs_value_delta": max_value_delta, "errors": len(errors), "warnings": len(warnings), "raster_images": len(root.findall(f'.//{q("image")}'))},
        "checks": ["mark/source bidirectional coverage", "numeric coordinate read-back", "bar/category/series geometry", "heat value/color bins", "error field and geometry", "legend/axis labels", "raster exclusion"],
        "errors": errors, "warnings": warnings, "skipped_rows": prepared["skipped_rows"],
        "real_visual_review_required": True,
    }
    dump_json(args.out, report)
    print(json.dumps({"ok": report["ok"], "incomplete": report["incomplete"], "summary": report["summary"], "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
