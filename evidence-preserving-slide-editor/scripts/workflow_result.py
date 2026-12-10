#!/usr/bin/env python3
"""Bind current PPTX/PDF/PNG, source, notes and native-version evidence to the actual contract."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import time
import unicodedata
from pathlib import Path
from typing import Any

from common import ContractError, attach_diagnostics, check_evidence, file_hash, normal_text, normalize_sources, read_json, write_json
from native_parts import SNAPSHOT_SCHEMA, compare_snapshots, snapshot_presentation
from render_deck import visual_review_status


def contract_fields(contract: Any) -> dict[str, dict[str, Any]]:
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            return contract["properties"]
        if "fields" in contract:
            return contract_fields(contract["fields"])
        return contract
    if isinstance(contract, list):
        fields: dict[str, dict[str, Any]] = {}
        for item in contract:
            if isinstance(item, str) and item:
                fields[item] = {}
            elif isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"]:
                fields[item["name"]] = item
            else:
                raise ContractError("Unsupported output_contract entry; retain it and report a reviewed binding need")
        return fields
    raise ContractError("Cannot interpret original output_contract as root field names")


def expected_type(spec: Any) -> str | list[str] | None:
    return spec.get("type") if isinstance(spec, dict) and isinstance(spec.get("type"), (str, list)) else None


def matches_type(value: Any, kind: str | list[str] | None) -> bool:
    if kind is None:
        return True
    if isinstance(kind, list):
        return bool(kind) and all(isinstance(v, str) for v in kind) and any(matches_type(value, item) for item in kind)
    checks = {"string": lambda: isinstance(value, str),
              "object": lambda: isinstance(value, dict), "array": lambda: isinstance(value, list),
              "number": lambda: isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value),
              "integer": lambda: isinstance(value, int) and not isinstance(value, bool),
              "boolean": lambda: isinstance(value, bool), "null": lambda: value is None}
    return checks[kind]() if kind in checks else False


def _declared_matches(value: Any, spec: Any) -> bool:
    if not isinstance(spec, dict):
        return True
    if "const" in spec and value != spec["const"]:
        return False
    if "enum" in spec:
        if not isinstance(spec["enum"], list) or not spec["enum"] or value not in spec["enum"]:
            return False
    return True


def _nested_required_truth(value: Any, spec: Any) -> bool:
    if not isinstance(spec, dict) or not isinstance(value, dict):
        return True
    required = spec.get("required", [])
    if isinstance(required, list) and any(name not in value or value[name] is None for name in required):
        return False
    properties = spec.get("properties", {})
    if spec.get("additionalProperties") is False and isinstance(properties, dict) and set(value) - set(properties):
        return False
    if isinstance(properties, dict):
        for name, child in properties.items():
            if not isinstance(child, dict) or name not in value:
                continue
            if not matches_type(value[name], expected_type(child)) or not _nested_required_truth(value[name], child):
                return False
    return True


def _source_report(source: dict[str, Any]) -> dict[str, Any]:
    keys = ("id", "path", "document_type", "sha256")
    return {key: source.get(key) for key in keys if key in source}


def _check_render(deck: Path, snapshot: dict[str, Any], report: Any, pages: list[Path]) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    checks: list[dict[str, Any]] = [{"check_id": "pptx_native_opc_readable", "status": "pass",
                                     "observed_value": {"slides": len(snapshot["slides"]), "deck_sha256": snapshot["source_sha256"]}}]
    failures = []
    if not snapshot["slides"]:
        failures.append("The delivered PPTX contains no slides")
    if not isinstance(report, dict):
        return checks + [{"check_id": "actual_pdf_png_render", "status": "fail", "reason": "No usable real render report"}] , [], failures + ["No current PDF/PNG render was produced"]
    if report.get("presentation_sha256") != file_hash(deck):
        failures.append("Render belongs to a different PPTX revision")
    pdf_path = Path(report.get("pdf_path", ""))
    pdf_ok = pdf_path.is_file() and not pdf_path.is_symlink() and pdf_path.suffix.lower() == ".pdf" and report.get("pdf_sha256") == file_hash(pdf_path)
    if not pdf_ok:
        failures.append("The reported PDF is missing, stale, or not a regular PDF file")
    else:
        if not pdf_path.read_bytes().startswith(b"%PDF-"):
            pdf_ok = False
            failures.append("The reported export is not an actual PDF")
        pages.append(pdf_path)
    previews = report.get("previews", [])
    if not isinstance(previews, list) or len(previews) != len(snapshot["slides"]):
        previews = []
        failures.append("Rendered PNG count does not match the current PPTX")
    actual_previews = []
    for item in previews:
        path = Path(item.get("path", ""))
        if not path.is_file() or path.is_symlink() or path.suffix.lower() != ".png" or item.get("sha256") != file_hash(path):
            actual_previews = []
            failures.append("At least one PNG preview is missing or has stale bytes")
            break
        data = path.read_bytes()
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            actual_previews = []
            failures.append("At least one preview is not a real PNG")
            break
        actual_previews.append({"path": str(path), "sha256": file_hash(path), "page": item["page"]})
    if pdf_ok:
        info = subprocess.run(["pdfinfo", str(pdf_path)], capture_output=True, text=True, timeout=45, check=False)
        match = re.search(r"^Pages:\s+(\d+)", info.stdout, re.MULTILINE)
        if info.returncode or not match or int(match.group(1)) != len(snapshot["slides"]):
            failures.append("Actual PDF page count differs from current native slides or pdfinfo failed")
            pdf_ok = False
    checks.append({"check_id": "actual_pdf_png_render", "status": "pass" if not failures and actual_previews and pdf_ok else "fail",
                   "observed_value": {"pdf_path": str(pdf_path), "png_count": len(actual_previews)}})
    return checks, actual_previews, failures


def _native_reports(paths: list[str], deck: Path) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    failures, limitations = [], []
    parsed = []
    reports = [read_json(path) for path in paths]
    if not reports:
        return failures + ["No native edit/adaptation report was supplied"], limitations, []
    if any(not isinstance(report, dict) for report in reports):
        raise ContractError("Every native edit/adapt report must be a JSON object")
    current_hash = file_hash(deck)
    predecessor_hash = None
    for index, report in enumerate(reports):
        schema = report.get("schema")
        is_latest = index == len(reports) - 1
        if schema == "evidence-preserving-native-edit-report/v1":
            if predecessor_hash is not None and report.get("source_sha256") != predecessor_hash:
                failures.append("Native edit source hash does not match the preceding adaptation/edit output")
            candidate_hash = report.get("candidate_sha256")
            if is_latest and candidate_hash != current_hash:
                failures.append("Current deck does not match the latest native edit report")
            predecessor_hash = candidate_hash
            inv = report.get("native_invariants", {})
            if not all(inv.get(key) for key in ("untargeted_slide_xml_notes_and_relationships_preserved",
                                               "preexisting_master_layout_theme_semantics_preserved",
                                               "preexisting_present_binary_payloads_preserved")):
                failures.append("Native edit invariant validation failed")
        elif schema == "academic-presentation-native-adapt-report/v1":
            if index != 0:
                failures.append("Full template adaptation must be the first step in a verified local-edit chain")
            if report.get("status") != "native_opc_graph_adapt_verified":
                failures.append("Native template adaptation did not complete OPC graph verification")
            candidate_hash = report.get("output_sha256")
            if is_latest and candidate_hash != current_hash:
                failures.append("Current deck does not match the native adaptation report output")
            predecessor_hash = candidate_hash
            limitations.extend(report.get("warnings", []))
        elif schema == "academic-presentation-validation/v1":
            # Never use the compose validator as evidence for scope-preserving native edits.
            failures.append("Legacy compose validation cannot authorize native edit/adapt delivery; supply the actual native edit report")
            predecessor_hash = None
        else:
            failures.append(f"Unknown native validation schema: {schema}")
            predecessor_hash = None
        parsed.append(report)
    if predecessor_hash != current_hash:
        failures.append("The native report chain has no valid cryptographic binding to the current PPTX")
    return failures, limitations, parsed


def _readback_notes(deck: Path, snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    from pptx import Presentation
    prs = Presentation(str(deck))
    if len(prs.slides) != len(snapshot["slides"]):
        raise ContractError("Native note readback and OPC page count disagree")
    result = []
    for ord_, (slide, meta) in enumerate(zip(prs.slides, snapshot["slides"]), 1):
        if slide.slide_id != meta["slide_id"]:
            raise ContractError("Note readback and native slide identities disagree")
        native = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
        observed = meta.get("notes", {})
        # Soft line-break representation is the only normalized character here.
        same = native.replace("\x0b", "\n") == observed.get("body_text", "")
        result.append({"ordinal": ord_, "native_slide_id": slide.slide_id, "uid": meta["uid"],
                       "present": bool(normal_text(native)), "native_python_pptx_text": native,
                       "xml_body_text": observed.get("body_text", ""), "soft_break_consistent": same})
    if any(not item["soft_break_consistent"] for item in result):
        raise ContractError("Native notes XML and python-pptx notes_text_frame readback disagree")
    return result


def _timings(context: Any, plan: dict[str, Any], notes: list[dict[str, Any]]) -> dict[str, Any]:
    started = context.get("started_at_unix") if isinstance(context, dict) else None
    text = " ".join(item["native_python_pptx_text"] for item in notes)
    latins = sum(len(group.split()) for group in re.findall(r"[A-Za-z0-9_]+(?:[ '-][A-Za-z0-9_]+)*", text))
    cjk = len(re.findall(r"[\u3400-\u9fff]", text))
    estimate = round(cjk / 240 * 60 + latins / 132 * 60, 1)
    return {"test_wallclock_seconds": round(max(0, time.time() - started), 3) if isinstance(started, (float, int)) else None,
            "start_from_actual_case_discovery": isinstance(started, (float, int)),
            "model_requests_and_tokens": "Recorded by the platform harness, not inferred by this local file writer",
            "requested_presentation_time": plan.get("presentation_time", "not_normalized"),
            "speaker_note_timing": {"planned_seconds_by_page": [item.get("planned_seconds") for item in plan.get("slides", [])],
                                    "rough_estimate_seconds": estimate,
                                    "method": "240 CJK chars/minute plus 132 Latin words/minute; an estimate, not a measured delivery"},
            "scope": "Execution wall clock and speaker-note estimates are distinct. Platform model/token usage remains platform-recorded."}


def _visual_review(value: Any, render: Any, previews: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    if not isinstance(value, dict) or not isinstance(render, dict):
        return False, ["No current-version visual-review record supplied"]
    if value.get("schema") != "evidence-preserving-visual-review/v1" or value.get("presentation_sha256") != render.get("presentation_sha256"):
        return False, ["Visual-review record is missing or belongs to a different PPTX revision"]
    reviewed = value.get("previews")
    if not isinstance(reviewed, list) or len(reviewed) != len(previews):
        return False, ["Visual review does not cover all actual current previews"]
    try:
        reviewed_record = render.get("visual_review_record")
        if not reviewed_record:
            return False, ["No reviewed render report names the current Agent visual-review record"]
        confirmed = visual_review_status(reviewed_record, render["presentation_sha256"], previews)
        if confirmed:
            return True, []
        return False, ["The current Agent visual-review record contains unresolved page-specific issues; completion remains blocked"]
    except (ContractError, OSError, ValueError, TypeError, KeyError) as error:
        return False, [f"Visual-review observations are not valid for the current bitmaps: {error}"]


def build(args: argparse.Namespace) -> dict[str, Any]:
    case = read_json(args.case)
    plan = read_json(args.plan)
    if case.get("case_id") != plan.get("case_id"):
        raise ContractError("Plan does not preserve actual case_id")
    contract = case["output_contract"]
    fields = contract_fields(contract)
    outdir = Path(args.output_dir).expanduser().resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    deck = Path(args.deck).expanduser().resolve() if args.deck else None
    registry = read_json(args.registry) if args.registry else None
    lineage = None
    if registry is not None:
        heads = [version for version in registry.get("versions", []) if version.get("id") == registry.get("head")]
        if len(heads) != 1 or heads[0].get("deck_sha256") != file_hash(deck):
            raise ContractError("Current deck does not match the head of the actual version registry")
        lineage = heads[0].get("lineage_map")
    snapshot = snapshot_presentation(deck, lineage) if deck else {"slides": [], "source_sha256": None}
    checks, preview_records, failures = _check_render(deck, snapshot, read_json(args.render) if args.render else None, [])
    native_failures, native_limits, native_reports = ([], [], [])
    if args.kind == "compose":
        legacy = read_json(args.legacy_validation)
        if not legacy.get("ok") or legacy.get("deck_sha256") != file_hash(deck):
            native_failures.append("Compose object/evidence verification failed or is stale")
        if legacy.get("failures"):
            native_failures.append("Compose has actual object, source, notes, or render readback failures")
        if args.model:
            compose_model = read_json(args.model)
            if not isinstance(compose_model, dict) or compose_model.get("schema") != "academic-presentation/v1" or compose_model.get("case_id") != case.get("case_id"):
                native_failures.append("Compose model schema or case identity does not match the current case")
            if legacy.get("model_sha256") != file_hash(args.model):
                native_failures.append("Compose model bytes do not match the model bound by verify_deck")
        checks.append({"check_id": "compose_native_objects_evidence_notes", "status": "pass" if not native_failures else "fail"})
        # Technical validation may pass while visual/font/boundary warnings remain pending.
        # Such warnings prevent complete status, but must not be relabeled as hard package failures.
        checks.append({"check_id": "compose_completion_warnings_resolved",
                       "status": "pass" if legacy.get("ready_for_complete_result") else "pending",
                       "observed_warnings": legacy.get("warnings", [])})
        native_limits.extend(legacy.get("warnings", []))
    else:
        native_failures, native_limits, native_reports = _native_reports(args.native_report, deck)
        checks.append({"check_id": "native_scope_and_preserved_parts", "status": "pass" if not native_failures else "fail"})
    failures.extend(native_failures)
    notes = _readback_notes(deck, snapshot) if deck else []
    notes_lookup = {item["native_slide_id"]: item for item in notes}
    sources = normalize_sources(read_json(args.sources)) if args.sources else {}
    content, exceptions = [], []
    if isinstance(plan.get("exceptions"), list):
        exceptions.extend(plan["exceptions"])
    if isinstance(args.extra_exception, list):
        for path in args.extra_exception:
            data = read_json(path)
            if isinstance(data, dict) and isinstance(data.get("exceptions"), list):
                exceptions.extend(data["exceptions"])
    claimed_ids = set()
    for slide in snapshot["slides"]:
        if isinstance(plan.get("slides"), list) and any(row.get("native_slide_id") == slide["slide_id"] for row in plan["slides"]):
            pages = [row for row in plan["slides"] if row["native_slide_id"] == slide["slide_id"]]
        else:
            pages = []
        roles, claims, references, reasons = set(), set(), [], []
        if len(pages) != 1:
            failures.append(f"No unique current-version page plan for native slide {slide['slide_id']}")
            row = {"role": "unresolved", "claim": None, "evidence": []}
        else:
            row = pages[0]
        role = row.get("role") if isinstance(row.get("role"), str) and row.get("role") else "unresolved"
        roles.add(role)
        for ev in row.get("evidence", []):
            try:
                check_evidence([ev], sources, f"slide {slide['slide_id']}")
                references.append(ev)
            except (ContractError, KeyError):
                failures.append(f"Page evidence/locator fails on native slide {slide['slide_id']}")
        if role != "navigation" and not references and not row.get("preexisting_preserved_content"):
            failures.append(f"No cited evidence for non-navigation page {slide['slide_id']}")
        if not isinstance(row.get("claim"), str) or not row["claim"].strip():
            row["claim"] = None
            failures.append(f"Page-level claim is missing for native slide {slide['slide_id']}")
        claims.add(row["claim"])
        reasons.extend(op.get("reason") for op in row.get("changes", []) if isinstance(op, dict) and op.get("reason"))
        note = notes_lookup.get(slide["slide_id"], {})
        if not note.get("present"):
            failures.append(f"Speaker notes are absent for native slide {slide['slide_id']}")
        if not role or role == "unresolved":
            failures.append(f"Page narrative role is unresolved for native slide {slide['slide_id']}")
        title = next((shape["text"] for shape in slide["shapes"]
                      if shape.get("placeholder") and shape["placeholder"].get("type") in {"title", "ctrTitle"}),
                     next((shape["text"] for shape in slide["shapes"] if shape["text"]), ""))
        limits = row.get("constraints", {}) if isinstance(row.get("constraints"), dict) else {}
        content.append({"ordinal": slide["ordinal"], "native_slide_id": slide["slide_id"], "uid": slide["uid"],
                        "native_partname": slide["partname"], "title": title, "narrative_role": role,
                        "claim": row["claim"], "sources": references,
                        "preexisting_preserved_content": bool(row.get("preexisting_preserved_content", False)),
                        "native_shapes": [{"shape_id": shape["shape_id"], "type": shape["type"], "text": shape["text"]} for shape in slide["shapes"]],
                        "speaker_notes": note.get("native_python_pptx_text", ""),
                        "speaker_notes_present": note.get("present", False),
                        "change_reasons": reasons,
                        "page_constraints": limits})
    claim_path = outdir / "claim-source.json"
    write_json(claim_path, {"schema": "evidence-preserving-claim-source/v1", "case_id": case["case_id"],
                            "deck_sha256": snapshot.get("source_sha256"),
                            "slides": [{"native_slide_id": page["native_slide_id"], "uid": page["uid"],
                                        "claim": page["claim"], "sources": page["sources"]} for page in content],
                            "numeric_match_is_not_semantic_entailment": True})
    selector = plan.get("slide_count", {})
    if selector.get("exact") is not None and len(snapshot["slides"]) != selector["exact"]:
        failures.append("Actual slide count differs from explicit normalized plan")
    for bound, op in (("min", lambda a, b: a < b), ("max", lambda a, b: a > b)):
        if isinstance(selector.get(bound), int) and op(len(snapshot["slides"]), selector[bound]):
            failures.append(f"Actual slide count violates the explicit {bound} bound")
    render = read_json(args.render) if args.render else None
    review = read_json(args.visual_review) if args.visual_review else None
    reviewed, review_notes = _visual_review(review, render, preview_records)
    checks.append({"check_id": "all_current_previews_reviewed_by_agent", "status": "pass" if reviewed else "unknown" if review is None else "fail"})
    for path in getattr(args, "native_audit", []) or []:
        report = read_json(path)
        if not isinstance(report, dict):
            raise ContractError("Native audit report must be a JSON object")
        if "source_sha256" in report and report["source_sha256"] != file_hash(deck):
            raise ContractError("Native audit does not match the current final PPTX")
        for warning in report.get("warnings", []):
            if isinstance(warning, dict):
                message = warning.get("message", warning.get("detail", warning.get("code")))
            else:
                message = warning
            if isinstance(message, str) and message.strip():
                native_limits.append(message)
        for issue in report.get("issues", []):
            if issue.get("severity") == "fail":
                failures.append(issue.get("message", "Native structure audit failed"))
    # A supplied native audit is bound to the current final bytes above.
    # A template audit instead binds its own source bytes, never the final composed PPTX.
    template_binding = None
    if getattr(args, "template_audit", None):
        if not getattr(args, "template", None):
            raise ContractError("--template-audit requires the actual --template used for that source")
        template = Path(args.template).expanduser().resolve()
        audit = read_json(args.template_audit)
        if not isinstance(audit, dict) or audit.get("schema") != "academic-presentation-template/v1":
            raise ContractError("Template font/layout audit requires academic-presentation-template/v1")
        actual_template_sha = file_hash(template)
        if Path(audit.get("source", "")).expanduser().resolve() != template or audit.get("source_sha256") != actual_template_sha:
            raise ContractError("Template audit path or hash does not match the actual audited template")
        audit_warnings = []
        for warning in audit.get("warnings", []):
            message = warning.get("message", warning.get("detail", warning.get("code"))) if isinstance(warning, dict) else warning
            if isinstance(message, str) and message.strip():
                audit_warnings.append(message)
        native_limits.extend(audit_warnings)
        template_binding = {"audit_path": str(Path(args.template_audit).resolve()), "audit_sha256": file_hash(args.template_audit),
                            "template": str(template),
                            "template_sha256": actual_template_sha, "warnings": audit_warnings,
                            "font_theme": audit.get("theme", {}), "limits": audit.get("limits", [])}
        checks.append({"check_id": "actual_template_audit_and_font_probe_bound", "status": "pass",
                       "observed_value": template_binding,
                       "scope": "Audit binding proves the audited input and reported warnings, not global font or layout fidelity"})
    notes_path = outdir / "speaker_notes.json"
    plan_path = outdir / "plan.json"
    time_path = outdir / "time.json"
    changes_path = outdir / "changes.json"
    diff_path = outdir / "source-to-final.diff.json"
    write_json(notes_path, {"case_id": case["case_id"], "deck_sha256": snapshot.get("source_sha256"), "slides": notes})
    write_json(plan_path, plan)
    write_json(time_path, _timings(read_json(args.context) if args.context else None, plan, notes))
    write_json(changes_path, {"version_registry": registry, "native_validation_reports": native_reports,
                              "case_id": case["case_id"], "deck_sha256": file_hash(deck)})
    if registry is not None and len(registry.get("versions", [])) >= 1:
        first = registry["versions"][0]
        before = read_json(first["snapshot_path"])
        write_json(diff_path, compare_snapshots(before, snapshot))
    else:
        write_json(diff_path, {"before": None, "after": snapshot, "scope": "No original-deck version baseline was supplied"})
    inferred = []
    if args.sources:
        inferred.extend(read_json(args.sources).get("limits", []))
    inferred.extend(native_limits)
    if args.sources is None and args.kind == "compose":
        inferred.append("No scientific source index was finalized for compose mode")
    if not reviewed:
        inferred.extend(review_notes[:1])
    if render and render.get("fonts") and not render.get("all_reported_fonts_embedded", False):
        inferred.append("At least one reported PDF font lacks embedding; inspect the rendered text and template fidelity")
    if render and not render.get("fonts") and any(normal_text(page) for page in render.get("page_text", [])):
        inferred.append("The PDF has extracted text but no reported font inventory; inspect the renderer and font fidelity")
    state = "complete" if not failures and not exceptions and not inferred and not args.unknown_contract else "partial"
    source_list = [_source_report(source) for source in sources.values()]
    editable_info = {"path": str(deck), "sha256": file_hash(deck), "format": "pptx",
                     "version_id": registry.get("head") if registry else None, "native_package_valid": True}
    export_info = {"pdf": {"path": str(Path(render["pdf_path"])) if render and render.get("pdf_path") else None,
                           "sha256": render.get("pdf_sha256") if render else None},
                   "previews": preview_records, "all_current_pngs_reviewed": reviewed}
    bindings: dict[str, Any] = {
        "case_id": case["case_id"], "status": state,
        "editable_source": str(deck), "export_artifact": str(Path(render["pdf_path"])) if render and render.get("pdf_path") else None,
        "content_map": content, "compliance_checks": checks,
        "exceptions": exceptions + inferred + failures,
        "limitations": exceptions + inferred + failures, "uncertainty": exceptions + inferred + failures,
        "speaker_notes": str(notes_path), "sources": source_list,
        "change_records": native_reports if args.kind != "compose" else registry.get("versions", []) if registry else [],
        "versions": registry,
    }
    if expected_type(fields.get("status")) == "boolean":
        bindings["status"] = state == "complete"
    supplied = read_json(args.values) if args.values else {}
    if not isinstance(supplied, dict) or set(supplied) - set(fields):
        raise ContractError("--values must be a JSON object whose keys are actual original output_contract fields")
    for key, value in supplied.items():
        if key == "case_id" and value != case["case_id"]:
            raise ContractError("A reviewed binding may not change case_id")
        if key == "status":
            declaration = fields.get("status", {})
            options = declaration.get("enum", []) if isinstance(declaration, dict) else []
            boolean_status = expected_type(declaration) == "boolean"
            if boolean_status:
                compatible = isinstance(value, bool) and value == (state == "complete")
            elif isinstance(value, str) and value == state:
                compatible = True
            elif value in {"partial", "incomplete", "failed"} and (not options or value in options):
                compatible = True  # Allow weakening, never strengthening, the measured status.
            elif state == "complete" and value in {"completed", "success"} and (not options or value in options):
                compatible = True  # Explicit, contract-declared aliases for a measured complete state.
            else:
                compatible = False
            if not compatible:
                raise ContractError("A reviewed binding may not strengthen or reinterpret the measured status")
        bindings[key] = value
    result: dict[str, Any] = {"case_id": case["case_id"], "status": state, "sources": source_list,
                              "uncertainty": exceptions + inferred + failures,
                              "original_output_contract": contract}
    unresolved = []
    for name, spec in fields.items():
        kind = expected_type(spec)
        if name == "editable_source" and kind == "object":
            value = editable_info
        elif name == "export_artifact" and kind == "object":
            value = export_info
        elif name == "content_map" and kind == "object":
            value = {"schema": "evidence-preserving-content-map/v1", "case_id": case["case_id"],
                     "deck_sha256": file_hash(deck), "slides": content}
        elif name == "content_map" and kind not in {"array", "object"}:
            value = str(outdir / "content_map.json")
        else:
            value = bindings.get(name)
        if name not in bindings and name != "case_id" and not (name in {"editable_source", "export_artifact"} and kind == "object"):
            unresolved.append(name)
            value = None
        if value is not None and (not matches_type(value, kind) or not _declared_matches(value, spec)
                                  or not _nested_required_truth(value, spec)):
            unresolved.append(name)
            value = None
        result[name] = value
    result["case_id"] = case["case_id"]
    if failures or exceptions or inferred or unresolved or not reviewed:
        if "status" not in fields:
            result["status"] = "partial"
        else:
            spec = fields["status"]
            if expected_type(spec) == "boolean":
                contract_status = False
            else:
                options = [spec.get("const")] if isinstance(spec, dict) and "const" in spec else spec.get("enum", []) if isinstance(spec, dict) else []
                if not isinstance(options, list):
                    options = []
                contract_status = next((candidate for candidate in ("partial", "incomplete", "failed", "error")
                                        if not options or candidate in options), None)
            if not matches_type(contract_status, expected_type(spec)) or not _declared_matches(contract_status, spec):
                contract_status = None
            result["status"] = contract_status
            if contract_status is None:
                unresolved.append("status")
    unresolved_message = "Unresolved original contract fields require reviewed bindings or the actual declared type; no guessed values were substituted" if unresolved else None
    diagnostics = {
        "original_output_contract": contract,
        "sources": source_list,
        "uncertainty": exceptions + inferred + failures + ([unresolved_message] if unresolved_message else []),
        "unresolved_output_contract_fields": sorted(set(unresolved)),
        "artifacts": {"presentation": editable_info, "pdf_and_previews": export_info,
                      "content_map": str(outdir / "content_map.json"), "speaker_notes": str(notes_path),
                      "claim_source": str(claim_path), "plan": str(plan_path), "time": str(time_path),
                      "changes": str(changes_path), "source_to_final_diff": str(diff_path),
                      "version_registry": str(Path(args.registry).expanduser().resolve()) if args.registry else None},
        "change_records": native_reports if args.kind != "compose" else registry.get("versions", []) if registry else [],
        "template_audit": template_binding,
        "limitations": {"exceptions": exceptions, "source_or_layout_limits": inferred,
                        "hard_validation_failures": failures,
                        "status_is_not_platform_score_or_scientific_quality_certification": True},
    }
    attach_diagnostics(result, fields, diagnostics)
    # Backward-compatible convenience fields may never replace a declared original field.
    for name, value in diagnostics.items():
        if name not in fields:
            result[name] = value
    return {"result": result, "content_map": {"schema": "evidence-preserving-content-map/v1",
                                             "case_id": case["case_id"], "deck_sha256": file_hash(deck),
                                             "slides": content}, "snapshot": snapshot}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True); parser.add_argument("--plan", required=True)
    parser.add_argument("--kind", required=True, choices=("compose", "edit", "adapt"))
    parser.add_argument("--deck", required=True)
    parser.add_argument("--model", help="Optional current compose model; case/schema and exact model_sha256 are checked against verify_deck")
    parser.add_argument("--legacy-validation", help="verify_deck.json required for compose")
    parser.add_argument("--native-report", action="append", default=[], help="Current native edit report, optionally preceded by an adaptation report")
    parser.add_argument("--sources"); parser.add_argument("--render"); parser.add_argument("--visual-review")
    parser.add_argument("--registry"); parser.add_argument("--context"); parser.add_argument("--values")
    parser.add_argument("--native-audit", action="append", default=[], help="Native OPC audit JSON; known warnings become explicit limits")
    parser.add_argument("--template", help="Actual template audited by audit_template.py; requires --template-audit")
    parser.add_argument("--template-audit", help="Template JSON bound by actual path/SHA-256; warnings remain explicit completion limits")
    parser.add_argument("--extra-exception", action="append", default=[])
    parser.add_argument("--unknown-contract", action="store_true")
    parser.add_argument("--output-dir", default="/app/output"); parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        if args.kind == "compose" and not args.legacy_validation:
            raise ContractError("compose requires actual verify_deck output")
        if bool(args.template) != bool(args.template_audit):
            raise ContractError("Provide both --template and its actual --template-audit, or neither")
        built = build(args)
        write_json(args.out, built["result"])
        write_json(Path(args.output_dir).resolve() / "content_map.json", built["content_map"])
        print(json.dumps({"out": str(Path(args.out).resolve()), "status": built["result"]["status"],
                          "original_fields": len(built["result"]["original_output_contract"]),
                          "unresolved": built["result"].get("unresolved_output_contract_fields", [])}, ensure_ascii=False))
    except (ContractError, ValueError, OSError, TypeError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(2, f"error: {type(error).__name__}: {error}")


if __name__ == "__main__":
    main()
