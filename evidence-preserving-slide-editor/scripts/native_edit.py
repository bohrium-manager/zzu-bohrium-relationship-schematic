#!/usr/bin/env python3
"""Apply guarded, atomic text/notes edits to an actual native PPTX (never modify /input)."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from common import ContractError, check_evidence, ensure_new_stage_path, file_hash, normalize_sources, read_box, read_json, write_json
from native_parts import compare_snapshots, snapshot_presentation

SCHEMA = "evidence-preserving-changeset/v1"
NUMERIC = re.compile(r"(?<![\w.])[-+]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?")
SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _sha_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _positive(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ContractError(f"{label} must be a positive audited integer")
    return value


def _count_ok(number: int, limits: Any) -> bool:
    if limits is None:
        return True
    if not isinstance(limits, dict):
        raise ContractError("slide_count constraints must be explicit exact/min/max integers after reading the actual work order")
    for key in ("exact", "min", "max"):
        value = limits.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < (1 if key == "exact" else 0)):
            raise ContractError(f"slide_count.{key} must be a nonnegative explicit integer")
    if limits.get("exact") is not None and number != limits["exact"]:
        return False
    if limits.get("min") is not None and number < limits["min"]:
        return False
    if limits.get("max") is not None and number > limits["max"]:
        return False
    return True


def _numeric_tokens(value: str) -> set[str]:
    return set(NUMERIC.findall(value))


def _complex_text(shape: Any) -> bool:
    return bool(shape._element.xpath(
        ".//*[local-name()='oMath' or local-name()='oMathPara' or local-name()='fld' or "
        "local-name()='AlternateContent' or local-name()='oleObj' or local-name()='contentPart']"))


def _require_plain(shape: Any, operation: str) -> None:
    if not getattr(shape, "has_text_frame", False) or _complex_text(shape):
        raise ContractError(f"{operation}: only a plain native text shape is supported; preserve complex objects unchanged")


def _guard_text(shape: Any, operation: dict[str, Any]) -> str:
    expected = operation.get("expected_text")
    actual = shape.text if getattr(shape, "has_text_frame", False) else ""
    if not isinstance(expected, str) or expected != actual:
        raise ContractError(f"{operation['op_id']}: expected_text does not match the real target shape")
    supplied_hash = operation.get("expected_text_sha256")
    if not isinstance(supplied_hash, str) or not SHA256.fullmatch(supplied_hash):
        raise ContractError(f"{operation['op_id']}: a current expected_text_sha256 is required")
    if supplied_hash != _sha_text(expected):
        raise ContractError(f"{operation['op_id']}: expected_text_sha256 does not match expected_text")
    return expected


def _replace_plain(shape: Any, text: str) -> None:
    """Rebuild only an audited one-paragraph/simple text shape, preserving its direct style."""
    frame = shape.text_frame
    meaningful = [(p, r) for p in frame.paragraphs for r in p.runs if r.text]
    if len(frame.paragraphs) != 1 or len(meaningful) > 1:
        raise ContractError("replace_text needs one simple paragraph/run; use replace_paragraph or replace_run_text for richer blocks")
    template_ppr = copy.deepcopy(frame.paragraphs[0]._p.pPr)
    original_run = frame.paragraphs[0].runs[0] if frame.paragraphs[0].runs else None
    template_rpr = copy.deepcopy(original_run._r.rPr) if original_run is not None else None
    frame.clear()
    for line_number, value in enumerate(text.split("\n")):
        paragraph = frame.paragraphs[0] if line_number == 0 else frame.add_paragraph()
        existing = paragraph._p.pPr
        if existing is not None:
            paragraph._p.remove(existing)
        if template_ppr is not None:
            paragraph._p.insert(0, copy.deepcopy(template_ppr))
        run = paragraph.add_run()
        run.text = value
        if template_rpr is not None:
            current = run._r.rPr
            if current is not None:
                run._r.remove(current)
            run._r.insert(0, copy.deepcopy(template_rpr))


def _apply_text(prs: Any, op: dict[str, Any], slide: Any) -> dict[str, Any]:
    shape_id = _positive(op.get("target_shape_id"), "target_shape_id")
    matches = [shape for shape in slide.shapes if shape.shape_id == shape_id]
    if len(matches) != 1:
        raise ContractError(f"{op['op_id']}: the audited target_shape_id is absent or ambiguous")
    shape = matches[0]
    _guard_text(shape, op)
    kind = op["kind"]
    if kind == "add_slide":
        return {}
    if kind != "set_shape_geometry":
        _require_plain(shape, kind)
    if kind == "replace_text":
        new_text = op.get("new_text")
        if not isinstance(new_text, str):
            raise ContractError(f"{op['op_id']}: new_text must be an explicit string, never inferred")
        _replace_plain(shape, new_text)
    elif kind == "replace_run_text":
        old, new = op.get("old_text"), op.get("new_text")
        if not isinstance(old, str) or not old or not isinstance(new, str):
            raise ContractError("replace_run_text needs nonempty old_text and explicit new_text")
        occurrences = []
        for paragraph in shape.text_frame.paragraphs:
            for run in paragraph.runs:
                if old in run.text:
                    occurrences.append(run)
        if len(occurrences) != 1:
            raise ContractError("The requested text must occur wholly and exactly once within one native run; never flatten rich text")
        occurrences[0].text = occurrences[0].text.replace(old, new, 1)
    elif kind == "replace_paragraph":
        index = _positive(op.get("paragraph_ordinal"), "paragraph_ordinal")
        paragraphs = shape.text_frame.paragraphs
        if index > len(paragraphs):
            raise ContractError("paragraph_ordinal is beyond the target text shape")
        paragraph = paragraphs[index - 1]
        if len([run for run in paragraph.runs if run.text]) > 1:
            raise ContractError("A mixed-run paragraph is preserved; request an exact single-run replacement instead")
        new_text = op.get("new_text")
        if not isinstance(new_text, str):
            raise ContractError("replace_paragraph requires explicit new_text")
        template_rpr = copy.deepcopy(paragraph.runs[0]._r.rPr) if paragraph.runs else None
        paragraph.clear()
        run = paragraph.add_run()
        run.text = new_text
        if template_rpr is not None:
            current = run._r.rPr
            if current is not None:
                run._r.remove(current)
            run._r.insert(0, copy.deepcopy(template_rpr))
    elif kind == "set_shape_geometry":
        shape_type = getattr(getattr(shape, "shape_type", None), "name", None)
        if shape_type not in {"AUTO_SHAPE", "TEXT_BOX", "LINE", "PICTURE", "PLACEHOLDER"}:
            raise ContractError("Geometry editing is limited to audited ordinary shapes/pictures; groups, charts, tables and media are preserved unless explicitly unsupported")
        if _complex_text(shape):
            raise ContractError("Geometry editing does not reinterpret complex embedded objects")
        x, y, width, height = read_box(op)
        left, top = int(x * prs.slide_width), int(y * prs.slide_height)
        right, bottom = int((x + width) * prs.slide_width), int((y + height) * prs.slide_height)
        if right <= left or bottom <= top:
            raise ContractError("Rounded native EMU geometry must have positive width and height")
        before_geometry = {"left": shape.left, "top": shape.top, "width": shape.width, "height": shape.height}
        shape.left, shape.top, shape.width, shape.height = left, top, right - left, bottom - top
    else:
        raise ContractError(f"Unsupported text operation: {kind}")
    after_text = shape.text if getattr(shape, "has_text_frame", False) else None
    after_geometry = {"left": shape.left, "top": shape.top, "width": shape.width, "height": shape.height} if kind == "set_shape_geometry" else None
    return {"op_id": op["op_id"], "kind": kind, "native_slide_id": slide.slide_id,
            "target_shape_id": shape_id, "before_text": op["expected_text"], "after_text": after_text,
            "before_text_sha256": _sha_text(op["expected_text"]),
            "after_text_sha256": _sha_text(after_text) if after_text is not None else None,
            "before_geometry": before_geometry if kind == "set_shape_geometry" else None,
            "after_geometry": after_geometry,
            "reason": op.get("reason")}


def _apply_notes(slide: Any, op: dict[str, Any], expected_notes: str) -> dict[str, Any]:
    if not isinstance(op.get("expected_notes"), str) or op["expected_notes"] != expected_notes:
        raise ContractError(f"{op['op_id']}: expected_notes does not match actual notes-body text")
    mode = op.get("mode")
    if mode not in {"append", "replace"}:
        raise ContractError("set_notes needs an explicit append or replace; omission elsewhere preserves notes")
    body = op.get("body")
    if not isinstance(body, str) or not body.strip():
        raise ContractError("Meaningful speaker notes must have explicit nonempty body")
    text = expected_notes.rstrip() + "\n\n" + body if mode == "append" and expected_notes.strip() else body
    if op.get("notes_mode") == "preserve":
        raise ContractError("A notes preservation scope must not silently rewrite notes")
    target = slide.notes_slide.notes_text_frame
    target.text = text
    return {"op_id": op["op_id"], "kind": "set_notes", "mode": mode, "reason": op.get("reason"),
            "native_slide_id": slide.slide_id, "before_text": expected_notes, "after_text": text,
            "before_sha256": _sha_text(expected_notes), "after_sha256": _sha_text(text)}


def _select_slide(prs: Any, op: dict[str, Any], snapshots: list[dict[str, Any]]) -> tuple[Any, dict[str, Any]]:
    native = _positive(op.get("target_slide_id"), "target_slide_id")
    selected = [(slide, meta) for slide, meta in zip(prs.slides, snapshots) if slide.slide_id == native]
    if len(selected) != 1:
        raise ContractError(f"{op['op_id']}: native slide identity {native} does not uniquely resolve")
    slide, meta = selected[0]
    if op.get("source_ordinal") is not None and op["source_ordinal"] != meta["ordinal"]:
        raise ContractError(f"{op['op_id']}: audited ordinal and persistent slide identity disagree")
    return slide, meta


def _native_invariants(before: dict[str, Any], after: dict[str, Any], allowed: set[Any]) -> dict[str, Any]:
    """Fail if incidental edits reach untouched pages or pre-existing template parts."""
    prefixes = ("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/", "ppt/notesMasters/")
    serialization_only = []
    after_by_uid = {slide["uid"]: slide for slide in after["slides"]}
    for old in before["slides"]:
        new = after_by_uid.get(old["uid"])
        if new is None:
            continue  # Explicitly authorized deletion is compared separately.
        if old["slide_id"] in allowed:
            continue
        if old["partname"] != new["partname"]:
            raise ContractError("A non-target slide changed its native part identity")
        comparisons = (
            (old.get("xml_logical_sha256"), new.get("xml_logical_sha256"), "slide XML"),
            (old.get("rels_logical_sha256"), new.get("rels_logical_sha256"), "slide relationships"),
            (old["notes"].get("xml_logical_sha256"), new["notes"].get("xml_logical_sha256"), "notes XML"),
            (old["notes"].get("rels_logical_sha256"), new["notes"].get("rels_logical_sha256"), "notes relationships"),
        )
        if any(left != right for left, right, _ in comparisons):
            raise ContractError(f"A non-target slide changed outside authorized scope: native:{old['slide_id']}")
        if old.get("xml_raw_sha256") != new.get("xml_raw_sha256"):
            serialization_only.append(old["partname"])
    for name, part in before["package_parts"].items():
        if not name.startswith(prefixes):
            continue
        new_part = after["package_parts"].get(name)
        if new_part is None or part["logical_sha256"] != new_part["logical_sha256"]:
            raise ContractError(f"Pre-existing template/notes-master XML changed without structural approval: {name}")
        if part["raw_sha256"] != new_part["raw_sha256"]:
            serialization_only.append(name)
    for old_name, old_part in before["package_parts"].items():
        new_part = after["package_parts"].get(old_name)
        if new_part is not None and old_part["canonicalization"] == "binary-or-nonxml-raw-sha256":
            if old_part["logical_sha256"] != new_part["logical_sha256"]:
                raise ContractError(f"A pre-existing binary or non-XML native payload changed unexpectedly: {old_name}")
    return {"untargeted_slide_xml_notes_and_relationships_preserved": True,
            "preexisting_master_layout_theme_semantics_preserved": True,
            "preexisting_present_binary_payloads_preserved": True,
            "serialization_only_parts": serialization_only,
            "not_a_scientific_or_render_quality_certificate": True}


def apply_changes(source: Path, model: dict[str, Any], out: Path, sources: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any]]:
    from pptx import Presentation

    if model.get("schema") != SCHEMA or not isinstance(model.get("operations"), list):
        raise ContractError(f"Expected {SCHEMA} with an explicit operations array")
    if not model["operations"]:
        raise ContractError("A changeset cannot silently claim work without operations; use a version checkpoint with reason no_change")
    source_hash, expected_source = file_hash(source), model.get("base_deck_sha256")
    if not isinstance(expected_source, str) or source_hash != expected_source:
        raise ContractError("Stale or missing base_deck_sha256; re-audit the actual source before editing")
    base_lineage = model.get("lineage_map")
    if base_lineage is not None and (not isinstance(base_lineage, dict) or any(
            not isinstance(key, str) or not isinstance(value, str) for key, value in base_lineage.items())):
        raise ContractError("lineage_map must be the current version's string-to-string identity mapping")
    before = snapshot_presentation(source, base_lineage)
    by_id = {slide["slide_id"]: slide for slide in before["slides"]}
    scope = model.get("scope")
    if not isinstance(scope, dict) or not isinstance(scope.get("slide_ids"), list):
        raise ContractError("An explicit scope.slide_ids is required; do not infer authorization from a filename")
    allowed = set(scope["slide_ids"])
    constraints = model.get("constraints", {})
    prs = Presentation(str(source))
    if list(prs.slides) and [s.slide_id for s in prs.slides] != [s["slide_id"] for s in before["slides"]]:
        raise ContractError("Native python-pptx identity and OPC inventory disagree")
    records, origins = [], {"schema": "evidence-preserving-native-edit-origins/v1",
                            "lineage_map": dict(base_lineage or {})}
    occupied_text_targets: set[tuple[int, int]] = set()
    deleted_parts = {}
    maximum_native_id = max([slide["slide_id"] for slide in before["slides"] if isinstance(slide["slide_id"], int)] + [255])
    for op in model["operations"]:
        if not isinstance(op, dict) or op.get("kind") not in {
                "replace_text", "replace_run_text", "replace_paragraph", "set_notes",
                "set_shape_geometry", "move_slide", "add_slide", "delete_slide"}:
            raise ContractError("Every operation needs a supported explicit kind and op_id")
        if not isinstance(op.get("op_id"), str) or not op["op_id"] or not isinstance(op.get("reason"), str) or not op["reason"].strip():
            raise ContractError("Every operation needs a nonempty op_id and a concrete reason")
        if op["op_id"] in {record["op_id"] for record in records}:
            raise ContractError("Operation IDs must be unique")
        kind = op["kind"]
        if kind in {"replace_text", "replace_run_text", "replace_paragraph", "set_shape_geometry", "set_notes"}:
            slide, meta = _select_slide(prs, op, before["slides"])
            if slide.slide_id not in allowed:
                raise ContractError(f"{op['op_id']}: slide is outside the explicit work-order scope")
            if kind == "set_notes":
                if not scope.get("allow_notes") is True:
                    raise ContractError("Speaker-note edits need explicit allow_notes in the reviewed plan")
                if len(meta["notes"]["body_placeholders"]) > 1:
                    raise ContractError("Multiple notes-body placeholders require manual review, not an automatic overwrite")
                records.append(_apply_notes(slide, op, meta["notes"].get("body_text", "")))
                new_text = op.get("body", "")
            else:
                target_key = (slide.slide_id, op.get("target_shape_id"))
                if target_key in occupied_text_targets:
                    raise ContractError("Multiple edits to one object in one changeset have ambiguous preconditions")
                occupied_text_targets.add(target_key)
                if kind == "set_shape_geometry" and not scope.get("allow_geometry") is True:
                    raise ContractError("Geometry changes need an explicit allow_geometry scope")
                records.append(_apply_text(prs, op, slide))
                new_text = records[-1]["after_text"]
            # Geometry coordinates are layout instructions, not scientific text/data tokens.
            # Non-text pictures and connectors therefore do not have a text numeric guard to compare.
            added_numbers = (set() if kind == "set_shape_geometry" else
                             _numeric_tokens(new_text) - _numeric_tokens(op.get("expected_text", op.get("expected_notes", ""))))
            if op.get("evidence"):
                if sources is None:
                    raise ContractError("New scientific evidence requires the current scientific source index")
                labels = check_evidence(op["evidence"], sources, op["op_id"])
                records[-1]["source_labels"] = labels
                quoted = " ".join(entry.get("quote", "") for entry in op["evidence"])
                missing = added_numbers - _numeric_tokens(quoted)
                if missing:
                    raise ContractError(f"{op['op_id']}: newly introduced numeric tokens are not in the cited evidence: {sorted(missing)!r}")
            elif added_numbers:
                raise ContractError(f"{op['op_id']}: new scientific numeric tokens need source-bound evidence: {sorted(added_numbers)!r}")
            records[-1]["numeric_guard"] = {"new_tokens": sorted(added_numbers), "preservation_not_semantic_entailment": True}
        elif kind == "move_slide":
            if not scope.get("allow_reorder") is True:
                raise ContractError("Page reordering requires allow_reorder")
            slide, meta = _select_slide(prs, op, before["slides"])
            if slide.slide_id not in allowed:
                raise ContractError("Reordered slide is outside the explicit scope")
            target = _positive(op.get("to_ordinal"), "to_ordinal")
            if target > len(prs.slides):
                raise ContractError("to_ordinal exceeds the current page count")
            nodes = list(prs.slides._sldIdLst)
            old_index = meta["ordinal"] - 1
            nodes[old_index].getparent().remove(nodes[old_index])
            prs.slides._sldIdLst.insert(target - 1, nodes[old_index])
            records.append({"op_id": op["op_id"], "kind": kind, "native_slide_id": slide.slide_id,
                            "before_ordinal": meta["ordinal"], "after_ordinal": target, "reason": op["reason"]})
        elif kind == "add_slide":
            if not scope.get("allow_add") is True:
                raise ContractError("Adding a slide requires explicit allow_add and a source-bound work order")
            layout = op.get("layout")
            if isinstance(layout, int) and not isinstance(layout, bool):
                if layout < 0 or layout >= len(prs.slide_layouts):
                    raise ContractError("Audited layout index must be nonnegative and inside the actual template bounds")
                chosen = prs.slide_layouts[layout]
            elif isinstance(layout, str):
                matched = [entry for entry in prs.slide_layouts if entry.name == layout]
                if len(matched) != 1:
                    raise ContractError("New slide requires one exact real layout")
                chosen = matched[0]
            else:
                raise ContractError("New slide requires a real template layout index or exact name")
            slide = prs.slides.add_slide(chosen)
            node = list(prs.slides._sldIdLst)[-1]
            maximum_native_id += 1
            if maximum_native_id > 2147483647:
                raise ContractError("Native slide identifier space exhausted")
            node.set("id", str(maximum_native_id))
            uid = op.get("new_slide_uid")
            if not isinstance(uid, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,96}", uid):
                raise ContractError("Add slide requires a unique stable new_slide_uid")
            if uid in origins["lineage_map"].values():
                raise ContractError("Duplicate new_slide_uid")
            origins["lineage_map"][f"native:{maximum_native_id}"] = uid
            title = op.get("title")
            body = op.get("body")
            if not isinstance(title, str) or not title.strip() or not isinstance(body, str):
                raise ContractError("A new simple slide needs an explicit title and body")
            if slide.shapes.title is None:
                raise ContractError("Selected layout has insufficient title slots; choose an audited layout or report the constraint")
            slide.shapes.title.text = title
            body_slots = [shape for shape in slide.placeholders
                          if shape != slide.shapes.title and getattr(shape, "has_text_frame", False)
                          and (getattr(shape.placeholder_format.type, "name", None) in {"BODY", "OBJECT"}
                               or str(shape.placeholder_format.type).split(" (")[0] in {"BODY", "OBJECT"})]
            if not body_slots:
                raise ContractError("Selected layout has insufficient body slots; do not silently cover it with a caption-sized text box")
            body_slots[0].text = body
            added_numbers = _numeric_tokens(title + " " + body)
            if op.get("evidence"):
                if sources is None:
                    raise ContractError("A new scientific slide needs its real source index")
                quoted = " ".join(entry.get("quote", "") for entry in op["evidence"])
                labels = check_evidence(op["evidence"], sources, op["op_id"])
                missing = added_numbers - _numeric_tokens(quoted)
                if missing:
                    raise ContractError(f"New slide contains numeric tokens absent from cited evidence: {sorted(missing)!r}")
            elif added_numbers:
                raise ContractError("A new slide introduces scientific numbers without source-bound evidence")
            records.append({"op_id": op["op_id"], "kind": kind, "reason": op["reason"],
                            "new_slide_uid": uid, "new_native_slide_id": maximum_native_id,
                            "layout": chosen.name, "title": title, "body": body,
                            "evidence": op.get("evidence", []), "source_labels": labels if op.get("evidence") else []})
        elif kind == "delete_slide":
            if not scope.get("allow_remove") is True:
                raise ContractError("Page deletion requires explicit allow_remove")
            slide, meta = _select_slide(prs, op, before["slides"])
            if slide.slide_id not in allowed:
                raise ContractError("Deleted slide is outside the explicit preservation/edit scope")
            linked = [other["uid"] for other in before["slides"] if other["uid"] != meta["uid"]
                      and any(r["type_name"] == "slide" and r.get("target_partname") == meta["partname"]
                              for r in other.get("relations", []))]
            if linked:
                raise ContractError("Cannot delete a slide with internal slide links from other pages without an explicit reviewed link-edit plan")
            deleted_parts[slide.slide_id] = meta["partname"]
            node = list(prs.slides._sldIdLst)[meta["ordinal"] - 1]
            rid = node.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
            prs.slides._sldIdLst.remove(node)
            prs.part.drop_rel(rid)
            records.append({"op_id": op["op_id"], "kind": kind, "native_slide_id": slide.slide_id,
                            "ordinal": meta["ordinal"], "reason": op["reason"]})
    if not _count_ok(len(prs.slides), constraints.get("slide_count")):
        raise ContractError("Actual page count violates the normalized slide-count constraints; no candidate is accepted")
    for term in constraints.get("preserve_terms", []):
        if not isinstance(term, str) or not term or term not in "\n".join(shape.text for slide in prs.slides for shape in slide.shapes if getattr(shape, "has_text_frame", False)):
            raise ContractError(f"Required terminology was not preserved verbatim: {term!r}")
    if out.resolve() == source.resolve() or out.exists():
        raise ContractError("Candidate must be a new file and must never overwrite the starting deck")
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = tempfile.NamedTemporaryFile(prefix=".guarded-edit-", suffix=".pptx", dir=out.parent, delete=False)
    temporary_path = Path(temporary.name)
    temporary.close()
    try:
        prs.save(str(temporary_path))
        after = snapshot_presentation(temporary_path, origins["lineage_map"])
        if not _count_ok(len(after["slides"]), constraints.get("slide_count")):
            raise ContractError("Saved-candidate page count differs from the required count")
        if deleted_parts:
            remaining = ", ".join(rel.get("target_partname", "") or "" for slide in after["slides"] for rel in slide["relations"])
            for removed in deleted_parts.values():
                if removed in remaining:
                    raise ContractError("A removed page remains internally linked; no candidate was accepted")
        origins["operations"] = records
        origins["source_sha256"] = source_hash
        origins["candidate_sha256"] = file_hash(temporary_path)
        diff = compare_snapshots(before, after)
        invariants = _native_invariants(before, after, allowed)
        # Promote only a fully guarded candidate to its staging name, never to /input
        # or a previously accepted delivery path.
        os.replace(temporary_path, out)
    finally:
        if temporary_path.exists():
            temporary_path.unlink()
    report = {"schema": "evidence-preserving-native-edit-report/v1",
              "source_sha256": source_hash, "candidate_sha256": file_hash(out),
              "candidate_path": str(out.resolve()), "operation_count": len(records),
              "slide_count": len(after["slides"]), "diff": diff, "operations": records,
              "native_invariants": invariants,
              "allowed_scope_is_not_entailment_review": True,
              "preserved_input_bytes": file_hash(source) == source_hash}
    return origins, report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--input-root", default="/input")
    parser.add_argument("--changeset", required=True)
    parser.add_argument("--sources", help="Resolved scientific-source index, required for new evidence")
    parser.add_argument("--out", required=True)
    parser.add_argument("--origins", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    try:
        model = read_json(args.changeset)
        case = read_json(args.case)
        if not isinstance(case, dict) or "case_id" not in case or model.get("case_id") != case["case_id"]:
            raise ContractError("The changeset must preserve the actual case_id")
        if not isinstance(model.get("schema"), str) or model["schema"] != SCHEMA:
            raise ContractError(f"Expected schema {SCHEMA}")
        input_root = Path(args.input_root).expanduser().resolve()
        protected_files = (args.source, args.case, args.changeset) + ((args.sources,) if args.sources else ())
        resolved_outputs = {}
        for name, suffix in (("out", ".pptx"), ("origins", ".json"), ("report", ".json")):
            resolved = ensure_new_stage_path(getattr(args, name), protected_roots=(input_root,), protected_files=protected_files)
            if resolved.suffix.casefold() != suffix:
                raise ContractError(f"--{name} must use the required {suffix} extension")
            resolved_outputs[name] = resolved
        if len(set(resolved_outputs.values())) != 3:
            raise ContractError("Candidate, origins and report must be three distinct new staging paths")
        output = resolved_outputs["out"]
        sources = normalize_sources(read_json(args.sources)) if args.sources else None
        origins, report = apply_changes(Path(args.source).resolve(), model, output, sources)
        write_json(args.origins, origins)
        write_json(args.report, report)
        print(json.dumps({"candidate": str(Path(args.out).resolve()), "operations": report["operation_count"],
                          "slides": report["slide_count"], "source_unchanged": report["preserved_input_bytes"]}, ensure_ascii=False))
    except (ContractError, ImportError, ValueError, OSError) as error:
        parser.exit(2, f"error: {error}")


if __name__ == "__main__":
    main()
