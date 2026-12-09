#!/usr/bin/env python3
"""Apply non-data chart edits while preserving source values and mark geometry."""
from __future__ import annotations

import argparse
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import dump_json, issue, load_json, utc_now

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)
GEOMETRY_ATTRS = ["x", "y", "width", "height", "cx", "cy", "r", "data-source", "data-source-sha256", "data-source-row", "data-value-x", "data-value-y", "data-value"]


def q(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--svg", required=True)
    parser.add_argument("--chart", required=True)
    parser.add_argument("--edits", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--chart-out", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    tree = ET.parse(args.svg)
    root = tree.getroot()
    spec = load_json(args.chart)
    edits = load_json(args.edits)
    operations = edits.get("operations", []) if isinstance(edits, dict) else edits
    if not isinstance(operations, list):
        raise ValueError("Edits must be a list or an object containing operations[]")
    marks = [*root.findall(f".//{q('rect')}[@data-mark-id]"), *root.findall(f".//{q('circle')}[@data-mark-id]")]
    before = {row.get("data-mark-id"): {key: row.get(key) for key in GEOMETRY_ATTRS} for row in marks}
    records: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for index, operation in enumerate(operations, 1):
        op_id = str(operation.get("id", f"op{index}")) if isinstance(operation, dict) else f"op{index}"
        record: dict[str, Any] = {"id": op_id, "timestamp_utc": utc_now(), "status": "pending"}
        try:
            if not isinstance(operation, dict) or not operation.get("reason"):
                raise ValueError("Every edit requires an operation object and reason")
            kind = operation.get("op")
            value = operation.get("value")
            if kind == "set_series_color":
                series = operation.get("series")
                colors = json.loads(root.find(f".//{q('g')}[@id='layer-legend']").get("data-series-colors", "{}"))
                if series not in colors:
                    raise ValueError(f"Unknown existing series {series!r}; adding series requires source-model regeneration")
                if not isinstance(value, str) or not value.startswith("#") or len(value) not in {4, 7, 9}:
                    raise ValueError("Series color must be a hex color")
                spec.setdefault("style", {}).setdefault("series_colors", {})[series] = value
                colors[series] = value
                root.find(f".//{q('g')}[@id='layer-legend']").set("data-series-colors", json.dumps(colors, ensure_ascii=False))
                for row in (item for item in root.iter() if item.get("data-series") == series):
                    if row.tag == q("polyline"):
                        row.set("stroke", value)
                    else:
                        row.set("fill", value)
            elif kind in {"set_title", "set_axis_label"}:
                if not isinstance(value, str) or not value.strip():
                    raise ValueError("A non-empty label is required")
                if kind == "set_title":
                    spec["title"] = value
                    role = "chart-title"
                else:
                    axis = operation.get("axis")
                    if axis not in {"x", "y"}:
                        raise ValueError("axis must be x or y")
                    spec["encoding"][axis]["label"] = value
                    role = f"{axis}-axis-label"
                text = root.find(f".//{q('text')}[@data-role='{role}']")
                if text is None:
                    raise ValueError(f"Editable text role {role} not found")
                text.text = value
            elif kind in {"set_font_family", "set_font_size"}:
                if not isinstance(value, (str, int, float)) or str(value).strip() == "":
                    raise ValueError("A font family or numeric size is required")
                key = "font_family" if kind == "set_font_family" else "font_size"
                spec.setdefault("style", {})[key] = value
                for text in root.findall(f".//{q('text')}"):
                    if kind == "set_font_size" and text.get("data-role") == "chart-title":
                        continue
                    text.set("font-family" if kind == "set_font_family" else "font-size", str(value))
            else:
                raise ValueError(f"Unsafe or unsupported operation {kind!r}; data/field/scale edits require regeneration from actual data")
            record.update(status="success", operation=kind, reason=operation["reason"])
        except Exception as exc:
            record.update(status="error", error=f"{type(exc).__name__}: {exc}")
            errors.append(issue("edit_failed", str(exc), op_id))
        records.append(record)
    after = {row.get("data-mark-id"): {key: row.get(key) for key in GEOMETRY_ATTRS} for row in marks}
    preserved = [{"mark_id": mark_id, "unchanged": before[mark_id] == after.get(mark_id)} for mark_id in before]
    for row in preserved:
        if not row["unchanged"]:
            errors.append(issue("geometry_preservation_failed", row["mark_id"]))
    if not errors:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        ET.indent(tree, space="  ")
        tree.write(out, encoding="utf-8", xml_declaration=True)
        dump_json(args.chart_out, spec)
    report = {
        "schema_version": "graphical-abstract-chart-edit/v1", "created_at_utc": utc_now(),
        "ok": not errors, "operations": records,
        "source_and_geometry_preserved": {"ok": all(row["unchanged"] for row in preserved), "marks": preserved},
        "errors": errors, "next_required_steps": ["chart_check with actual data index", "verify_chart", "real export", "visual preview inspection"],
    }
    dump_json(args.report, report)
    print({"ok": report["ok"], "operations": records, "preserved": report["source_and_geometry_preserved"]["ok"], "errors": errors})
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
