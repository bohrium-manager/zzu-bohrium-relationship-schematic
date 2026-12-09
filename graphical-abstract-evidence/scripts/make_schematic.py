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

from common import SCHEMA_VERSION, dump_json, evidence_attr, load_json, norm_text, utc_now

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


def port_position(box: dict[str, Any], port: dict[str, Any]) -> tuple[float, float]:
    side, offset = port["side"], float(port["offset"])
    if side == "west":
        return float(box["x"]), float(box["y"]) + offset * float(box["height"])
    if side == "east":
        return float(box["x"]) + float(box["width"]), float(box["y"]) + offset * float(box["height"])
    if side == "north":
        return float(box["x"]) + offset * float(box["width"]), float(box["y"])
    return float(box["x"]) + offset * float(box["width"]), float(box["y"]) + float(box["height"])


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


def make_biological_layout(model: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Rank within source-declared regions; membranes have one transmembrane rank."""
    if not model.get("regions"):
        return make_layout(model)
    warnings: list[str] = []
    ranks, cyclic = longest_ranks(model)
    if cyclic:
        warnings.append("Directed feedback retained and routed on separated curves: " + ", ".join(cyclic))
    group_of = {member: group["id"] for group in model.get("groups", []) for member in group["members"]}
    localization = {row["entity"]: row for row in model.get("localizations", [])}
    assigned = set(localization) & {row["id"] for row in model["entities"]}
    sections: list[dict[str, Any] | None] = sorted(model["regions"], key=lambda row: row["order"])
    if any(row["id"] not in assigned for row in model["entities"]):
        sections.append(None)
    base_width = float(model.get("canvas", {}).get("width", 1200))
    node_gap, region_gap = float(model.get("layout", {}).get("node_gap", 42)), float(model.get("layout", {}).get("rank_gap", 105))

    def build(width: float) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], float, float]:
        boxes: dict[str, dict[str, Any]] = {}
        region_boxes: dict[str, dict[str, Any]] = {}
        y, margin, required_width = 105.0, 70.0, width
        for region in sections:
            region_top = y
            members = [row for row in model["entities"] if (region is not None and localization.get(row["id"], {}).get("region") == region["id"]) or (region is None and row["id"] not in assigned)]
            rows: dict[int, list[dict[str, Any]]] = {}
            for entity in members:
                rows.setdefault(ranks[entity["id"]], []).append(entity)
            if region is not None:
                y += 42.0
            first_row_center = None
            for rank in sorted(rows):
                ordered = sorted(rows[rank], key=lambda row: (group_of.get(row["id"], ""), row["id"]))
                specs = []
                for entity in ordered:
                    lines = wrap_label(entity["label"])
                    nw = max(170.0, min(285.0, max(visual_units(line) for line in lines) * 8.0 + 42.0))
                    nh = max(64.0, 34.0 + 23.0 * len(lines))
                    specs.append((entity, lines, nw, nh))
                required = sum(item[2] for item in specs) + node_gap * max(0, len(specs) - 1) + 2 * margin
                required_width = max(required_width, required)
                gap = node_gap
                if required > width and width >= 2 * margin + sum(item[2] for item in specs):
                    gap = (width - 2 * margin - sum(item[2] for item in specs)) / max(1, len(specs) - 1)
                total = sum(item[2] for item in specs) + gap * max(0, len(specs) - 1)
                x = (max(width, required) - total) / 2
                row_height = max(item[3] for item in specs)
                for entity, lines, nw, nh in specs:
                    cy = y + row_height / 2
                    if first_row_center is None:
                        first_row_center = cy
                    loc = localization.get(entity["id"], {})
                    boxes[entity["id"]] = {"id": entity["id"], "x": round(x, 3), "y": round(y + (row_height - nh) / 2, 3), "width": round(nw, 3), "height": round(nh, 3), "lines": lines, "rank": rank, "cx": round(x + nw / 2, 3), "cy": round(cy, 3), "region": loc.get("region"), "placement": loc.get("placement")}
                    x += nw + gap
                y += row_height + (region_gap if len(rows) > 1 else node_gap)
            if not rows:
                y += 55.0
            if region is not None:
                if region["kind"] == "membrane" and len(rows) != 1:
                    raise ValueError(f"Membrane region {region['id']} requires exactly one rank; found {len(rows)}")
                y += 30.0
                box = {"id": region["id"], "x": 35.0, "y": region_top, "width": width - 70.0, "height": y - region_top, "kind": region["kind"], "label": region["label"], "evidence": region["evidence"]}
                if region["kind"] == "membrane":
                    box["membrane_y1"] = float(first_row_center) - 10.0
                    box["membrane_y2"] = float(first_row_center) + 10.0
                region_boxes[region["id"]] = box
            else:
                y += 30.0
        return boxes, region_boxes, required_width, y

    boxes, region_boxes, required_width, y = build(base_width)
    width = base_width
    if required_width > width:
        warnings.append(f"Canvas width expanded from {width:g} to {required_width:g} to prevent node overlap")
        width = required_width
        boxes, region_boxes, _, y = build(width)
    group_boxes: dict[str, dict[str, Any]] = {}
    for group in model.get("groups", []):
        members = [boxes[member] for member in group["members"]]
        x1, y1 = min(b["x"] for b in members) - 25, min(b["y"] for b in members) - 40
        x2, y2 = max(b["x"] + b["width"] for b in members) + 25, max(b["y"] + b["height"] for b in members) + 25
        group_boxes[group["id"]] = {"x": x1, "y": y1, "width": x2 - x1, "height": y2 - y1}
    used_types = list(dict.fromkeys(row["type"] for row in model.get("relations", [])))
    if any(row["direction"] == "unknown" for row in model.get("relations", [])):
        used_types.append("unknown")
    legend_y = y + 15
    legend_rows = math.ceil(max(1, len(used_types)) / 4)
    height = max(float(model.get("canvas", {}).get("height", 760)), legend_y + 65 * legend_rows + 45)
    layout = {"schema_version": "biological-pathway-layout/v1", "created_at_utc": utc_now(), "width": width, "height": height, "nodes": boxes, "groups": group_boxes, "regions": region_boxes, "legend_types": used_types, "legend_y": legend_y, "warnings": warnings}
    return layout, warnings


def compose_abstract_layout(model: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    layout, warnings = make_biological_layout(model)
    panels = sorted(model.get("panels", []), key=lambda row: row["order"])
    if not panels:
        layout["schema_version"] = "graphical-abstract-layout/v1"
        layout["narrative_panels"] = []
        return layout, warnings
    width = float(layout["width"])
    count, gap, margin = len(panels), 18.0, 45.0
    card_width = (width - 2 * margin - gap * (count - 1)) / count
    cards: list[dict[str, Any]] = []
    max_height = 0.0
    for index, panel in enumerate(panels):
        lines = wrap_label(panel["summary"], max(18.0, (card_width - 26) / 7.0))
        if norm_text(" ".join(lines)) != norm_text(panel["summary"]):
            raise ValueError(f"Panel {panel['id']} summary is truncated; shorten with preserved evidence instead of dropping scientific information")
        height = 65.0 + 23.0 * len(lines)
        max_height = max(max_height, height)
        cards.append({"id": panel["id"], "x": margin + index * (card_width + gap), "y": 88.0, "width": card_width, "height": height, "lines": lines})
    offset = max_height + 24.0
    for box in cards:
        box["height"] = max_height
    for collection in ("nodes", "groups", "regions"):
        for box in layout.get(collection, {}).values():
            for key in ("y", "cy", "membrane_y1", "membrane_y2"):
                if key in box:
                    box[key] += offset
    layout["legend_y"] += offset
    layout["height"] += offset
    layout["narrative_panels"] = cards
    layout["narrative_offset"] = offset
    layout["schema_version"] = "graphical-abstract-layout/v1"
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
    panels_layer = ET.SubElement(root, q("g"), {"id": "layer-panels", "data-layer": "panels"})
    for card, panel in zip(layout.get("narrative_panels", []), sorted(model.get("panels", []), key=lambda row: row["order"])):
        role = panel["role"]
        spec = symbols["panel_roles"][role]
        group = ET.SubElement(panels_layer, q("g"), {
            "id": f"panel-{panel['id']}", "data-panel-id": panel["id"], "data-panel-role": role,
            "data-order": str(panel["order"]), "data-summary": panel["summary"],
            "data-entity-ids": json.dumps(panel.get("entity_ids", [])),
            "data-relation-ids": json.dumps(panel.get("relation_ids", [])),
            "data-chart-ids": json.dumps(panel.get("chart_ids", [])),
            "data-evidence": evidence_attr(panel["evidence"]),
        })
        panel_style = dict(panel.get("style", {}))
        panel_fill, panel_stroke = panel_style.get("fill", spec["fill"]), panel_style.get("stroke", spec["stroke"])
        ET.SubElement(group, q("rect"), {"data-role": "panel-box", "x": f"{card['x']:g}", "y": f"{card['y']:g}", "width": f"{card['width']:g}", "height": f"{card['height']:g}", "rx": "9", "fill": panel_fill, "stroke": panel_stroke, "stroke-width": "1.5"})
        add_text(group, card["x"] + 12, card["y"] + 24, [f"{panel['order']}. {spec['label']}"], data_role="panel-title", fill=spec["stroke"], font_size="15", font_weight="700", font_family=model.get("canvas", {}).get("font_family", "Arial, Noto Sans, sans-serif"))
        add_text(group, card["x"] + 12, card["y"] + 52, card["lines"], data_role="panel-summary", fill=palette["text"], font_size=str(panel_style.get("font_size", 13)), font_family=model.get("canvas", {}).get("font_family", "Arial, Noto Sans, sans-serif"))
    regions_layer = ET.SubElement(root, q("g"), {"id": "layer-regions", "data-layer": "regions"})
    for region_id, box in layout.get("regions", {}).items():
        region_group = ET.SubElement(regions_layer, q("g"), {"id": f"region-{region_id}", "data-region-id": region_id, "data-region-kind": box["kind"], "data-evidence": evidence_attr(box["evidence"])})
        ET.SubElement(region_group, q("rect"), {"data-role": "region-box", "x": f"{box['x']:g}", "y": f"{box['y']:g}", "width": f"{box['width']:g}", "height": f"{box['height']:g}", "rx": "8", "fill": "#f7FAfc" if box["kind"] in {"compartment", "stage", "zone"} else "#fff8e8", "stroke": "#aab5c2", "stroke-width": "1.2", "stroke-dasharray": "7,4" if box["kind"] in {"compartment", "stage", "zone"} else "none"})
        add_text(region_group, box["x"] + 15, box["y"] + 25, [box["label"]], data_role="region-label", fill=palette["muted"], font_size="16", font_weight="700", font_style="italic")
        if box["kind"] == "membrane":
            for line_pos, key in ((1, "membrane_y1"), (2, "membrane_y2")):
                ET.SubElement(region_group, q("line"), {"data-role": "membrane-line", "data-line-position": str(line_pos), "x1": f"{box['x']+12:g}", "x2": f"{box['x']+box['width']-12:g}", "y1": f"{box[key]:g}", "y2": f"{box[key]:g}", "stroke": "#9b7b43", "stroke-width": "4", "stroke-linecap": "round"})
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
    pair_counts: dict[tuple[str, str], int] = {}
    for row in model.get("relations", []):
        key = tuple(sorted((row["source"], row["target"])))
        pair_counts[key] = pair_counts.get(key, 0) + 1
    pair_seen: dict[tuple[str, str], int] = {}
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
            "data-mechanism": str(relation.get("mechanism", "")),
            "data-edge-label": "" if relation.get("label") is None else str(relation.get("label")),
            "data-source-port": str(relation.get("source_port", "")),
            "data-target-port": str(relation.get("target_port", "")),
            "data-medium": str(relation.get("medium", "")),
            "data-route": str(relation.get("route", "")),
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
            entity_map = {row["id"]: row for row in model["entities"]}
            src_port = next((row for row in entity_map[effective_source].get("ports", []) if row["id"] == relation.get("source_port")), None)
            dst_port = next((row for row in entity_map[effective_target].get("ports", []) if row["id"] == relation.get("target_port")), None)
            p1 = port_position(src_box, src_port) if src_port else border_point((src_box["cx"], src_box["cy"]), (dst_box["cx"], dst_box["cy"]), src_box)
            p2 = port_position(dst_box, dst_port) if dst_port else border_point((dst_box["cx"], dst_box["cy"]), (src_box["cx"], src_box["cy"]), dst_box)
            pair_key = tuple(sorted((relation["source"], relation["target"])))
            pair_index = pair_seen.get(pair_key, 0)
            pair_seen[pair_key] = pair_index + 1
            if relation.get("route") in {"outer_left", "outer_right"}:
                route_x = 48.0 if relation["route"] == "outer_left" else layout["width"] - 48.0
                p1_detour, p2_detour = p1[1] + 35.0, p2[1] - 35.0
                d = f"M {p1[0]:g} {p1[1]:g} L {p1[0]:g} {p1_detour:g} L {route_x:g} {p1_detour:g} L {route_x:g} {p2_detour:g} L {p2[0]:g} {p2_detour:g} L {p2[0]:g} {p2[1]:g}"
                label_x = route_x + 45 if relation["route"] == "outer_left" else route_x - 45
                label_y = (p1_detour + p2_detour) / 2
                geometry = ET.SubElement(edge_group, q("path"), {"data-role": "edge-geometry", "d": d, "fill": "none", "stroke": color, "stroke-width": "2", "data-x1": f"{p1[0]:g}", "data-y1": f"{p1[1]:g}", "data-x2": f"{p2[0]:g}", "data-y2": f"{p2[1]:g}", "data-label-x": f"{label_x:g}", "data-label-y": f"{label_y:g}"})
            elif pair_counts[pair_key] > 1:
                dx, dy = p2[0] - p1[0], p2[1] - p1[1]
                length = max(1.0, math.hypot(dx, dy))
                side = 1 if pair_index % 2 == 0 else -1
                orientation = 1 if effective_source < effective_target else -1
                offset = side * orientation * min(205.0, 100.0 + 25.0 * pair_index)
                px, py = -dy / length, dx / length
                c1 = (p1[0] + dx * 0.33 + px * offset, p1[1] + dy * 0.33 + py * offset)
                c2 = (p1[0] + dx * 0.67 + px * offset, p1[1] + dy * 0.67 + py * offset)
                label_x, label_y = (p1[0] + p2[0]) / 2 + px * offset * 1.15, (p1[1] + p2[1]) / 2 + py * offset * 1.15
                d = f"M {p1[0]:g} {p1[1]:g} C {c1[0]:g} {c1[1]:g}, {c2[0]:g} {c2[1]:g}, {p2[0]:g} {p2[1]:g}"
                geometry = ET.SubElement(edge_group, q("path"), {"data-role": "edge-geometry", "d": d, "fill": "none", "stroke": color, "stroke-width": "2", "data-x1": f"{p1[0]:g}", "data-y1": f"{p1[1]:g}", "data-x2": f"{p2[0]:g}", "data-y2": f"{p2[1]:g}", "data-label-x": f"{label_x:g}", "data-label-y": f"{label_y:g}"})
            else:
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
                default_lx = (float(geometry.get("data-x1", geometry.get("x1", "0"))) + float(geometry.get("data-x2", geometry.get("x2", "0")))) / 2
                default_ly = (float(geometry.get("data-y1", geometry.get("y1", "0"))) + float(geometry.get("data-y2", geometry.get("y2", "0")))) / 2 - 8
                if pair_counts[pair_key] == 1 and not relation.get("route"):
                    dx_label = abs(float(geometry.get("x2", geometry.get("data-x2", "0"))) - float(geometry.get("x1", geometry.get("data-x1", "0"))))
                    dy_label = abs(float(geometry.get("y2", geometry.get("data-y2", "0"))) - float(geometry.get("y1", geometry.get("data-y1", "0"))))
                    if dx_label < 1:
                        relation_lines = wrap_label(str(label), 24)
                        label_half_width = max(visual_units(line) for line in relation_lines) * 14 * 0.52 / 2
                        default_lx += max(65, label_half_width + 36)
                    elif dy_label < 1:
                        default_ly -= 20
                lx = float(geometry.get("data-label-x", f"{default_lx:g}"))
                ly = float(geometry.get("data-label-y", f"{default_ly:g}"))
            lines = wrap_label(str(label), 24)
            if norm_text(" ".join(lines)) != norm_text(str(label)):
                raise ValueError(f"Relation {relation['id']} label would be truncated; retain the complete condition in an evidence-bound caption instead of silently clipping")
            add_text(edge_group, lx, ly, lines, data_role="edge-label", text_anchor="middle", fill=color, font_size="14", font_family="Arial, Noto Sans, sans-serif")
    for entity in model["entities"]:
        box = layout["nodes"][entity["id"]]
        style = dict(entity.get("style", {}))
        if entity.get("color"):
            style.setdefault("fill", entity["color"])
        localization = next((row for row in model.get("localizations", []) if row["entity"] == entity["id"]), {})
        aliases = [row["name"] for row in entity.get("aliases", [])]
        node = ET.SubElement(nodes_layer, q("g"), {
            "id": f"node-{entity['id']}", "data-node-id": entity["id"],
            "data-label": entity["label"], "data-entity-kind": entity["kind"],
            "data-step": "" if entity.get("step") is None else str(entity["step"]),
            "data-aliases": json.dumps(aliases, ensure_ascii=False),
            "data-region-id": str(localization.get("region", "")), "data-placement": str(localization.get("placement", "")),
            "data-evidence": evidence_attr(entity["evidence"]),
        })
        ET.SubElement(node, q("rect"), {
            "data-role": "node-box", "x": f"{box['x']:g}", "y": f"{box['y']:g}",
            "width": f"{box['width']:g}", "height": f"{box['height']:g}", "rx": "10",
            "fill": style.get("fill", palette["node_fill"]),
            "stroke": style.get("stroke", palette["node_stroke"]), "stroke-width": "1.8",
        })
        start_y = box["cy"] - (len(box["lines"]) - 1) * 11.5 + 6
        add_text(node, box["cx"], start_y, box["lines"], data_role="node-label", text_anchor="middle", fill=palette["text"], font_size=str(style.get("font_size", 17)), font_style="italic" if entity["kind"] == "gene" else "normal", font_family=model.get("canvas", {}).get("font_family", "Arial, Noto Sans, sans-serif"))
        if entity.get("step") is not None:
            add_text(node, float(box["x"]) + 9, float(box["y"]) + 17, [f"Step {entity['step']}"], data_role="node-step", fill=palette["muted"], font_size="11", font_weight="700")
        for port in entity.get("ports", []):
            px, py = port_position(box, port)
            side, offset = port["side"], float(port["offset"])
            ET.SubElement(node, q("circle"), {"data-role": "port-marker", "data-port-id": port["id"], "data-port-label": port["label"], "data-port-side": side, "data-offset": f"{offset:g}", "data-port-direction": str(port.get("direction", "")), "data-evidence": evidence_attr(port["evidence"]), "cx": f"{px:g}", "cy": f"{py:g}", "r": "4.5", "fill": "#FFFFFF", "stroke": palette["node_stroke"], "stroke-width": "1.8"})
            if side == "west":
                label_x, label_y, anchor = px - 8, py + 16, "end"
            elif side == "east":
                label_x, label_y, anchor = px + 8, py + 16, "start"
            elif side == "north":
                label_x, label_y, anchor = px + 12, py - 8, "start"
            else:
                label_x, label_y, anchor = px + 12, py + 16, "start"
            add_text(node, label_x, label_y, [port["label"]], data_role="port-label", data_port_id=port["id"], text_anchor=anchor, fill=palette["muted"], font_size="10", font_family="Arial, Noto Sans, sans-serif")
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
    for collection in ("entities", "relations", "groups", "panels"):
        for row in model.get(collection, []):
            if not row.get("evidence"):
                raise ValueError(f"Refusing to render {collection} item without evidence: {row.get('id')}")
    if not model.get("entities"):
        raise ValueError("At least one evidenced entity is required")
    symbols = load_json(Path(__file__).resolve().parent.parent / "symbols" / "symbols.json")
    layout, warnings = compose_abstract_layout(model)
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
