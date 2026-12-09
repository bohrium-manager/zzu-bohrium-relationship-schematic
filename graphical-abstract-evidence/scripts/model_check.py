#!/usr/bin/env python3
"""Validate scientific model structure, references, and evidence read-back."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from common import (
    DIRECTIONS, RELATION_TYPES, SCHEMA_VERSION, dump_json, issue, load_json,
    norm_text, utc_now, valid_id,
)

LOCATOR_RE = re.compile(r"^(.+)#(page=(\d+)|line=(\d+)(?:-(\d+))?)$")


def scope_text(record: dict[str, Any], locator: str) -> tuple[str | None, str | None]:
    match = LOCATOR_RE.fullmatch(locator)
    if not match:
        return None, "locator must end in #page=N or #line=N-M"
    path, mode = match.group(1), match.group(2)
    if path != record.get("path") and path != record.get("input_path"):
        return None, f"locator path {path!r} does not match indexed path {record.get('path')!r}"
    if mode.startswith("page="):
        page = int(match.group(3))
        for row in record.get("pages", []):
            if row.get("page") == page:
                return "\n".join(line.get("text", "") for line in row.get("lines", [])), None
        return None, f"page {page} not present in extracted source"
    start = int(match.group(4))
    end = int(match.group(5) or start)
    if end < start:
        return None, "line range end precedes start"
    lines = [row.get("text", "") for row in record.get("lines", []) if start <= row.get("line", -1) <= end]
    if not lines:
        return None, f"lines {start}-{end} not present in extracted source"
    return "\n".join(lines), None


def check_evidence(
    evidence: Any, owner: str, sources: dict[str, dict[str, Any]],
    indexed: dict[str, dict[str, Any]], errors: list[dict[str, Any]],
    warnings: list[dict[str, Any]], require: bool,
) -> None:
    if not isinstance(evidence, list) or not evidence:
        target = errors if require else warnings
        target.append(issue("evidence_missing", f"{owner} has no evidence", owner))
        return
    for number, item in enumerate(evidence, 1):
        where = f"{owner}.evidence[{number}]"
        if not isinstance(item, dict):
            errors.append(issue("evidence_shape", "Evidence must be an object", where))
            continue
        source_id = item.get("source")
        quote = item.get("quote")
        locator = item.get("locator")
        if source_id not in sources:
            errors.append(issue("evidence_source_unknown", f"Unknown source {source_id!r}", where))
            continue
        if not isinstance(quote, str) or not norm_text(quote):
            errors.append(issue("evidence_quote_empty", "A non-empty verbatim quote is required", where))
        if not isinstance(locator, str) or not locator:
            errors.append(issue("evidence_locator_empty", "A page or line locator is required", where))
            continue
        if not indexed:
            warnings.append(issue("evidence_not_checked", "No source index supplied; evidence existence was not checked", where))
            continue
        source = sources[source_id]
        record = indexed.get(source.get("path", ""))
        if record is None:
            errors.append(issue("source_not_indexed", f"Source {source.get('path')!r} is absent from source index", where))
            continue
        if record.get("status") not in {"ok", "partial"}:
            warnings.append(issue("evidence_unavailable", f"Source extraction status is {record.get('status')}; verify with OCR/parser", where))
            continue
        text, error = scope_text(record, locator)
        if error:
            errors.append(issue("evidence_locator_invalid", error, where))
        elif isinstance(quote, str) and norm_text(quote) not in norm_text(text or ""):
            errors.append(issue("evidence_quote_not_found", "Quote was not found verbatim in the specified source scope after whitespace normalization", where))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    parser.add_argument("--index", help="source_index.json for evidence read-back")
    parser.add_argument("--out", help="Write machine-readable report")
    args = parser.parse_args()
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    try:
        model = load_json(args.model)
    except Exception as exc:
        model = {}
        errors.append(issue("model_unreadable", f"{type(exc).__name__}: {exc}"))
    index_data = load_json(args.index) if args.index else None
    indexed: dict[str, dict[str, Any]] = {}
    if isinstance(index_data, dict):
        for record in index_data.get("files", []):
            indexed[record.get("path", "")] = record
            indexed[record.get("input_path", "")] = record

    if model.get("schema_version") != SCHEMA_VERSION:
        errors.append(issue("schema_version", f"Expected {SCHEMA_VERSION}", "schema_version"))
    if not model.get("case_id"):
        errors.append(issue("case_id_missing", "case_id is required", "case_id"))
    if not isinstance(model.get("title"), str) or not model.get("title", "").strip():
        errors.append(issue("title_missing", "A non-empty title is required", "title"))

    sources_list = model.get("sources") if isinstance(model.get("sources"), list) else []
    sources: dict[str, dict[str, Any]] = {}
    for pos, source in enumerate(sources_list):
        where = f"sources[{pos}]"
        if not isinstance(source, dict) or not valid_id(source.get("id")):
            errors.append(issue("source_id_invalid", "Source id is missing or invalid", where))
            continue
        if source["id"] in sources:
            errors.append(issue("source_id_duplicate", source["id"], where))
        sources[source["id"]] = source
        if not source.get("path"):
            errors.append(issue("source_path_missing", "Source path is required", where))
        if "version" not in source:
            warnings.append(issue("source_version_unspecified", "Use null when the actual material does not state a version", where))
        if indexed:
            record = indexed.get(source.get("path", ""))
            if record is None:
                errors.append(issue("source_not_indexed", source.get("path", ""), where))
            elif source.get("sha256") != record.get("sha256"):
                errors.append(issue("source_hash_mismatch", "Model source SHA-256 differs from actual index", where))

    entities_list = model.get("entities") if isinstance(model.get("entities"), list) else []
    relations_list = model.get("relations") if isinstance(model.get("relations"), list) else []
    groups_list = model.get("groups") if isinstance(model.get("groups"), list) else []
    entities: dict[str, dict[str, Any]] = {}
    allowed_kinds = {"tank", "pump", "reactor", "valve", "heat_exchanger", "column", "chamber", "sensor", "controller", "instrument", "separator", "feed", "waste", "process_step", "milestone", "decision", "gene", "protein", "protein_family", "complex", "cell_type", "small_molecule", "molecule", "ion", "receptor", "material", "sample", "organism", "device", "process", "other"}
    used_steps: dict[int, str] = {}
    for pos, entity in enumerate(entities_list):
        where = f"entities[{pos}]"
        if not isinstance(entity, dict) or not valid_id(entity.get("id")):
            errors.append(issue("entity_id_invalid", "Entity id is missing or invalid", where))
            continue
        entity_id = entity["id"]
        if entity_id in entities:
            errors.append(issue("entity_id_duplicate", entity_id, where))
        entities[entity_id] = entity
        if not isinstance(entity.get("label"), str) or not entity.get("label", "").strip():
            errors.append(issue("entity_label_missing", "Entity label is required", where))
        if entity.get("kind") not in allowed_kinds:
            errors.append(issue("entity_kind_unsupported", "Use a declared scientific category or other with the exact source label; never infer domain from an input filename", where))
        aliases = entity.get("aliases", [])
        if not isinstance(aliases, list):
            errors.append(issue("entity_aliases_invalid", "aliases must be a list", where))
        else:
            for alias_pos, alias in enumerate(aliases):
                alias_where = f"{where}.aliases[{alias_pos}]"
                if not isinstance(alias, dict) or not alias.get("name"):
                    errors.append(issue("entity_alias_missing", "Alias requires a surface name and evidence", alias_where))
                else:
                    alias_evidence = alias.get("evidence")
                    check_evidence(alias_evidence if isinstance(alias_evidence, list) else [alias_evidence], alias_where, sources, indexed, errors, warnings, require=True)
        check_evidence(entity.get("evidence"), where, sources, indexed, errors, warnings, require=True)
        step = entity.get("step")
        if step is not None:
            if not isinstance(step, int) or isinstance(step, bool) or step < 1:
                errors.append(issue("step_number_invalid", "A step must be a source-supported positive integer; do not invent renumbering", where))
            elif step in used_steps:
                errors.append(issue("step_number_duplicate", f"Step {step} is already assigned to {used_steps[step]}", where))
            else:
                used_steps[step] = entity_id
        ports = entity.get("ports", [])
        if not isinstance(ports, list):
            errors.append(issue("ports_invalid", "ports must be a list", where))
            continue
        port_ids: set[str] = set()
        for port_pos, port in enumerate(ports):
            port_where = f"{where}.ports[{port_pos}]"
            if not isinstance(port, dict) or not valid_id(port.get("id")):
                errors.append(issue("port_id_invalid", "A port requires a stable local id", port_where)); continue
            if port["id"] in port_ids:
                errors.append(issue("port_id_duplicate", port["id"], port_where))
            port_ids.add(port["id"])
            if port.get("side") not in {"north", "south", "east", "west"}:
                errors.append(issue("port_side_invalid", "Use north/south/east/west as layout specifications, not unstated physical facts", port_where))
            if not isinstance(port.get("offset"), (int, float)) or isinstance(port.get("offset"), bool) or not 0 < float(port.get("offset", 0)) < 1:
                errors.append(issue("port_offset_invalid", "Offset must be an interior fraction between 0 and 1", port_where))
            if not isinstance(port.get("label"), str) or not port.get("label", "").strip():
                errors.append(issue("port_label_missing", "Port labels must identify the actual or explicitly schematic interface", port_where))
            if port.get("direction") not in {"in", "out", "bidirectional", "signal", "unknown", None}:
                errors.append(issue("port_direction_invalid", "Use in/out/bidirectional/signal/unknown", port_where))
            check_evidence(port.get("evidence"), port_where, sources, indexed, errors, warnings, require=True)

    relations: dict[str, dict[str, Any]] = {}
    for pos, relation in enumerate(relations_list):
        where = f"relations[{pos}]"
        if not isinstance(relation, dict) or not valid_id(relation.get("id")):
            errors.append(issue("relation_id_invalid", "Relation id is missing or invalid", where))
            continue
        relation_id = relation["id"]
        if relation_id in relations:
            errors.append(issue("relation_id_duplicate", relation_id, where))
        relations[relation_id] = relation
        if relation.get("source") not in entities:
            errors.append(issue("relation_source_unknown", str(relation.get("source")), where))
        if relation.get("target") not in entities:
            errors.append(issue("relation_target_unknown", str(relation.get("target")), where))
        if relation.get("source") == relation.get("target"):
            warnings.append(issue("relation_self_loop", "Self-loop requires careful visual inspection", where))
        if relation.get("type") not in RELATION_TYPES:
            errors.append(issue("relation_type_invalid", str(relation.get("type")), where))
        if relation.get("direction") not in DIRECTIONS:
            errors.append(issue("relation_direction_invalid", str(relation.get("direction")), where))
        if relation.get("direction") == "unknown":
            warnings.append(issue("direction_uncertain", "Unknown direction will be drawn dashed with a question mark", where))
        if relation.get("type") == "modifies" and not relation.get("mechanism"):
            warnings.append(issue("modification_mechanism_unspecified", "Keep the modification generic unless the material identifies phosphorylation, ubiquitination, etc.", where))
        if relation.get("type") in {"binds", "associated"} and relation.get("direction") not in {"undirected", "unknown"}:
            warnings.append(issue("noncausal_direction", "Binding/association normally uses undirected unless the source establishes directionality", where))
        check_evidence(relation.get("evidence"), where, sources, indexed, errors, warnings, require=True)
        effective_source, effective_target = (relation.get("target"), relation.get("source")) if relation.get("direction") == "reverse" else (relation.get("source"), relation.get("target"))
        source_ports = {row.get("id") for row in entities.get(effective_source, {}).get("ports", [])}
        target_ports = {row.get("id") for row in entities.get(effective_target, {}).get("ports", [])}
        if relation.get("type") in {"transports", "controls"}:
            if not relation.get("source_port") or not relation.get("target_port"):
                errors.append(issue("connection_ports_required", "A material/energy/data connection must identify both effective endpoint ports", where))
            if relation.get("type") == "transports" and not relation.get("medium"):
                errors.append(issue("flow_medium_missing", "Declare material/energy/data/sample/gas/liquid/waste/recycle or explicitly unknown", where))
        if relation.get("source_port") and relation.get("source_port") not in source_ports:
            errors.append(issue("source_port_unknown", str(relation.get("source_port")), where, entity=effective_source))
        if relation.get("target_port") and relation.get("target_port") not in target_ports:
            errors.append(issue("target_port_unknown", str(relation.get("target_port")), where, entity=effective_target))
        if relation.get("medium") == "unknown":
            warnings.append(issue("flow_medium_unknown", "Keep an explicitly unknown medium in the exception list", where))
        if relation.get("route") not in {None, "", "outer_left", "outer_right"}:
            errors.append(issue("route_invalid", "Only explicitly requested outer_left/outer_right detour routes are supported", where))

    if used_steps and sorted(used_steps) != list(range(min(used_steps), max(used_steps) + 1)):
        warnings.append(issue("step_number_gap", "Preserve the observed numbering gap and explain it; do not silently renumber", steps=sorted(used_steps)))

    panels_list = model.get("panels", [])
    if not isinstance(panels_list, list):
        errors.append(issue("panels_invalid", "panels must be a list of typed narration cards"))
        panels_list = []
    seen_panel_ids: set[str] = set()
    seen_roles: set[str] = set()
    seen_orders: set[int] = set()
    covered_nodes: set[str] = set()
    covered_relations: set[str] = set()
    chart_ids = {row.get("id") for row in model.get("charts", []) if isinstance(row, dict)}
    for pos, panel in enumerate(panels_list):
        where = f"panels[{pos}]"
        if not isinstance(panel, dict) or not valid_id(panel.get("id")):
            errors.append(issue("panel_id_invalid", "Narration panels require stable IDs", where)); continue
        if panel["id"] in seen_panel_ids:
            errors.append(issue("panel_id_duplicate", panel["id"], where))
        seen_panel_ids.add(panel["id"])
        role = panel.get("role")
        if role not in {"question", "method", "result", "conclusion"}:
            errors.append(issue("panel_role_invalid", "Use question/method/result/conclusion from the actual abstract narrative", where))
        elif role in seen_roles:
            errors.append(issue("panel_role_duplicate", role, where))
        else:
            seen_roles.add(role)
        order = panel.get("order")
        if not isinstance(order, int) or isinstance(order, bool) or order < 1:
            errors.append(issue("panel_order_invalid", "Panel reading order must be a positive integer", where))
        elif order in seen_orders:
            errors.append(issue("panel_order_duplicate", str(order), where))
        else:
            seen_orders.add(order)
        if not isinstance(panel.get("summary"), str) or not norm_text(panel["summary"]):
            errors.append(issue("panel_summary_missing", "Panel summary must preserve the source-supported research point", where))
        check_evidence(panel.get("evidence"), where, sources, indexed, errors, warnings, require=True)
        for key, known, covered in (("entity_ids", set(entities), covered_nodes), ("relation_ids", set(relations), covered_relations), ("chart_ids", chart_ids, set())):
            value = panel.get(key, [])
            if not isinstance(value, list):
                errors.append(issue("panel_links_invalid", f"{key} must be a list of existing IDs", where)); continue
            for item in value:
                if item not in known:
                    errors.append(issue("panel_link_unknown", f"{key}: {item}", where))
                covered.add(item)
        if not any(panel.get(key) for key in ("entity_ids", "relation_ids", "chart_ids")):
            warnings.append(issue("panel_without_graphic_links", "Textual context is allowed, but scientific review must confirm it is not a lost method/result/figure identity", where, role=role))
    semantic_ids: set[str] = set()
    for row in [*entities_list, *relations_list, *groups_list, *panels_list, *(model.get("regions", []) if isinstance(model.get("regions", []), list) else [])]:
        if isinstance(row, dict) and row.get("id") in semantic_ids:
            errors.append(issue("semantic_id_duplicate", "Entity, relation, group, region and panel ids must be globally distinct for source-preserving editing", row.get("id")))
        elif isinstance(row, dict) and row.get("id"):
            semantic_ids.add(row["id"])
    if panels_list:
        role_order = [row.get("role") for row in sorted(panels_list, key=lambda row: row.get("order", 0)) if isinstance(row, dict)]
        if role_order and role_order not in ([], ["question", "method", "result", "conclusion"]):
            errors.append(issue("abstract_narrative_order", "The structured abstract path must be question→method→result→conclusion; omit panels when a workorder requires faithful original-figure reconstruction", current_order=role_order))
        missing_roles = {"question", "method", "result", "conclusion"} - seen_roles
        if missing_roles:
            errors.append(issue("abstract_roles_incomplete", "Four source-supported narrative roles are required for an abstract figure when panels are used", roles=sorted(missing_roles)))
        for entity_id in sorted(set(entities) - covered_nodes):
            warnings.append(issue("entity_not_mapped_to_panel", "Review whether this is secondary detail; record omitted information rather than silently removing it", entity_id))
        for relation_id in sorted(set(relations) - covered_relations):
            warnings.append(issue("relation_not_mapped_to_panel", "Review whether this is a secondary relation; do not suppress a core causal step", relation_id))

    grouped: dict[str, str] = {}
    group_ids: set[str] = set()
    for pos, group in enumerate(groups_list):
        where = f"groups[{pos}]"
        if not isinstance(group, dict) or not valid_id(group.get("id")):
            errors.append(issue("group_id_invalid", "Group id is missing or invalid", where))
            continue
        if group["id"] in group_ids:
            errors.append(issue("group_id_duplicate", group["id"], where))
        group_ids.add(group["id"])
        members = group.get("members") if isinstance(group.get("members"), list) else []
        if len(members) < 1:
            errors.append(issue("group_empty", "Containment group must have at least one member", where))
        for member in members:
            if member not in entities:
                errors.append(issue("group_member_unknown", str(member), where))
            if member in grouped:
                errors.append(issue("group_membership_overlap", f"{member} occurs in both {grouped[member]} and {group['id']}; nested/overlap layout is not supported", where))
            grouped[member] = group["id"]
        check_evidence(group.get("evidence"), where, sources, indexed, errors, warnings, require=True)

    adjacency = {entity_id: [] for entity_id in entities}
    for relation in relations_list:
        if relation.get("direction") in {"forward", "reverse"}:
            src, dst = relation.get("source"), relation.get("target")
            if relation.get("direction") == "reverse":
                src, dst = dst, src
            if src in adjacency and dst in adjacency:
                adjacency[src].append(dst)
    visiting: set[str] = set()
    visited: set[str] = set()
    cyclic: set[str] = set()
    def visit(node: str) -> None:
        if node in visiting:
            cyclic.add(node)
            return
        if node in visited:
            return
        visiting.add(node)
        for nxt in adjacency.get(node, []):
            visit(nxt)
        visiting.remove(node)
        visited.add(node)
    for entity_id in entities:
        visit(entity_id)
    if cyclic:
        warnings.append(issue("cycle_in_rank_graph", "Directed cycle requires same-rank/local routing", nodes=sorted(cyclic)))

    regions_list = model.get("regions", [])
    localizations_list = model.get("localizations", [])
    if not isinstance(regions_list, list) or not isinstance(localizations_list, list):
        errors.append(issue("localization_sections_invalid", "regions and localizations must be lists"))
        regions_list, localizations_list = [], []
    regions: dict[str, dict[str, Any]] = {}
    region_orders: set[int] = set()
    for pos, region in enumerate(regions_list):
        where = f"regions[{pos}]"
        if not isinstance(region, dict) or not valid_id(region.get("id")):
            errors.append(issue("region_id_invalid", "Region id is missing or invalid", where)); continue
        if region["id"] in regions:
            errors.append(issue("region_id_duplicate", region["id"], where))
        regions[region["id"]] = region
        if region.get("kind") not in {"stage", "zone", "compartment", "membrane"}:
            errors.append(issue("region_kind_invalid", "Use stage/zone for engineering layout, or explicitly evidenced compartment/membrane", where))
        if not isinstance(region.get("label"), str) or not region.get("label", "").strip():
            errors.append(issue("region_label_missing", "Region label is required", where))
        if not isinstance(region.get("order"), int) or isinstance(region.get("order"), bool):
            errors.append(issue("region_order_invalid", "Use a source/layout-specific integer order, not a presumed universal cell topology", where))
        elif region["order"] in region_orders:
            errors.append(issue("region_order_duplicate", str(region["order"]), where))
        else:
            region_orders.add(region["order"])
        check_evidence(region.get("evidence"), where, sources, indexed, errors, warnings, require=True)
    localized: dict[str, str] = {}
    membrane_ranks: dict[str, set[int]] = {}
    for pos, loc in enumerate(localizations_list):
        where = f"localizations[{pos}]"
        if not isinstance(loc, dict):
            errors.append(issue("localization_invalid", "Localization must be an object", where)); continue
        entity_id, region_id = loc.get("entity"), loc.get("region")
        if entity_id not in entities:
            errors.append(issue("localization_entity_unknown", str(entity_id), where))
        if region_id not in regions:
            errors.append(issue("localization_region_unknown", str(region_id), where))
        if entity_id in localized:
            errors.append(issue("entity_multiple_localizations", "One SVG entity cannot occupy two regions; represent source-stated molecular states as distinct IDs", where))
        localized[entity_id] = region_id
        expected_placement = "membrane" if regions.get(region_id, {}).get("kind") == "membrane" else "inside"
        if loc.get("placement") != expected_placement:
            errors.append(issue("localization_placement_mismatch", f"Expected {expected_placement} for this region kind", where))
        check_evidence(loc.get("evidence"), where, sources, indexed, errors, warnings, require=True)
    if regions_list:
        for entity_id in entities:
            if entity_id not in localized:
                warnings.append(issue("entity_localization_unspecified", "This entity remains outside declared regions; do not infer missing localization", path=entity_id))
        # The renderer reports a hard error if a membrane has multiple y ranks.

    report = {
        "schema_version": "graphical-abstract-model-check/v1",
        "checked_at_utc": utc_now(),
        "model": str(Path(args.model).resolve()),
        "source_index": str(Path(args.index).resolve()) if args.index else None,
        "ok": not errors,
        "counts": {
            "entities": len(entities_list), "relations": len(relations_list),
            "groups": len(groups_list), "sources": len(sources_list),
            "regions": len(regions_list), "localizations": len(localizations_list),
            "ports": sum(len(row.get("ports", [])) for row in entities_list),
            "numbered_steps": len(used_steps),
            "panels": len(panels_list), "panel_entity_links": len(covered_nodes), "panel_relation_links": len(covered_relations),
            "errors": len(errors), "warnings": len(warnings),
        },
        "errors": errors,
        "warnings": warnings,
    }
    if args.out:
        dump_json(args.out, report)
    print(json.dumps({"ok": report["ok"], "counts": report["counts"], "errors": errors, "warnings": warnings}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
