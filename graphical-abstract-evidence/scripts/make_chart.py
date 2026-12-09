#!/usr/bin/env python3
"""Render source-indexed data as editable SVG with per-mark provenance."""
from __future__ import annotations

import argparse
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from chart_check import build_prepared
from common import CHART_SCHEMA_VERSION as SCHEMA_VERSION, dump_json, issue, load_json, utc_now

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def q(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def fmt(value: float) -> str:
    text = f"{value:.12g}"
    return "0" if text == "-0" else text


def text_node(parent: ET.Element, x: float, y: float, text: Any, role: str, **attrs: Any) -> ET.Element:
    properties = {"x": fmt(x), "y": fmt(y), "data-role": role}
    properties.update({key.replace("_", "-"): str(value) for key, value in attrs.items()})
    node = ET.SubElement(parent, q("text"), properties)
    node.text = str(text)
    return node


def line_node(parent: ET.Element, x1: float, y1: float, x2: float, y2: float, **attrs: Any) -> ET.Element:
    properties = {"x1": fmt(x1), "y1": fmt(y1), "x2": fmt(x2), "y2": fmt(y2)}
    properties.update({key.replace("_", "-"): str(value) for key, value in attrs.items()})
    return ET.SubElement(parent, q("line"), properties)


def text_units(text: str) -> float:
    return sum(1.0 if ord(char) < 128 else 1.8 for char in str(text))


def wrap_words(text: str, max_units: float = 27) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in str(text).split():
        candidate = f"{current} {word}".strip()
        if current and text_units(candidate) > max_units:
            lines.append(current)
            current = word
        else:
            current = candidate
        while current and text_units(current) > max_units:
            end = max(1, min(len(current), int(max_units)))
            lines.append(current[:end].strip())
            current = current[end:].lstrip()
    if current or not lines:
        lines.append(current)
    return lines


def text_block(parent: ET.Element, x: float, y: float, lines: list[str], role: str, line_height: float = 18, **attrs: Any) -> ET.Element:
    node = ET.SubElement(parent, q("text"), {"x": fmt(x), "y": fmt(y), "data-role": role, **{key.replace("_", "-"): str(value) for key, value in attrs.items()}})
    for index, line in enumerate(lines):
        ET.SubElement(node, q("tspan"), {"x": fmt(x), "dy": "0" if index == 0 else fmt(line_height)}).text = line
    return node


def scales(prepared: dict[str, Any], plot: dict[str, float]) -> tuple[Any, Any]:
    def sx(value: Any) -> float:
        if prepared["x_type"] == "number":
            domain = prepared["x_domain"]
            return plot["x0"] + (float(value) - domain["min"]) / (domain["max"] - domain["min"]) * (plot["x1"] - plot["x0"])
        index = prepared["categories"].index(str(value))
        return plot["x0"] + (index + 0.5) / len(prepared["categories"]) * (plot["x1"] - plot["x0"])
    def sy(value: Any) -> float:
        if "y_categories" in prepared and prepared["y_categories"]:
            index = prepared["y_categories"].index(str(value))
            return plot["y0"] + (index + 0.5) / len(prepared["y_categories"]) * (plot["y1"] - plot["y0"])
        domain = prepared["y_domain"]
        return plot["y1"] - (float(value) - domain["min"]) / (domain["max"] - domain["min"]) * (plot["y1"] - plot["y0"])
    return sx, sy


def heat_color(value: float, domain: dict[str, float], colors: list[str]) -> str:
    ratio = (value - domain["min"]) / (domain["max"] - domain["min"])
    index = min(len(colors) - 1, max(0, int(ratio * len(colors))))
    return colors[index]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("chart")
    parser.add_argument("--index", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    spec = load_json(args.chart)
    prepared = build_prepared(spec, load_json(args.index))
    if not prepared["ok"]:
        raise ValueError("Chart specification has errors: " + json.dumps(prepared["errors"], ensure_ascii=False))
    style = load_json(Path(__file__).resolve().parent.parent / "styles" / "journal.json")
    overrides = spec.get("style", {})
    for key, value in overrides.items():
        if key != "series_colors":
            style[key] = value
    requested_width = float(spec.get("canvas", {}).get("width", 1000))
    width, height = requested_width, float(spec.get("canvas", {}).get("height", 700))
    if not 600 <= width <= 2400 or not 450 <= height <= 2000:
        raise ValueError("Canvas width must be 600-2400 and height 450-2000")
    chart_type = spec["chart_type"]
    has_series_legend = bool(spec.get("encoding", {}).get("series"))
    has_legend = has_series_legend or chart_type == "heatmap" or bool(spec.get("encoding", {}).get("error"))
    legend_width = 320.0 if spec.get("encoding", {}).get("error") else (240.0 if has_legend else 55.0)
    if has_series_legend:
        legend_width = min(420.0, max(legend_width, 58.0 + max(text_units(name) for name in prepared["series"]) * (style["font_size"] - 1) * 0.52))
    width = max(width, min(2400.0, 105.0 + 220.0 + legend_width))
    if width + 0.01 < 105 + 220 + legend_width:
        raise ValueError("Legend text requires more space than the 2400 px canvas limit; shorten labels with evidence or set a partial result")
    if width != requested_width:
        prepared["warnings"].append(issue("canvas_expanded", "Canvas expanded to prevent right-margin or category-label clipping", requested_width=requested_width, actual_width=width))
    plot = {"x0": 105.0, "x1": width - (legend_width if has_legend else 55.0), "y0": 78.0, "y1": height - 115.0}
    bar_tick_lines: dict[str, list[str]] = {}
    if chart_type in {"bar", "grouped_bar"}:
        while True:
            category_space = (plot["x1"] - plot["x0"]) / len(prepared["categories"])
            max_units = max(2, category_space * 0.90 / ((style["font_size"] - 2) * 0.52))
            bar_tick_lines = {category: wrap_words(category, max_units) for category in prepared["categories"]}
            if max(len(lines) for lines in bar_tick_lines.values()) <= 3:
                break
            if width >= 2400:
                raise ValueError("Category labels cannot fit legibly within 2400 px; do not overlap marks or truncate source names")
            width = min(2400, width + 120)
            plot["x1"] = width - (legend_width if has_legend else 55.0)
        if width != requested_width and not any(row.get("code") == "canvas_expanded" for row in prepared["warnings"]):
            prepared["warnings"].append(issue("canvas_expanded", "Canvas expanded for long category labels", requested_width=requested_width, actual_width=width))
    sx, sy = scales(prepared, plot)
    root = ET.Element(q("svg"), {
        "width": fmt(width), "height": fmt(height), "viewBox": f"0 0 {fmt(width)} {fmt(height)}",
        "role": "img", "aria-label": spec["title"], "data-schema-version": SCHEMA_VERSION,
        "data-case-id": str(spec["case_id"]), "data-chart-type": chart_type,
    })
    desc = ET.SubElement(root, q("desc"))
    desc.text = f"Source-bound {chart_type}; data from {prepared['source']['path']} sha256 {prepared['source']['sha256']}"
    ET.SubElement(root, q("rect"), {"id": "background", "x": "0", "y": "0", "width": "100%", "height": "100%", "fill": style["background"]})
    text_node(root, 45, 43, spec["title"], "chart-title", fill=style["text"], font_size=style["title_size"], font_weight=700, font_family=style["font_family"])
    grid = ET.SubElement(root, q("g"), {"id": "layer-grid", "data-layer": "grid"})
    plot_attrs = {
        "id": "plot-area", "data-x0": fmt(plot["x0"]), "data-x1": fmt(plot["x1"]),
        "data-y0": fmt(plot["y0"]), "data-y1": fmt(plot["y1"]),
        "data-x-type": prepared["x_type"], "data-x-categories": json.dumps(prepared["categories"], ensure_ascii=False),
        "data-y-categories": json.dumps(prepared["y_categories"], ensure_ascii=False),
    }
    for axis in ("x", "y", "value"):
        domain = prepared.get(f"{axis}_domain")
        if domain:
            plot_attrs.update({f"data-{axis}-min": fmt(domain["min"]), f"data-{axis}-max": fmt(domain["max"]), f"data-{axis}-step": fmt(domain["step"])})
    plot_group = ET.SubElement(root, q("g"), plot_attrs)
    if prepared["x_type"] == "number":
        for tick in prepared["x_ticks"]:
            x = sx(tick)
            line_node(grid, x, plot["y0"], x, plot["y1"], stroke=style["grid"], stroke_width=0.8)
            text_node(grid, x, plot["y1"] + 23, fmt(tick), "x-tick-label", text_anchor="middle", fill=style["muted"], font_size=style["font_size"] - 2, font_family=style["font_family"])
    elif chart_type != "heatmap":
        for category in prepared["categories"]:
            x = sx(category)
            if chart_type in {"bar", "grouped_bar"}:
                text_block(grid, x, plot["y1"] + 23, bar_tick_lines[category], "x-tick-label", line_height=18, data_category=category, text_anchor="middle", fill=style["muted"], font_size=style["font_size"] - 2, font_family=style["font_family"])
            else:
                rotate = len(category) > 12
                attrs: dict[str, Any] = {"text_anchor": "end" if rotate else "middle", "fill": style["muted"], "font_size": style["font_size"] - 2, "font_family": style["font_family"]}
                if rotate:
                    attrs["transform"] = f"rotate(-30 {fmt(x)} {fmt(plot['y1'] + 23)})"
                text_node(grid, x, plot["y1"] + 23, category, "x-tick-label", **attrs)
    if chart_type == "heatmap":
        cell_w = (plot["x1"] - plot["x0"]) / len(prepared["categories"])
        cell_h = (plot["y1"] - plot["y0"]) / len(prepared["y_categories"])
        for index, category in enumerate(prepared["categories"]):
            text_node(grid, plot["x0"] + (index + .5) * cell_w, plot["y1"] + 23, category, "x-tick-label", text_anchor="middle", fill=style["muted"], font_size=style["font_size"] - 2, font_family=style["font_family"])
        for index, category in enumerate(prepared["y_categories"]):
            text_node(grid, plot["x0"] - 12, plot["y0"] + (index + .5) * cell_h + 5, category, "y-tick-label", text_anchor="end", fill=style["muted"], font_size=style["font_size"] - 2, font_family=style["font_family"])
    else:
        for tick in prepared["y_ticks"]:
            y = sy(tick)
            line_node(grid, plot["x0"], y, plot["x1"], y, stroke=style["grid"], stroke_width=0.8)
            text_node(grid, plot["x0"] - 12, y + 5, fmt(tick), "y-tick-label", text_anchor="end", fill=style["muted"], font_size=style["font_size"] - 2, font_family=style["font_family"])
    axes = ET.SubElement(root, q("g"), {"id": "layer-axes", "data-layer": "axes"})
    line_node(axes, plot["x0"], plot["y1"], plot["x1"], plot["y1"], stroke=style["axis"], stroke_width=style["axis_width"], data_role="x-axis")
    line_node(axes, plot["x0"], plot["y0"], plot["x0"], plot["y1"], stroke=style["axis"], stroke_width=style["axis_width"], data_role="y-axis")
    max_bar_label_lines = max((len(lines) for lines in bar_tick_lines.values()), default=1)
    text_node(axes, (plot["x0"] + plot["x1"]) / 2, height - (30 if max_bar_label_lines > 1 else 45), spec["encoding"]["x"].get("label", spec["encoding"]["x"]["field"]), "x-axis-label", text_anchor="middle", fill=style["text"], font_size=style["font_size"], font_family=style["font_family"])
    y_label = spec["encoding"]["y"].get("label", spec["encoding"]["y"]["field"])
    text_node(axes, 31, (plot["y0"] + plot["y1"]) / 2, y_label, "y-axis-label", text_anchor="middle", fill=style["text"], font_size=style["font_size"], font_family=style["font_family"], transform=f"rotate(-90 31 {fmt((plot['y0'] + plot['y1']) / 2)})")
    series_colors = {name: style["palette"][index % len(style["palette"])] for index, name in enumerate(prepared["series"])}
    series_colors.update(overrides.get("series_colors", {}))
    for name, color in series_colors.items():
        if not isinstance(color, str) or not color.startswith("#"):
            raise ValueError(f"Invalid color for series {name!r}")
    line_layer = ET.SubElement(root, q("g"), {"id": "layer-series-lines", "data-layer": "series-lines"})
    marks_layer = ET.SubElement(root, q("g"), {"id": "layer-marks", "data-layer": "marks"})
    errors_layer = ET.SubElement(root, q("g"), {"id": "layer-error-bars", "data-layer": "error-bars"})
    if chart_type == "line":
        for series in prepared["series"]:
            points = [(sx(mark["x"]), sy(mark["y"])) for mark in prepared["marks"] if mark["series"] == series]
            if len(points) > 1:
                ET.SubElement(line_layer, q("polyline"), {
                    "data-series": series, "points": " ".join(f"{fmt(x)},{fmt(y)}" for x, y in points),
                    "fill": "none", "stroke": series_colors[series], "stroke-width": fmt(style["line_width"]),
                    "stroke-linejoin": "round", "stroke-linecap": "round",
                })
    for mark in prepared["marks"]:
        source = prepared["source"]
        attrs = {
            "id": mark["id"], "data-mark-id": mark["id"], "data-source": source["path"],
            "data-source-sha256": source["sha256"], "data-source-row": mark["source_row"],
            "data-locator": mark["locator"], "data-series": mark["series"],
            "data-field-x": spec["encoding"]["x"]["field"], "data-value-x": mark["x_raw"],
            "data-field-y": spec["encoding"]["y"]["field"], "data-value-y": mark["y_raw"],
        }
        attrs = {key: value if isinstance(value, str) else str(value) for key, value in attrs.items()}
        if chart_type in {"bar", "grouped_bar"}:
            step = (plot["x1"] - plot["x0"]) / len(prepared["categories"])
            category_index = prepared["categories"].index(str(mark["x"]))
            group_width = step * .72
            bar_width = group_width / len(prepared["series"])
            series_index = prepared["series"].index(mark["series"])
            x = plot["x0"] + category_index * step + (step - group_width) / 2 + series_index * bar_width
            y_value, y_base = sy(mark["y"]), sy(0)
            y = min(y_value, y_base)
            ET.SubElement(marks_layer, q("rect"), {
                **attrs, "x": fmt(x), "y": fmt(y), "width": fmt(bar_width), "height": fmt(abs(y_base - y_value)),
                "fill": series_colors[mark["series"]], "fill-opacity": fmt(style["bar_opacity"]),
                "stroke": "none", "data-geometry": "bar",
            })
        elif chart_type == "heatmap":
            cell_w = (plot["x1"] - plot["x0"]) / len(prepared["categories"])
            cell_h = (plot["y1"] - plot["y0"]) / len(prepared["y_categories"])
            xi = prepared["categories"].index(str(mark["x"]))
            yi = prepared["y_categories"].index(str(mark["y"]))
            ET.SubElement(marks_layer, q("rect"), {
                **attrs, "data-field-value": spec["encoding"]["value"]["field"], "data-value": mark["value_raw"],
                "x": fmt(plot["x0"] + xi * cell_w), "y": fmt(plot["y0"] + yi * cell_h),
                "width": fmt(cell_w), "height": fmt(cell_h), "fill": heat_color(mark["value"], prepared["value_domain"], style["heatmap_colors"]),
                "stroke": "#FFFFFF", "stroke-width": "1", "data-geometry": "heat-cell",
            })
        else:
            ET.SubElement(marks_layer, q("circle"), {
                **attrs, "cx": fmt(sx(mark["x"])), "cy": fmt(sy(mark["y"])), "r": fmt(style["marker_radius"]),
                "fill": series_colors[mark["series"]], "stroke": style["background"], "stroke-width": "1",
                "data-geometry": "point",
            })
        if mark["error"] is not None and chart_type != "heatmap":
            x = sx(mark["x"])
            if chart_type in {"bar", "grouped_bar"}:
                step = (plot["x1"] - plot["x0"]) / len(prepared["categories"])
                cat = prepared["categories"].index(str(mark["x"]))
                group_width = step * .72
                x = plot["x0"] + cat * step + (step - group_width) / 2 + (prepared["series"].index(mark["series"]) + .5) * group_width / len(prepared["series"])
            low, high = sy(mark["y"] - mark["error"]), sy(mark["y"] + mark["error"])
            group = ET.SubElement(errors_layer, q("g"), {"data-error-for": mark["id"], "data-field-error": spec["encoding"]["error"]["field"], "data-value-error": mark["error_raw"], "data-error-meaning": spec["encoding"]["error"].get("meaning", "")})
            line_node(group, x, low, x, high, stroke=style["axis"], stroke_width=1.2)
            line_node(group, x - 4, low, x + 4, low, stroke=style["axis"], stroke_width=1.2)
            line_node(group, x - 4, high, x + 4, high, stroke=style["axis"], stroke_width=1.2)
    legend = ET.SubElement(root, q("g"), {"id": "layer-legend", "data-layer": "legend", "data-series-colors": json.dumps(series_colors, ensure_ascii=False)})
    legend_x = plot["x1"] + 35
    if spec.get("encoding", {}).get("series"):
        text_node(legend, legend_x, plot["y0"] + 5, spec["encoding"]["series"].get("label", spec["encoding"]["series"]["field"]), "legend-title", fill=style["text"], font_size=style["font_size"], font_weight=700, font_family=style["font_family"])
        for index, series in enumerate(prepared["series"]):
            y = plot["y0"] + 35 + index * 28
            ET.SubElement(legend, q("rect"), {"data-series": series, "x": fmt(legend_x), "y": fmt(y - 12), "width": "14", "height": "14", "fill": series_colors[series]})
            text_node(legend, legend_x + 23, y, series, "legend-item", fill=style["text"], font_size=style["font_size"] - 1, font_family=style["font_family"])
    if chart_type == "heatmap":
        colors = style["heatmap_colors"]
        text_node(legend, legend_x, plot["y0"] + 5, spec["encoding"]["value"].get("label", spec["encoding"]["value"]["field"]), "legend-title", fill=style["text"], font_size=style["font_size"], font_weight=700, font_family=style["font_family"])
        for index, color in enumerate(colors):
            ET.SubElement(legend, q("rect"), {"data-legend-bin": str(index), "x": fmt(legend_x), "y": fmt(plot["y0"] + 22 + index * 25), "width": "22", "height": "22", "fill": color, "data-color": color})
        domain = prepared["value_domain"]
        text_node(legend, legend_x + 31, plot["y0"] + 38, f"high: {fmt(domain['max'])}", "legend-extent", fill=style["muted"], font_size=12)
        text_node(legend, legend_x + 31, plot["y0"] + 38 + (len(colors)-1)*25, f"low: {fmt(domain['min'])}", "legend-extent", fill=style["muted"], font_size=12)
    if spec.get("encoding", {}).get("error"):
        error_lines = wrap_words(f"Error: {spec['encoding']['error'].get('meaning', 'meaning unspecified')}", max(4, (legend_width - 70) / (12 * 0.52)))
        error_y = plot["y0"] + 5 if not has_series_legend else min(plot["y1"] - 15 * len(error_lines) - 6, plot["y0"] + 55 + 28 * len(prepared["series"]))
        if error_y + (len(error_lines) - 1) * 15 > plot["y1"] - 8:
            raise ValueError("Error meaning exceeds the available legend height; preserve it in a concise evidence-bound caption")
        text_block(legend, legend_x, error_y, error_lines, "error-meaning", line_height=15, fill=style["muted"], font_size=12, font_family=style["font_family"])
    text_node(root, 45, height - 10, f"Source: {prepared['source']['path']} | rows mapped: {len(prepared['marks'])} | SHA-256: {prepared['source']['sha256'][:12]}…", "source-stamp", fill=style["muted"], font_size=11, font_family=style["font_family"])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    tree.write(out, encoding="utf-8", xml_declaration=True)
    report = {
        "schema_version": "graphical-abstract-chart-layout/v1", "created_at_utc": utc_now(),
        "svg": str(out.resolve()), "width": width, "height": height, "plot": plot,
        "chart_type": chart_type, "marks": len(prepared["marks"]), "series_colors": series_colors,
        "x_domain": prepared["x_domain"], "y_domain": prepared["y_domain"], "value_domain": prepared["value_domain"],
        "categories": prepared["categories"], "y_categories": prepared["y_categories"],
        "source": prepared["source"], "warnings": prepared["warnings"],
        "real_visual_review_required": True,
    }
    dump_json(args.report, report)
    print(json.dumps({"svg": str(out.resolve()), "marks": len(prepared["marks"]), "series_colors": series_colors, "warnings": prepared["warnings"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
