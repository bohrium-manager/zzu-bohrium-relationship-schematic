#!/usr/bin/env python3
"""Read back SVG coverage, evidence, marker semantics, geometry, and containment."""
from __future__ import annotations

import argparse
import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import dump_json, issue, load_json, norm_text, utc_now

SVG_NS = "http://www.w3.org/2000/svg"


def q(tag: str) -> str:
    return f"{{{SVG_NS}}}{tag}"


def semantic_endpoints(relation: dict[str, Any]) -> tuple[str, str]:
    if relation["direction"] == "reverse":
        return relation["target"], relation["source"]
    return relation["source"], relation["target"]


def full_text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return norm_text(" ".join(element.itertext()))


def geometry(row: ET.Element) -> tuple[tuple[float, float], tuple[float, float]]:
    return (
        (float(row.get("x1", row.get("data-x1"))), float(row.get("y1", row.get("data-y1")))),
        (float(row.get("x2", row.get("data-x2"))), float(row.get("y2", row.get("data-y2")))),
    )


def center(box: ET.Element) -> tuple[float, float]:
    return float(box.get("x")) + float(box.get("width")) / 2, float(box.get("y")) + float(box.get("height")) / 2


def on_border(point: tuple[float, float], box: ET.Element, tolerance: float = 1.0) -> bool:
    x, y = point
    left, top = float(box.get("x")), float(box.get("y"))
    right, bottom = left + float(box.get("width")), top + float(box.get("height"))
    if x < left - tolerance or x > right + tolerance or y < top - tolerance or y > bottom + tolerance:
        return False
    return min(abs(x-left), abs(x-right), abs(y-top), abs(y-bottom)) <= tolerance


def contained(inner: ET.Element, outer: ET.Element) -> bool:
    return (
        float(inner.get("x")) >= float(outer.get("x")) - 0.5 and
        float(inner.get("y")) >= float(outer.get("y")) - 0.5 and
        float(inner.get("x")) + float(inner.get("width")) <= float(outer.get("x")) + float(outer.get("width")) + 0.5 and
        float(inner.get("y")) + float(inner.get("height")) <= float(outer.get("y")) + float(outer.get("height")) + 0.5
    )


def segment_intersects_box(p1: tuple[float, float], p2: tuple[float, float], box: ET.Element) -> bool:
    x1, y1 = p1; dx, dy = p2[0] - x1, p2[1] - y1
    x, y, w, h = (float(box.get(k)) for k in ("x", "y", "width", "height"))
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, x1-x), (dx, x+w-x1), (-dy, y1-y), (dy, y+h-y1)):
        if abs(p) < 1e-12:
            if q < 0:
                return False
            continue
        ratio = q / p
        if p < 0:
            if ratio > t1: return False
            t0 = max(t0, ratio)
        else:
            if ratio < t0: return False
            t1 = min(t1, ratio)
    return t0 <= t1 + 1e-9


