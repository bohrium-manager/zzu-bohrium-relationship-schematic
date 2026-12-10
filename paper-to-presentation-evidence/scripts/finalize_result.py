#!/usr/bin/env python3
"""Preserve the case's original output_contract and case_id with honest limitations."""
from __future__ import annotations

import argparse
from pathlib import Path

from common import ContractError, file_hash, read_json, write_json


def fields(contract):
    if isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
        return contract["properties"]
    if isinstance(contract, dict) and isinstance(contract.get("fields"), dict):
        return contract["fields"]
    if isinstance(contract, dict):
        return contract
    if isinstance(contract, list):
        result = {}
        for item in contract:
            if isinstance(item, str):
                result[item] = {}
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                result[item["name"]] = item
            else:
                raise ContractError("Unfamiliar list output_contract: provide an object with field names or {name,type} entries")
        return result
    raise ContractError("output_contract must retain its original field structure")


def expected_type(spec):
    return spec.get("type") if isinstance(spec, dict) and isinstance(spec.get("type"), (str, list)) else None


def matches_type(value, kind):
    if kind is None:
        return True
    if isinstance(kind, list):
        return bool(kind) and all(isinstance(item, str) for item in kind) and any(matches_type(value, item) for item in kind)
    checks = {"string": lambda: isinstance(value, str), "object": lambda: isinstance(value, dict),
              "array": lambda: isinstance(value, list),
              "number": lambda: isinstance(value, (int, float)) and not isinstance(value, bool),
              "integer": lambda: isinstance(value, int) and not isinstance(value, bool),
              "boolean": lambda: isinstance(value, bool), "null": lambda: value is None}
    return checks[kind]() if kind in checks else False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--deck", required=True)
    parser.add_argument("--content-map", required=True)
    parser.add_argument("--render-report", required=True)
    parser.add_argument("--validation", required=True)
    parser.add_argument("--sources", required=True)
    parser.add_argument("--values", help="Optional reviewed bindings for original contract fields. Supplied values take precedence over conservative built-ins.")
    parser.add_argument("--out", required=True)
    parser.add_argument("--notes-out", required=True)
    args = parser.parse_args()
    try:
        case, model = read_json(args.case), read_json(args.model)
        validation, render = read_json(args.validation), read_json(args.render_report)
        mapping, source_index = read_json(args.content_map), read_json(args.sources)
        deck, map_path, notes_path = Path(args.deck).resolve(), Path(args.content_map).resolve(), Path(args.notes_out).resolve()
        if case.get("case_id") != model.get("case_id") or mapping.get("case_id") != case.get("case_id"):
            raise ContractError("case_id is not preserved consistently across input, model and output")
        supplied = read_json(args.values) if args.values else {}
        if not isinstance(supplied, dict):
            raise ContractError("--values must be a JSON object keyed by original output_contract field")
        if "case_id" in supplied and supplied["case_id"] != case["case_id"]:
            raise ContractError("An explicit binding may not change the original case_id")
        allowed = set(fields(case["output_contract"]))
        unknown_supplied = sorted(set(supplied) - allowed)
        if unknown_supplied:
            raise ContractError("These --values keys are not present in the original output_contract: " + ", ".join(unknown_supplied))
        notes = {str(index): {"slide_id": slide.get("id"), "title": slide.get("title"), "notes": slide.get("speaker_notes", slide.get("notes", "")),
                              "layout": slide.get("layout")}
                 for index, slide in enumerate(mapping.get("slides", []), 1)}
        write_json(notes_path, {"case_id": case["case_id"], "slides": notes})
        if validation.get("deck_sha256") != file_hash(deck) or render.get("presentation_sha256") != file_hash(deck):
            raise ContractError("Refusing to finalize: validation or rendering refers to a stale PPTX")
        unresolved = list(validation.get("warnings", [])) + list(source_index.get("limits", [])) + list(model.get("uncertainty", []))
        if validation.get("status") == "failed" or not validation.get("ok"):
            unresolved.append("Native PPTX validation failed: " + "; ".join(validation.get("failures", [])))
        if not render.get("manual_visual_review_confirmed"):
            unresolved.append("Visual review of every real preview has not been confirmed")
        state = "complete" if validation.get("ready_for_complete_result") and render.get("manual_visual_review_confirmed") and not source_index.get("limits") else "partial"
        sources_info = [{"id": source["id"], "document_type": source["document_type"], "sha256": source["sha256"]} for source in source_index.get("sources", [])]
        bindings = {
            "editable_file": str(deck), "presentation_file": str(deck), "presentation": str(deck), "deck": str(deck),
            "page_evidence_map": str(map_path), "evidence_map": str(map_path), "content_map": str(map_path),
            "speaker_notes": str(notes_path), "render_record": str(Path(args.render_report).resolve()),
            "validation_record": str(Path(args.validation).resolve()), "status": state,
            "sources": sources_info, "limitations": unresolved, "uncertainty": unresolved,
            "change_records": mapping.get("change_records", []),
            "case_id": case["case_id"]
        }
        contract_fields = fields(case["output_contract"])
        result = {"case_id": case["case_id"], "status": state, "sources": sources_info, "uncertainty": unresolved}
        unknown = []
        for name, spec in contract_fields.items():
            kind = expected_type(spec)
            if name in supplied:
                if name == "case_id" and supplied[name] != case["case_id"]:
                    raise ContractError("An explicit binding may not change the original case_id")
                if name == "status" and not (supplied[name] == state or (isinstance(supplied[name], bool) and supplied[name] == (state == "complete"))):
                    raise ContractError("An explicit status may not contradict validation and actual visual review")
                if not matches_type(supplied[name], kind):
                    raise ContractError(f"Provided {name} does not match its declared JSON type: {kind}")
                result[name] = supplied[name]
                continue
            value = bindings.get(name)
            if name in {"page_evidence_map", "content_map", "evidence_map"}:
                if kind == "object":
                    value = mapping
                elif kind == "array":
                    value = mapping.get("slides", [])
            elif name == "speaker_notes":
                if kind == "object":
                    value = notes
                elif kind == "array":
                    value = [{"slide_number": index, **note} for index, note in notes.items()]
            elif kind == "null":
                value = None
            if name in bindings:
                if not matches_type(value, kind):
                    unknown.append(name)
                    value = None
                result[name] = value
            else:
                unknown.append(name)
                result[name] = None
        if unknown:
            result["unresolved_output_contract_fields"] = sorted(set(unknown))
            result["status"] = "partial"
            result["uncertainty"] = unresolved + ["These original field names/types require reviewed bindings: " + ", ".join(sorted(set(unknown))) + ". No guessed values were substituted."]
        result["artifacts"] = {"presentation": {"path": str(deck), "sha256": file_hash(deck)},
                              "content_map": str(map_path), "speaker_notes": str(notes_path),
                              "pdf": render.get("pdf_path"), "pdf_sha256": render.get("pdf_sha256"),
                              "previews": render.get("previews", [])}
        result["versions"] = {"presentation_engine": "python-pptx " + validation.get("python_pptx_version", ""),
                              "render_backend": render.get("actual_backend"), "template_source": mapping.get("source_deck"),
                              "model_schema": model.get("schema"), "model": "unknown", "harness": "unknown"}
        result["change_records"] = mapping.get("change_records", [])
        result["scope"] = "Complete/partial reflects actual technical and visual-readback checks, not task score, fixed scientific-case correctness or a fabricated baseline comparison."
        write_json(args.out, result)
        print({"out": str(Path(args.out).resolve()), "status": result["status"], "unresolved_original_fields": sorted(set(unknown)), "original_fields": len(contract_fields)})
    except (ContractError, ValueError, OSError, TypeError) as error:
        parser.exit(2, f"error: {error}")

if __name__ == "__main__":
    main()
