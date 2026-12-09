#!/usr/bin/env python3
"""Render an evidence-complete semantic model as layered, editable SVG."""
from __future__ import annotations

import argparse
import json
import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import SCHEMA_VERSION, dump_json, evidence_attr, load_json, utc_now

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def q(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def visual_units(text: str) -> float:
    return sum(1.0 if ord(char) < 128 else 1.8 for char in text)


def wrap_label(text: str, max_units: float = 24) -> list[str]:
    tokens = re.findall(r"[A-Za-z0-9_+\-./%]+|\s+|.", text)
    lines: list[str] = []
    current = ""
    for token in tokens:
        candidate = current + token
        if current and visual_units(candidate.strip()) > max_units:
            lines.append(current.strip())
            current = token.lstrip()
        else:
            current = candidate
        while visual_units(current) > max_units * 1.5:
            lines.append(current[:max(1, int(max_units))])
            current = current[max(1, int(max_units)):]
    if current.strip() or not lines:
        lines.append(current.strip())
    return lines[:4]


def semantic_endpoints(relation: dict[str, Any]) -> tuple[str, str]:
    if relation["direction"] == "reverse":
        return relation["target"], relation["source"]
    return relation["source"], relation["target"]


def longest_ranks(model: dict[str, Any]) -> tuple[dict[str, int], list[str]]:
    ids = [row["id"] for row in model["entities"]]
    outgoing = {node: [] for node in ids}
    indegree = {node: 0 for node in ids}
    for relation in model.get("relations", []):
        if relation["direction"] not in {"forward", "reverse"}:
            continue
        src, dst = semantic_endpoints(relation)
        if src == dst or dst in outgoing[src]:
            continue
        outgoing[src].append(dst)
        indegree[dst] += 1
    ranks = {node: 0 for node in ids}
    queue = sorted(node for node in ids if indegree[node] == 0)
    visited: list[str] = []
    while queue:
        node = queue.pop(0)
        visited.append(node)
        for dst in outgoing[node]:
            ranks[dst] = max(ranks[dst], ranks[node] + 1)
            indegree[dst] -= 1
            if indegree[dst] == 0:
                queue.append(dst)
    cyclic = sorted(set(ids) - set(visited))
    return ranks, cyclic


def border_point(center: tuple[float, float], toward: tuple[float, float], box: dict[str, float]) -> tuple[float, float]:
    cx, cy = center
    dx, dy = toward[0] - cx, toward[1] - cy
    if abs(dx) < 1e-9 and abs(dy) < 1e-9:
        return cx, cy
    half_w, half_h = box["width"] / 2, box["height"] / 2
    tx = half_w / abs(dx) if abs(dx) > 1e-9 else math.inf
    ty = half_h / abs(dy) if abs(dy) > 1e-9 else math.inf
    scale = min(tx, ty)
    return cx + dx * scale, cy + dy * scale


def make_layout(model: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    warnings: list[str] = []
    canvas = model.get("canvas", {})
    width = float(canvas.get("width", 1200))
    margin = 70.0
    top = 105.0
    group_of = {member: group["id"] for group in model.get("groups", []) for member in group["members"]}
    ranks, cyclic = longest_ranks(model)
    if cyclic:
        warnings.append("Directed cycle retained at the same/base rank: " + ", ".join(cyclic))
    rows: dict[int, list[dict[str, Any]]] = {}
    for entity in model["entities"]:
        rows.setdefault(ranks[entity["id"]], []).append(entity)
    boxes: dict[str, dict[str, Any]] = {}
    y = top
    max_required_width = width
    for rank in sorted(rows):
        row = sorted(rows[rank], key=lambda row: (group_of.get(row["id"], ""), row["id"]))
        specs = []
        for entity in row:
            lines = wrap_label(entity["label"])
            node_width = max(170.0, min(280.0, max(visual_units(line) for line in lines) * 8.0 + 42.0))
            node_height = max(64.0, 34.0 + 23.0 * len(lines))
            specs.append((entity, lines, node_width, node_height))
        gaps = 42.0
        required = sum(spec[2] for spec in specs) + gaps * max(0, len(specs) - 1) + 2 * margin
        max_required_width = max(max_required_width, required)
        scale_gap = gaps
        if required > width and width >= 2 * margin + sum(spec[2] for spec in specs):
            scale_gap = (width - 2 * margin - sum(spec[2] for spec in specs)) / max(1, len(specs) - 1)
        total = sum(spec[2] for spec in specs) + scale_gap * max(0, len(specs) - 1)
        x = (max(width, required) - total) / 2
        row_height = max(spec[3] for spec in specs)
        for entity, lines, node_width, node_height in specs:
            boxes[entity["id"]] = {
                "id": entity["id"], "x": round(x, 3), "y": round(y + (row_height - node_height) / 2, 3),
                "width": round(node_width, 3), "height": round(node_height, 3),
                "lines": lines, "rank": rank,
                "cx": round(x + node_width / 2, 3), "cy": round(y + row_height / 2, 3),
            }
            x += node_width + scale_gap
        y += row_height + 115.0
    if max_required_width > width:
        warnings.append(f"Canvas width expanded from {width:g} to {max_required_width:g} to avoid node overlap")
        width = max_required_width
        # Recompute on the expanded canvas for centered rows.
        canvas = dict(canvas)
        canvas["width"] = width
        model = dict(model)
        model["canvas"] = canvas
        return make_layout(model)
    group_boxes: dict[str, dict[str, Any]] = {}
    for group in model.get("groups", []):
        members = [boxes[member] for member in group["members"]]
        x1 = min(box["x"] for box in members) - 25
        y1 = min(box["y"] for box in members) - 45
        x2 = max(box["x"] + box["width"] for box in members) + 25
        y2 = max(box["y"] + box["height"] for box in members) + 25
        group_boxes[group["id"]] = {"x": x1, "y": y1, "width": x2 - x1, "height": y2 - y1}
    used_types = list(dict.fromkeys(relation["type"] for relation in model.get("relations", [])))
    if any(relation["direction"] == "unknown" for relation in model.get("relations", [])):
        used_types.append("unknown")
    legend_y = y - 40
    legend_rows = math.ceil(max(1, len(used_types)) / 4)
    height = max(float(canvas.get("height", 760)), legend_y + 65 * legend_rows + 45)
    layout = {
        "schema_version": "evidence-schematic-layout/v1",
        "created_at_utc": utc_now(), "width": width, "height": height,
        "nodes": boxes, "groups": group_boxes, "legend_types": used_types,
        "legend_y": legend_y, "warnings": warnings,
    }
    return layout, warnings


def add_text(parent: ET.Element, x: float, y: float, lines: list[str], **attrs: Any) -> ET.Element:
    text = ET.SubElement(parent, q("text"), {"x": f"{x:g}", "y": f"{y:g}", **{key.replace("_", "-"): str(value) for key, value in attrs.items()}})
    for index, line in enumerate(lines):
        ET.SubElement(text, q("tspan"), {"x": f"{x:g}", "dy": "0" if index == 0 else "23"}).text = line
    return text


def marker_defs(defs: ET.Element, symbols: dict[str, Any]) -> None:
    for name, spec in symbols["relations"].items():
        color = symbols["palette"].get(name, symbols["palette"]["unknown"])
        marker_type = spec["marker"]
        if marker_type == "none":
            continue
        marker = ET.SubElement(defs, q("marker"), {
            "id": f"{marker_type}-{name}", "viewBox": "0 0 12 12",
            "refX": "10" if marker_type == "arrow" else "2", "refY": "6",
            "markerWidth": "14", "markerHeight": "14", "markerUnits": "userSpaceOnUse",
            "orient": "auto-start-reverse",
        })
        if marker_type == "arrow":
            ET.SubElement(marker, q("path"), {"d": "M 0 0 L 12 6 L 0 12 z", "fill": color})
        else:
            ET.SubElement(marker, q("path"), {"d": "M 2 0 L 2 12", "stroke": color, "stroke-width": "3"})


def render(model: dict[str, Any], layout: dict[str, Any], symbols: dict[str, Any]) -> ET.ElementTree:
    root = ET.Element(q("svg"), {
        "width": f"{layout['width']:g}", "height": f"{layout['height']:g}",
        "viewBox": f"0 0 {layout['width']:g} {layout['height']:g}",
        "role": "img", "aria-label": model["title"],
        "data-schema-version": SCHEMA_VERSION, "data-case-id": str(model["case_id"]),
    })
    defs = ET.SubElement(root, q("defs"))
    marker_defs(defs, symbols)
    palette = symbols["palette"]
    ET.SubElement(root, q("rect"), {"id": "background", "x": "0", "y": "0", "width": "100%", "height": "100%", "fill": palette["background"]})
    add_text(root, 45, 48, wrap_label(model["title"], 65), id="figure-title", fill=palette["text"], font_size="25", font_weight="700", font_family=model.get("canvas", {}).get("font_family", "Arial, Noto Sans, sans-serif"))
    groups_layer = ET.SubElement(root, q("g"), {"id": "layer-groups", "inkscape:groupmode": "layer", "inkscape:label": "Containment groups"})
    # inkscape namespaced attributes above are not bound by ElementTree; replace them with data-native editing hints.
    groups_layer.attrib.pop("inkscape:groupmode", None)
    groups_layer.attrib.pop("inkscape:label", None)
    groups_layer.set("data-layer", "groups")
    for group in model.get("groups", []):
        box = layout["groups"][group["id"]]
        node = ET.SubElement(groups_layer, q("g"), {
            "id": f"group-{group['id']}", "data-group-id": group["id"],
            "data-members": json.dumps(group["members"]), "data-evidence": evidence_attr(group["evidence"]),
        })
        ET.SubElement(node, q("rect"), {
            "data-role": "group-box", "x": f"{box['x']:g}", "y": f"{box['y']:g}",
            "width": f"{box['width']:g}", "height": f"{box['height']:g}", "rx": "12",
            "fill": palette["group_fill"], "stroke": palette["group_stroke"],
            "stroke-width": "1.5", "stroke-dasharray": "6,4",
        })
        add_text(node, box["x"] + 12, box["y"] + 23, [group["label"]], data_role="group-label", fill=palette["muted"], font_size="15", font_weight="600")
    edges_layer = ET.SubElement(root, q("g"), {"id": "layer-relations", "data-layer": "relations"})
    nodes_layer = ET.SubElement(root, q("g"), {"id": "layer-entities", "data-layer": "entities"})
    for relation in model.get("relations", []):
        effective_source, effective_target = semantic_endpoints(relation)
        src_box = layout["nodes"][effective_source]
        dst_box = layout["nodes"][effective_target]
        spec = symbols["relations"]["unknown" if relation["direction"] == "unknown" else relation["type"]]
        color_name = "unknown" if relation["direction"] == "unknown" else relation["type"]
        color = relation.get("style", {}).get("stroke", palette[color_name])
        common = {
            "id": f"edge-{relation['id']}", "data-relation-id": relation["id"],
            "data-source": relation["source"], "data-target": relation["target"],
            "data-type": relation["type"], "data-direction": relation["direction"],
            "data-evidence": evidence_attr(relation["evidence"]),
        }
        edge_group = ET.SubElement(edges_layer, q("g"), common)
        if relation["source"] == relation["target"]:
            box = src_box
            x1, y1 = box["x"] + box["width"], box["cy"] - 15
            x2, y2 = box["x"] + box["width"], box["cy"] + 15
            d = f"M {x1:g} {y1:g} C {x1+90:g} {y1-45:g}, {x2+90:g} {y2+45:g}, {x2:g} {y2:g}"
            geometry = ET.SubElement(edge_group, q("path"), {
                "data-role": "edge-geometry", "d": d, "fill": "none", "stroke": color,
                "stroke-width": "2", "data-x1": f"{x1:g}", "data-y1": f"{y1:g}",
                "data-x2": f"{x2:g}", "data-y2": f"{y2:g}",
            })
        else:
            p1 = border_point((src_box["cx"], src_box["cy"]), (dst_box["cx"], dst_box["cy"]), src_box)
            p2 = border_point((dst_box["cx"], dst_box["cy"]), (src_box["cx"], src_box["cy"]), dst_box)
            geometry = ET.SubElement(edge_group, q("line"), {
                "data-role": "edge-geometry", "x1": f"{p1[0]:g}", "y1": f"{p1[1]:g}",
                "x2": f"{p2[0]:g}", "y2": f"{p2[1]:g}", "stroke": color, "stroke-width": "2",
            })
        if spec["dash"]:
            geometry.set("stroke-dasharray", spec["dash"])
        effective_type = "unknown" if relation["direction"] == "unknown" else relation["type"]
        marker = symbols["relations"][effective_type]["marker"]
        if relation["direction"] not in {"undirected", "unknown"} and marker != "none":
            geometry.set("marker-end", f"url(#{marker}-{effective_type})")
            if relation["direction"] == "bidirectional":
                geometry.set("marker-start", f"url(#{marker}-{effective_type})")
        label = "?" if relation["direction"] == "unknown" else relation.get("label")
        if label:
            if relation["source"] == relation["target"]:
                lx, ly = src_box["x"] + src_box["width"] + 72, src_box["cy"]
            else:
                lx = (float(geometry.get("data-x1", geometry.get("x1", "0"))) + float(geometry.get("data-x2", geometry.get("x2", "0")))) / 2
                ly = (float(geometry.get("data-y1", geometry.get("y1", "0"))) + float(geometry.get("data-y2", geometry.get("y2", "0")))) / 2 - 8
            add_text(edge_group, lx, ly, [str(label)], data_role="edge-label", text_anchor="middle", fill=color, font_size="14", font_family="Arial, Noto Sans, sans-serif", stroke="#FFFFFF", stroke_width="4", paint_order="stroke")
    for entity in model["entities"]:
        box = layout["nodes"][entity["id"]]
        style = entity.get("style", {})
        node = ET.SubElement(nodes_layer, q("g"), {
            "id": f"node-{entity['id']}", "data-node-id": entity["id"],
            "data-label": entity["label"], "data-evidence": evidence_attr(entity["evidence"]),
        })
        ET.SubElement(node, q("rect"), {
            "data-role": "node-box", "x": f"{box['x']:g}", "y": f"{box['y']:g}",
            "width": f"{box['width']:g}", "height": f"{box['height']:g}", "rx": "10",
            "fill": style.get("fill", palette["node_fill"]),
            "stroke": style.get("stroke", palette["node_stroke"]), "stroke-width": "1.8",
        })
        start_y = box["cy"] - (len(box["lines"]) - 1) * 11.5 + 6
        add_text(node, box["cx"], start_y, box["lines"], data_role="node-label", text_anchor="middle", fill=palette["text"], font_size=str(style.get("font_size", 17)), font_family=model.get("canvas", {}).get("font_family", "Arial, Noto Sans, sans-serif"))
    legend = ET.SubElement(root, q("g"), {"id": "layer-legend", "data-layer": "legend", "data-legend-types": json.dumps(layout["legend_types"])})
    add_text(legend, 45, layout["legend_y"], ["Relation legend"], fill=palette["muted"], font_size="14", font_weight="700")
    for index, relation_type in enumerate(layout["legend_types"]):
        row, col = divmod(index, 4)
        x = 45 + col * 270
        y = layout["legend_y"] + 35 + row * 45
        spec = symbols["relations"][relation_type]
        color = palette.get(relation_type, palette["unknown"])
        line = ET.SubElement(legend, q("line"), {"x1": f"{x}", "y1": f"{y-5}", "x2": f"{x+45}", "y2": f"{y-5}", "stroke": color, "stroke-width": "2"})
        if spec["dash"]:
            line.set("stroke-dasharray", spec["dash"])
        if spec["marker"] != "none":
            line.set("marker-end", f"url(#{spec['marker']}-{relation_type})")
        if relation_type == "unknown":
            add_text(legend, x + 22, y, ["?"], text_anchor="middle", fill=color, font_size="14", stroke="#FFFFFF", stroke_width="3", paint_order="stroke")
        add_text(legend, x + 58, y, [spec["legend"]], fill=palette["text"], font_size="14")
    return ET.ElementTree(root)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    parser.add_argument("--out", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    model = load_json(args.model)
    if model.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"Expected {SCHEMA_VERSION}")
    for collection in ("entities", "relations", "groups"):
        for row in model.get(collection, []):
            if not row.get("evidence"):
                raise ValueError(f"Refusing to render {collection} item without evidence: {row.get('id')}")
    if not model.get("entities"):
        raise ValueError("At least one evidenced entity is required")
    symbols = load_json(Path(__file__).resolve().parent.parent / "symbols" / "symbols.json")
    layout, warnings = make_layout(model)
    tree = render(model, layout, symbols)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    ET.indent(tree, space="  ")
    tree.write(out, encoding="utf-8", xml_declaration=True)
    layout["svg"] = str(out.resolve())
    dump_json(args.report, layout)
    print(json.dumps({"svg": str(out.resolve()), "width": layout["width"], "height": layout["height"], "warnings": warnings}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