def read_port_position(box: ET.Element, side: str, offset: float) -> tuple[float, float]:
    x, y, w, h = (float(box.get(key)) for key in ("x", "y", "width", "height"))
    if side == "west": return x, y + offset * h
    if side == "east": return x + w, y + offset * h
    if side == "north": return x + offset * w, y
    if side == "south": return x + offset * w, y + h
    raise ValueError(f"Unsupported port side {side}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    parser.add_argument("--svg", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    model = load_json(args.model)
    symbols = load_json(Path(__file__).resolve().parent.parent / "symbols" / "symbols.json")
    checks: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    try:
        tree = ET.parse(args.svg)
        root = tree.getroot()
    except Exception as exc:
        root = ET.Element(q("svg"))
        errors.append(issue("svg_unreadable", f"{type(exc).__name__}: {exc}"))
    if root.tag != q("svg"):
        errors.append(issue("svg_root", "Root element is not SVG"))
    if root.get("data-schema-version") != model.get("schema_version"):
        errors.append(issue("svg_schema_mismatch", "SVG semantic schema differs from model"))
    if str(root.get("data-case-id")) != str(model.get("case_id")):
        errors.append(issue("svg_case_mismatch", "SVG case_id differs from model"))
    raster = root.findall(f".//{q('image')}")
    if raster:
        errors.append(issue("raster_embedded", "Editable schematic must not contain a whole-figure raster image", count=len(raster)))

    nodes = {row.get("data-node-id"): row for row in root.findall(f".//{q('g')}[@data-node-id]")}
    expected_nodes = {row["id"]: row for row in model.get("entities", [])}
    for entity_id in sorted(set(expected_nodes) - set(nodes)):
        errors.append(issue("entity_missing", entity_id, entity=entity_id))
    for entity_id in sorted(set(nodes) - set(expected_nodes)):
        errors.append(issue("entity_extra", entity_id, entity=entity_id))
    node_boxes: dict[str, ET.Element] = {}
    for entity_id, entity in expected_nodes.items():
        node = nodes.get(entity_id)
        if node is None:
            continue
        if node.get("data-label") != entity.get("label"):
            errors.append(issue("entity_attribute_mismatch", entity_id, entity=entity_id))
        if node.get("data-entity-kind") != entity.get("kind"):
            errors.append(issue("entity_kind_mismatch", entity_id, entity=entity_id))
        expected_step = "" if entity.get("step") is None else str(entity["step"])
        if node.get("data-step", "") != expected_step:
            errors.append(issue("step_attribute_mismatch", entity_id, entity=entity_id, expected=expected_step))
        step_text = node.find(f"{q('text')}[@data-role='node-step']")
        if entity.get("step") is not None and (step_text is None or full_text(step_text) != f"Step {entity['step']}"):
            errors.append(issue("step_label_missing_or_mismatched", entity_id, entity=entity_id))
        expected_aliases = [row.get("name") for row in entity.get("aliases", [])]
        try:
            actual_aliases = json.loads(node.get("data-aliases", "[]"))
        except json.JSONDecodeError:
            actual_aliases = None
        if actual_aliases != expected_aliases:
            errors.append(issue("entity_alias_mismatch", entity_id, entity=entity_id))
        try:
            actual_evidence = json.loads(node.get("data-evidence", "null"))
        except json.JSONDecodeError:
            actual_evidence = None
        if actual_evidence != entity.get("evidence"):
            errors.append(issue("entity_evidence_mismatch", entity_id, entity=entity_id))
        box = node.find(f"{q('rect')}[@data-role='node-box']")
        text = node.find(f"{q('text')}[@data-role='node-label']")
        if box is None or text is None:
            errors.append(issue("entity_not_editable", "Node requires separate rect and text elements", entity=entity_id))
            continue
        node_boxes[entity_id] = box
        if full_text(text) != norm_text(entity["label"]):
            errors.append(issue("entity_label_mismatch", entity["label"], entity=entity_id, actual=full_text(text)))
        font_size = float(text.get("font-size", "17"))
        usable_width = float(box.get("width")) - 20
        for tspan in text.findall(q("tspan")):
            line = "".join(tspan.itertext())
            units = sum(1.0 if ord(char) < 128 else 1.8 for char in line)
            if units * font_size * 0.52 > usable_width + 1:
                warnings.append(issue("text_fit", "Approximate text width exceeds node; inspect rendered preview", entity=entity_id, text=line))
    checks.append({"check": "entity_coverage_and_editability", "ok": not any(row.get("code", "").startswith("entity_") for row in errors), "expected": len(expected_nodes), "actual": len(nodes)})
    port_points: dict[str, dict[str, tuple[float, float]]] = {}
    for entity_id, entity in expected_nodes.items():
        node, node_box = nodes.get(entity_id), node_boxes.get(entity_id)
        if node is None or node_box is None:
            continue
        actual_ports = {row.get("data-port-id"): row for row in node.findall(f"{q('circle')}[@data-role='port-marker']")}
        expected_ports = {row["id"]: row for row in entity.get("ports", [])}
        for port_id in sorted(set(expected_ports) - set(actual_ports)):
            errors.append(issue("port_missing", port_id, entity=entity_id))
        for port_id in sorted(set(actual_ports) - set(expected_ports)):
            errors.append(issue("port_extra", port_id, entity=entity_id))
        port_points[entity_id] = {}
        for port_id, port in expected_ports.items():
            marker = actual_ports.get(port_id)
            if marker is None:
                continue
            if marker.get("data-port-side") != port["side"] or abs(float(marker.get("data-offset", "-1")) - float(port["offset"])) > 1e-8 or marker.get("data-port-label") != port["label"]:
                errors.append(issue("port_attribute_mismatch", port_id, entity=entity_id))
            if marker.get("data-port-direction", "") != str(port.get("direction", "")):
                errors.append(issue("port_attribute_mismatch", f"direction differs for {port_id}", entity=entity_id))
            try:
                actual_port_evidence = json.loads(marker.get("data-evidence", "null"))
            except json.JSONDecodeError:
                actual_port_evidence = None
            if actual_port_evidence != port.get("evidence"):
                errors.append(issue("port_evidence_mismatch", port_id, entity=entity_id))
            expected_point = read_port_position(node_box, port["side"], float(port["offset"]))
            actual_point = float(marker.get("cx")), float(marker.get("cy"))
            if math.dist(expected_point, actual_point) > 0.6:
                errors.append(issue("port_alignment_failed", port_id, entity=entity_id, expected=expected_point, actual=actual_point))
            port_points[entity_id][port_id] = actual_point
            port_label = node.find(f"{q('text')}[@data-role='port-label'][@data-port-id='{port_id}']")
            if port_label is None or full_text(port_label) != port["label"]:
                errors.append(issue("port_label_mismatch", port_id, entity=entity_id))
    checks.append({"check": "apparatus_ports_alignment", "ok": not any(row.get("code", "").startswith("port_") for row in errors), "expected_ports": sum(len(row.get("ports", [])) for row in expected_nodes.values()), "actual_ports": sum(len(row) for row in port_points.values())})
    checks.append({"check": "step_number_visibility", "ok": not any(row.get("code", "").startswith("step_") for row in errors), "numbered_steps": sum(row.get("step") is not None for row in expected_nodes.values())})

    panel_rows = {row.get("data-panel-id"): row for row in root.findall(f".//{q('g')}[@data-panel-id]")}
    expected_panels = {row["id"]: row for row in model.get("panels", [])}
    for panel_id in sorted(set(expected_panels) - set(panel_rows)):
        errors.append(issue("panel_missing", panel_id))
    for panel_id in sorted(set(panel_rows) - set(expected_panels)):
        errors.append(issue("panel_extra", panel_id))
    panel_boxes: list[ET.Element] = []
    for panel_id, panel in expected_panels.items():
        row = panel_rows.get(panel_id)
        if row is None:
            continue
        if row.get("data-panel-role") != panel.get("role") or row.get("data-order") != str(panel.get("order")):
            errors.append(issue("panel_role_or_order_mismatch", panel_id))
        if row.get("data-summary") != panel.get("summary") or full_text(row.find(f"{q('text')}[@data-role='panel-summary']")) != norm_text(panel.get("summary", "")):
            errors.append(issue("panel_summary_mismatch", panel_id))
        for attr, key in (("data-entity-ids", "entity_ids"), ("data-relation-ids", "relation_ids"), ("data-chart-ids", "chart_ids"), ("data-evidence", "evidence")):
            try:
                actual = json.loads(row.get(attr, "null"))
            except json.JSONDecodeError:
                actual = None
            if actual != panel.get(key, []):
                errors.append(issue("panel_link_or_evidence_mismatch", f"{panel_id}/{attr}"))
        box = row.find(f"{q('rect')}[@data-role='panel-box']")
        if box is None:
            errors.append(issue("panel_box_missing", panel_id)); continue
        panel_boxes.append(box)
        try:
            canvas_values = [float(v) for v in (root.get("viewBox") or "").split()]
            x, y, w, h = (float(box.get(k)) for k in ("x", "y", "width", "height"))
            if min(x, y, w, h) < 0 or x+w > canvas_values[2]+0.5 or y+h > canvas_values[3]+0.5:
                errors.append(issue("panel_outside_canvas", panel_id))
            if row.find(f"{q('text')}[@data-role='panel-title']") is None:
                errors.append(issue("panel_title_missing", panel_id))
        except ValueError:
            errors.append(issue("panel_geometry_invalid", panel_id))
    for i, left in enumerate(panel_boxes):
        for right in panel_boxes[i+1:]:
            probed = lambda box, name: float(box.get(name))
            if min(probed(left, "x")+probed(left, "width"), probed(right, "x")+probed(right, "width")) > max(probed(left, "x"), probed(right, "x")) and min(probed(left, "y")+probed(left, "height"), probed(right, "y")+probed(right, "height")) > max(probed(left, "y"), probed(right, "y")):
                errors.append(issue("panel_overlap", "Narrative cards overlap"))
    try:
        ordered_rows = sorted((row for row in panel_rows.values() if row.find(f"{q('rect')}") is not None), key=lambda row: float(row.find(f"{q('rect')}").get("x")))
        actual_order = [int(row.get("data-order")) for row in ordered_rows]
    except (TypeError, ValueError):
        actual_order = []
    if actual_order != [row["order"] for row in sorted(expected_panels.values(), key=lambda row: row["order"])]:
        errors.append(issue("narrative_reading_order", "Left-to-right panel order does not reproduce the intended narrative", expected_order=[row["order"] for row in sorted(expected_panels.values(), key=lambda row: row["order"])], actual=actual_order))
    checks.append({"check": "graphical_abstract_narrative", "ok": not any(row.get("code", "").startswith(("panel_", "narrative_")) for row in errors), "panels_expected": len(expected_panels), "panels_actual": len(panel_rows), "reading_order": actual_order})

    edges = {row.get("data-relation-id"): row for row in root.findall(f".//{q('g')}[@data-relation-id]")}
    expected_edges = {row["id"]: row for row in model.get("relations", [])}
    for relation_id in sorted(set(expected_edges) - set(edges)):
        errors.append(issue("relation_missing", relation_id, relation=relation_id))
    for relation_id in sorted(set(edges) - set(expected_edges)):
        errors.append(issue("relation_extra", relation_id, relation=relation_id))
    for relation_id, relation in expected_edges.items():
        edge = edges.get(relation_id)
        if edge is None:
            continue
        for attr, key in (("data-source", "source"), ("data-target", "target"), ("data-type", "type"), ("data-direction", "direction")):
            if edge.get(attr) != relation.get(key):
                errors.append(issue("relation_attribute_mismatch", f"{attr} differs", relation=relation_id))
        for attr, key in (("data-mechanism", "mechanism"), ("data-source-port", "source_port"), ("data-target-port", "target_port"), ("data-medium", "medium"), ("data-route", "route"), ("data-edge-label", "label")):
            if edge.get(attr, "") != str(relation.get(key, "")):
                errors.append(issue("relation_attribute_mismatch", f"{attr} differs", relation=relation_id))
        visible_edge_label = full_text(edge.find(f"{q('text')}[@data-role='edge-label']"))
        expected_label = "?" if relation.get("direction") == "unknown" else (str(relation.get("label")) if relation.get("label") is not None else "")
        if visible_edge_label != norm_text(expected_label):
            errors.append(issue("relation_label_mismatch", "Visible relation label differs from the model, possibly by clipping", relation=relation_id, actual=visible_edge_label, expected=norm_text(expected_label)))
        try:
            actual_evidence = json.loads(edge.get("data-evidence", "null"))
        except json.JSONDecodeError:
            actual_evidence = None
        if actual_evidence != relation.get("evidence"):
            errors.append(issue("relation_evidence_mismatch", relation_id, relation=relation_id))
        line = edge.find(f"{q('line')}[@data-role='edge-geometry']")
        if line is None:
            line = edge.find(f"{q('path')}[@data-role='edge-geometry']")
        if line is None:
            errors.append(issue("relation_geometry_missing", relation_id, relation=relation_id))
            continue
        visual_type = "unknown" if relation["direction"] == "unknown" else relation["type"]
        spec = symbols["relations"][visual_type]
        expected_dash = spec["dash"]
        if line.get("stroke-dasharray") != expected_dash:
            errors.append(issue("line_style_mismatch", f"Expected dash {expected_dash!r}, got {line.get('stroke-dasharray')!r}", relation=relation_id))
        expected_marker = None if spec["marker"] == "none" or relation["direction"] in {"undirected", "unknown"} else f"url(#{spec['marker']}-{visual_type})"
        if line.get("marker-end") != expected_marker:
            errors.append(issue("marker_end_semantics", f"Expected {expected_marker}, got {line.get('marker-end')}", relation=relation_id))
        expected_start = expected_marker if relation["direction"] == "bidirectional" else None
        if line.get("marker-start") != expected_start:
            errors.append(issue("marker_start_semantics", f"Expected {expected_start}, got {line.get('marker-start')}", relation=relation_id))
        if relation["source"] == relation["target"]:
            warnings.append(issue("self_loop_geometry", "Self-loop requires visual inspection of the rendered preview", relation=relation_id))
            continue
        effective_source, effective_target = semantic_endpoints(relation)
        if effective_source not in node_boxes or effective_target not in node_boxes:
            continue
        p1, p2 = geometry(line)
        src_center, dst_center = center(node_boxes[effective_source]), center(node_boxes[effective_target])
        if math.dist(p1, src_center) > math.dist(p2, src_center) or math.dist(p2, dst_center) > math.dist(p1, dst_center):
            errors.append(issue("marker_geometry_reversed", "Line endpoints do not run from semantic source to semantic target", relation=relation_id))
        if not on_border(p1, node_boxes[effective_source]) or not on_border(p2, node_boxes[effective_target]):
            errors.append(issue("edge_endpoint_detached", "Edge endpoint is not on the semantic node border", relation=relation_id))
        for relation_port_key, entity_id, point, label in (("source_port", effective_source, p1, "source"), ("target_port", effective_target, p2, "target")):
            port_id = relation.get(relation_port_key)
            if port_id:
                actual_point = port_points.get(entity_id, {}).get(port_id)
                if actual_point is None:
                    errors.append(issue("connection_port_missing", f"{label} port {port_id}", relation=relation_id))
                elif math.dist(point, actual_point) > 0.6:
                    errors.append(issue("connection_port_alignment_failed", f"{label} endpoint is not at {entity_id}/{port_id}", relation=relation_id, expected=actual_point, actual=point))
        if line.tag == q("line"):
            for entity_id, unrelated_box in node_boxes.items():
                if entity_id not in {effective_source, effective_target} and segment_intersects_box(p1, p2, unrelated_box):
                    errors.append(issue("connection_crosses_unrelated_component", f"{relation_id} crosses {entity_id}; choose and visually review an external route", relation=relation_id, component=entity_id))
        elif not relation.get("route") and relation.get("source") != relation.get("target"):
            warnings.append(issue("curve_visual_review_required", "Curved/multi-relation routes require rendered-pixel review for clipping and unintended crossings", relation=relation_id))
    checks.append({"check": "relation_semantics_and_geometry", "ok": not any(row.get("code", "").startswith(("relation_", "marker_", "edge_", "line_")) for row in errors), "expected": len(expected_edges), "actual": len(edges)})

    groups = {row.get("data-group-id"): row for row in root.findall(f".//{q('g')}[@data-group-id]")}
    expected_groups = {row["id"]: row for row in model.get("groups", [])}
    for group_id in sorted(set(expected_groups) - set(groups)):
        errors.append(issue("group_missing", group_id, group=group_id))
    for group_id in sorted(set(groups) - set(expected_groups)):
        errors.append(issue("group_extra", group_id, group=group_id))
    for group_id, group in expected_groups.items():
        row = groups.get(group_id)
        if row is None:
            continue
        try:
            members = json.loads(row.get("data-members", "[]"))
        except json.JSONDecodeError:
            members = []
        if members != group.get("members"):
            errors.append(issue("group_members_mismatch", group_id, group=group_id))
        try:
            actual_evidence = json.loads(row.get("data-evidence", "null"))
        except json.JSONDecodeError:
            actual_evidence = None
        if actual_evidence != group.get("evidence"):
            errors.append(issue("group_evidence_mismatch", group_id, group=group_id))
        box = row.find(f"{q('rect')}[@data-role='group-box']")
        if box is None:
            errors.append(issue("group_box_missing", group_id, group=group_id))
            continue
        for member in group.get("members", []):
            if member in node_boxes and not contained(node_boxes[member], box):
                errors.append(issue("containment_failed", f"{member} is not enclosed by {group_id}", group=group_id, entity=member))
        for entity_id, node_box in node_boxes.items():
            if entity_id not in group.get("members", []) and contained(node_box, box):
                errors.append(issue("containment_false_positive", f"Non-member {entity_id} is enclosed by {group_id}", group=group_id, entity=entity_id))
    checks.append({"check": "containment", "ok": not any(row.get("code", "").startswith(("group_", "containment_")) for row in errors), "expected": len(expected_groups), "actual": len(groups)})

    regions = {row.get("data-region-id"): row for row in root.findall(f".//{q('g')}[@data-region-id]") if row.get("data-region-kind")}
    expected_regions = {row["id"]: row for row in model.get("regions", [])}
    for region_id in sorted(set(expected_regions) - set(regions)):
        errors.append(issue("region_missing", region_id, region=region_id))
    for region_id in sorted(set(regions) - set(expected_regions)):
        errors.append(issue("region_extra", region_id, region=region_id))
    for region_id, region in expected_regions.items():
        row = regions.get(region_id)
        if row is None:
            continue
        if row.get("data-region-kind") != region.get("kind"):
            errors.append(issue("region_kind_mismatch", region_id, region=region_id))
        try:
            actual_region_evidence = json.loads(row.get("data-evidence", "null"))
        except json.JSONDecodeError:
            actual_region_evidence = None
        if actual_region_evidence != region.get("evidence"):
            errors.append(issue("region_evidence_mismatch", region_id, region=region_id))
        if region.get("kind") == "membrane" and len(row.findall(f"{q('line')}[@data-role='membrane-line']")) != 2:
            errors.append(issue("membrane_geometry_missing", "A membrane requires two boundary lines", region=region_id))
    localized_entities = set()
    for loc in model.get("localizations", []):
        entity_id, region_id = loc.get("entity"), loc.get("region")
        localized_entities.add(entity_id)
        node, node_box, region = nodes.get(entity_id), node_boxes.get(entity_id), regions.get(region_id)
        if node is None or node_box is None or region is None:
            continue
        if node.get("data-region-id") != region_id or node.get("data-placement") != loc.get("placement"):
            errors.append(issue("localization_attribute_mismatch", entity_id, entity=entity_id))
        region_box = region.find(f"{q('rect')}[@data-role='region-box']")
        if region_box is None:
            errors.append(issue("region_box_missing", region_id, region=region_id)); continue
        if loc.get("placement") == "inside":
            if not contained(node_box, region_box):
                errors.append(issue("compartment_containment_failed", f"{entity_id} is outside {region_id}", entity=entity_id, region=region_id))
        elif loc.get("placement") == "membrane":
            boundaries = region.findall(f"{q('line')}[@data-role='membrane-line']")
            if len(boundaries) == 2:
                y1, y2 = sorted(float(line.get("y1")) for line in boundaries)
                if float(node_box.get("y")) > y1 or float(node_box.get("y")) + float(node_box.get("height")) < y2:
                    errors.append(issue("transmembrane_span_failed", f"{entity_id} does not span both membrane boundaries", entity=entity_id))
    for entity_id, node_box in node_boxes.items():
        if entity_id in localized_entities:
            continue
        for region_id, region in regions.items():
            region_box = region.find(f"{q('rect')}[@data-role='region-box']")
            if region_box is not None and contained(node_box, region_box):
                errors.append(issue("localization_false_positive", f"Unlocalized {entity_id} appears inside {region_id}", entity=entity_id, region=region_id))
    checks.append({"check": "biological_localization_and_membranes", "ok": not any(row.get("code", "").startswith(("region_", "compartment_", "membrane_", "transmembrane_", "localization_")) for row in errors), "regions_expected": len(expected_regions), "regions_actual": len(regions), "localizations_expected": len(model.get("localizations", []))})
    checks.append({"check": "apparatus_entity_kinds_preserved", "ok": not any(row.get("code") in {"entity_kind_mismatch", "entity_alias_mismatch"} for row in errors), "entity_kinds": sorted(set(row.get("kind") for row in model.get("entities", [])))})

    legend = root.find(f".//{q('g')}[@data-legend-types]")
    expected_legend = list(dict.fromkeys(row["type"] for row in model.get("relations", [])))
    if any(row["direction"] == "unknown" for row in model.get("relations", [])):
        expected_legend.append("unknown")
    try:
        actual_legend = json.loads(legend.get("data-legend-types", "[]")) if legend is not None else []
    except json.JSONDecodeError:
        actual_legend = []
    if actual_legend != expected_legend:
        errors.append(issue("legend_coverage", "Legend relation types differ from model", expected=expected_legend, actual=actual_legend))
    checks.append({"check": "legend_coverage", "ok": actual_legend == expected_legend, "expected": expected_legend, "actual": actual_legend})
    if not view_box_valid(root.get("viewBox")):
        errors.append(issue("viewbox_invalid", "A valid four-number SVG viewBox is required"))

    report = {
        "schema_version": "graphical-abstract-svg-verification/v1",
        "checked_at_utc": utc_now(), "model": str(Path(args.model).resolve()),
        "svg": str(Path(args.svg).resolve()), "ok": not errors,
        "summary": {"errors": len(errors), "warnings": len(warnings), "raster_images": len(raster)},
        "checks": checks, "errors": errors, "warnings": warnings,
        "preview_review_required": True,
    }
    dump_json(args.out, report)
    print(json.dumps({"ok": report["ok"], "summary": report["summary"], "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


def view_box_valid(value: str | None) -> bool:
    try:
        numbers = [float(item) for item in (value or "").replace(",", " ").split()]
        return len(numbers) == 4 and numbers[2] > 0 and numbers[3] > 0
    except ValueError:
        return False


if __name__ == "__main__":
    raise SystemExit(main())
