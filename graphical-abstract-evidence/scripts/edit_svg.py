#!/usr/bin/env python3
"""Apply evidence-aware local edits and verify preservation of untouched elements."""
from __future__ import annotations

import argparse
import copy
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import dump_json, issue, load_json, utc_now

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def q(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def wrap_label(text: str, max_units: int = 24) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        units = sum(1 if ord(char) < 128 else 1.8 for char in candidate)
        if current and units > max_units:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current or not lines:
        lines.append(current)
    return lines[:4]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--svg", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--edits", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--model-out", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    tree = ET.parse(args.svg)
    root = tree.getroot()
    model = load_json(args.model)
    original_model = copy.deepcopy(model)
    edit_doc = load_json(args.edits)
    operations = edit_doc.get("operations", []) if isinstance(edit_doc, dict) else edit_doc
    if not isinstance(operations, list):
        raise ValueError("Edits must be a list or an object with operations[]")
    semantic = {}
    for row in root.findall(f".//{q('g')}"):
        key = row.get("data-node-id") or row.get("data-relation-id") or row.get("data-group-id") or row.get("data-panel-id")
        if key:
            semantic[key] = row
    before = {key: ET.tostring(row, encoding="utf-8") for key, row in semantic.items()}
    changed: set[str] = set()
    records: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    entities = {row.get("id"): row for row in model.get("entities", [])}
    relations = {row.get("id"): row for row in model.get("relations", [])}
    panels = {row.get("id"): row for row in model.get("panels", [])}
    for index, operation in enumerate(operations, 1):
        op_id = str(operation.get("id", f"op{index}")) if isinstance(operation, dict) else f"op{index}"
        record: dict[str, Any] = {"id": op_id, "timestamp_utc": utc_now(), "status": "pending"}
        try:
            if not isinstance(operation, dict) or not operation.get("reason"):
                raise ValueError("Every edit requires an operation object and a reason")
            kind = operation.get("op")
            target_id = operation.get("target")
            if target_id not in semantic:
                raise ValueError(f"Unknown semantic target {target_id!r}")
            target = semantic[target_id]
            if kind == "set_node_label":
                if target_id not in entities:
                    raise ValueError("Label editing target must be a modeled entity")
                value = operation.get("value")
                evidence = operation.get("evidence")
                if not isinstance(value, str) or not value.strip() or not isinstance(evidence, list) or not evidence:
                    raise ValueError("A non-empty label and new source evidence are required")
                entity = entities[target_id]
                entity["label"] = value
                entity["evidence"] = evidence
                target.set("data-label", value)
                target.set("data-evidence", json.dumps(evidence, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
                text = target.find(f"{q('text')}[@data-role='node-label']")
                box = target.find(f"{q('rect')}[@data-role='node-box']")
                if text is None or box is None:
                    raise ValueError("Target does not contain editable node text and box")
                font_now = float(text.get("font-size", "17"))
                available_units = max(5, int((float(box.get("width")) - 20) / (0.52 * font_now)))
                lines = wrap_label(value, available_units)
                if " ".join(" ".join(lines).split()) != " ".join(value.split()):
                    raise ValueError("The longer label cannot fully fit this preserved node; re-render with a reviewed size instead of truncating text")
                cx = float(box.get("x")) + float(box.get("width")) / 2
                cy = float(box.get("y")) + float(box.get("height")) / 2
                text.set("x", f"{cx:g}")
                text.set("y", f"{cy - (len(lines)-1)*11.5 + 6:g}")
                text[:] = []
                for line_index, line in enumerate(lines):
                    ET.SubElement(text, q("tspan"), {"x": f"{cx:g}", "dy": "0" if line_index == 0 else "23"}).text = line
            elif kind == "set_panel_summary":
                value, evidence = operation.get("value"), operation.get("evidence")
                if target_id not in panels or not isinstance(value, str) or not value.strip() or not isinstance(evidence, list) or not evidence:
                    raise ValueError("Panel summary changes require a target panel, non-empty text, and new source evidence")
                panels[target_id]["summary"] = value
                panels[target_id]["evidence"] = evidence
                target.set("data-summary", value)
                target.set("data-evidence", json.dumps(evidence, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
                text = target.find(f"{q('text')}[@data-role='panel-summary']")
                box = target.find(f"{q('rect')}[@data-role='panel-box']")
                if text is None or box is None:
                    raise ValueError("Narrative panel requires separate editable box and text")
                lines = wrap_label(value, max(18, int((float(box.get("width")) - 26) / 7)))
                if " ".join(" ".join(lines).split()) != " ".join(value.split()):
                    raise ValueError("Panel summary would be truncated; preserve the full evidence in a shortened summary and re-render")
                x, y = float(box.get("x")) + 12, float(box.get("y")) + 52
                text.set("x", f"{x:g}"); text.set("y", f"{y:g}"); text[:] = []
                for line_index, line in enumerate(lines):
                    ET.SubElement(text, q("tspan"), {"x": f"{x:g}", "dy": "0" if line_index == 0 else "23"}).text = line
            elif kind in {"set_fill", "set_stroke", "set_font_size"}:
                value = operation.get("value")
                if value in {None, ""}:
                    raise ValueError("Style value is required")
                if target_id in entities:
                    model_row = entities[target_id]
                    role = "node-box"
                    style_key = {"set_fill": "fill", "set_stroke": "stroke", "set_font_size": "font_size"}[kind]
                elif target_id in panels:
                    model_row = panels[target_id]
                    role = "panel-box"
                    style_key = {"set_fill": "fill", "set_stroke": "stroke", "set_font_size": "font_size"}[kind]
                elif target_id in relations and kind in {"set_stroke"}:
                    model_row = relations[target_id]
                    role = "edge-geometry"
                    style_key = "stroke"
                else:
                    raise ValueError(f"{kind} is not supported for this target")
                model_row.setdefault("style", {})[style_key] = value
                shape = target.find(f"{q('rect')}[@data-role='{role}']")
                if shape is None:
                    shape = target.find(f"{q('line')}[@data-role='{role}']")
                if shape is None:
                    shape = target.find(f"{q('path')}[@data-role='{role}']")
                if shape is None:
                    raise ValueError("Editable shape not found")
                if kind == "set_font_size":
                    text = target.find(f"{q('text')}[@data-role='panel-summary']") if target_id in panels else target.find(f"{q('text')}[@data-role='node-label']")
                    if text is None:
                        raise ValueError("Editable node text not found")
                    text.set("font-size", str(value))
                else:
                    shape.set("fill" if kind == "set_fill" else "stroke", str(value))
            else:
                raise ValueError(f"Unsupported or unsafe structural operation {kind!r}; edit the model and re-render")
            changed.add(target_id)
            record.update(status="success", operation=kind, target=target_id, reason=operation["reason"])
        except Exception as exc:
            record.update(status="error", error=f"{type(exc).__name__}: {exc}")
            errors.append(issue("edit_failed", str(exc), op_id))
        records.append(record)
    preservation = []
    for key, row in semantic.items():
        if key not in changed:
            same = before[key] == ET.tostring(row, encoding="utf-8")
            preservation.append({"id": key, "unchanged": same})
            if not same:
                errors.append(issue("preservation_failed", f"Untouched element {key} changed", key))
    if not errors:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        ET.indent(tree, space="  ")
        tree.write(out, encoding="utf-8", xml_declaration=True)
        dump_json(args.model_out, model)
    report = {
        "schema_version": "graphical-abstract-edit/v1", "created_at_utc": utc_now(),
        "input_svg": str(Path(args.svg).resolve()), "output_svg": str(Path(args.out).resolve()) if not errors else None,
        "model_before_sha256_semantic": hash(json.dumps(original_model, sort_keys=True, ensure_ascii=False)),
        "ok": not errors, "operations": records, "preserved": {"ok": all(row["unchanged"] for row in preservation), "elements": preservation},
        "errors": errors, "next_required_steps": ["model_check with the actual source index", "verify_svg", "export_svg"],
    }
    dump_json(args.report, report)
    print(json.dumps({"ok": report["ok"], "operations": records, "preserved_ok": report["preserved"]["ok"], "errors": errors}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
