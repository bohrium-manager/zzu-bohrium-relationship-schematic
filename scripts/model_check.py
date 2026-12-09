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
        check_evidence(entity.get("evidence"), where, sources, indexed, errors, warnings, require=True)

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
        if relation.get("type") in {"binds", "associated"} and relation.get("direction") not in {"undirected", "unknown"}:
            warnings.append(issue("noncausal_direction", "Binding/association normally uses undirected unless the source establishes directionality", where))
        check_evidence(relation.get("evidence"), where, sources, indexed, errors, warnings, require=True)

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

    report = {
        "schema_version": "evidence-schematic-model-check/v1",
        "checked_at_utc": utc_now(),
        "model": str(Path(args.model).resolve()),
        "source_index": str(Path(args.index).resolve()) if args.index else None,
        "ok": not errors,
        "counts": {
            "entities": len(entities_list), "relations": len(relations_list),
            "groups": len(groups_list), "sources": len(sources_list),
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
