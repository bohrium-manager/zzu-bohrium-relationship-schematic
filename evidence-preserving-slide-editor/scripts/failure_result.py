#!/usr/bin/env python3
"""Write an honest partial result when a normal deck/render workflow cannot complete."""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

from common import ContractError, attach_diagnostics, file_hash, get_diagnostics, read_json, write_json


def fields(contract: Any) -> dict[str, dict[str, Any]]:
    if isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
        return contract["properties"]
    if isinstance(contract, dict) and "fields" in contract:
        return fields(contract["fields"])
    if isinstance(contract, dict):
        return contract
    if isinstance(contract, list):
        return {item if isinstance(item, str) else item["name"]: {} if isinstance(item, str) else item
                for item in contract if isinstance(item, str) or isinstance(item, dict) and isinstance(item.get("name"), str)}
    return {}


def kind(spec: Any) -> str | list[str] | None:
    return spec.get("type") if isinstance(spec, dict) and isinstance(spec.get("type"), (str, list)) else None


def actual_type(value: Any, expected: str | list[str] | None) -> bool:
    if expected is None:
        return True
    if isinstance(expected, list):
        return any(actual_type(value, item) for item in expected)
    return {"string": lambda: isinstance(value, str), "object": lambda: isinstance(value, dict),
            "array": lambda: isinstance(value, list), "boolean": lambda: isinstance(value, bool),
            "number": lambda: isinstance(value, (int, float)) and not isinstance(value, bool),
            "integer": lambda: isinstance(value, int) and not isinstance(value, bool),
            "null": lambda: value is None}.get(expected, lambda: False)()


def cast(value: Any, spec: dict[str, Any]) -> Any:
    """Only cast record-list/string shapes already known by this helper."""
    wanted = list(kind(spec)) if isinstance(kind(spec), list) else [kind(spec)]
    if isinstance(value, list) and "string" in wanted:
        return "\n".join(item.get("message", json.dumps(item, ensure_ascii=False)) if isinstance(item, dict) else str(item) for item in value)
    return value


def records(value: list[dict[str, Any]], spec: dict[str, Any]) -> list:
    item_spec = spec.get("items", {})
    if isinstance(item_spec, dict) and item_spec.get("type") == "string":
        return [f"{record['check_id']}: {record['message']}" for record in value]
    if not isinstance(item_spec, dict) or not isinstance(item_spec.get("properties"), dict):
        return value
    properties = item_spec["properties"]
    return [{name: {"check_id": record["check_id"], "name": record["check_id"], "status": record["status"],
                     "passed": record["status"] == "pass", "message": record["message"],
                     "reason": record["message"], "stage": record.get("stage")}.get(name)
             for name in properties} for record in value]


def source_records(path: str | None) -> list[dict[str, Any]]:
    if not path:
        return []
    index = read_json(path)
    root = Path(index["root"]).resolve()
    result = []
    for source in index.get("sources", []):
        source_file = (root / source["path"]).resolve() if not Path(source["path"]).is_absolute() else Path(source["path"]).resolve()
        if not source_file.is_relative_to(root) or file_hash(source_file) != source["sha256"]:
            raise ContractError(f"Source file changed while writing failure record: {source_file}")
        result.append({key: source[key] for key in ("id", "path", "document_type", "sha256") if key in source})
    return result


def supplemental_exceptions(paths: list[str], stage: str) -> list[dict[str, Any]]:
    collected = []
    for path in paths:
        data = read_json(path)
        items = data.get("exceptions", []) if isinstance(data, dict) else data
        if not isinstance(items, list):
            raise ContractError("An extra-exception file must be an array or an object with an exceptions array")
        for item in items:
            if isinstance(item, str) and item.strip():
                item = {"message": item}
            if not isinstance(item, dict):
                raise ContractError("Every supplemental exception must be a nonempty message or an object")
            message = item.get("message", item.get("reason"))
            if not isinstance(message, str) or not message.strip():
                raise ContractError("Every supplemental exception needs an explicit nonempty message/reason")
            code = item.get("check_id", item.get("code", f"supplemental_exception_{len(collected) + 1:03d}"))
            if not isinstance(code, str) or not code.strip():
                raise ContractError("Supplemental exception code/check_id must be a nonempty string")
            record = dict(item)
            record.update({"code": code, "check_id": code, "stage": stage, "status": "fail",
                           "message": message, "blocks_completion": True})
            collected.append(record)
    return collected


def build(args: argparse.Namespace) -> dict[str, Any]:
    case = read_json(args.case)
    if not isinstance(case, dict) or "case_id" not in case or isinstance(case["case_id"], (list, dict)):
        raise ContractError("A readable original case_id is required for a failure result")
    contract = case.get("output_contract")
    declarations = fields(contract)
    outdir = Path(args.output_dir).expanduser().resolve()
    outdir.mkdir(parents=True, exist_ok=True)
    event = {"check_id": args.stage, "stage": args.stage, "status": "fail",
             "message": args.reason, "observed_at_unix": time.time()}
    exception = {"code": "incomplete_case_execution", "check_id": "incomplete_case_execution",
                 "status": "fail", "message": args.reason, "stage": args.stage,
                 "blocks_completion": True, "not_a_platform_evaluation_score": True}
    additional_exceptions = supplemental_exceptions(args.extra_exception, args.stage)
    exceptions = [exception, *additional_exceptions]
    deck_info, pdf_info = {"path": None, "sha256": None}, {"path": None, "sha256": None}
    if args.deck and Path(args.deck).is_file() and not Path(args.deck).is_symlink():
        deck_info = {"path": str(Path(args.deck).resolve()), "sha256": file_hash(args.deck)}
    if args.pdf and Path(args.pdf).is_file() and not Path(args.pdf).is_symlink() and Path(args.pdf).read_bytes().startswith(b"%PDF-"):
        pdf_info = {"path": str(Path(args.pdf).resolve()), "sha256": file_hash(args.pdf)}
    sources = source_records(args.sources)
    content = {"schema": "evidence-preserving-failure-content-map/v1", "case_id": case["case_id"],
               "slides": [], "source_legitimate_context_recorded": bool(sources),
               "no_page_has_been_certified": True}
    plan_path = outdir / "plan.partial.json"
    if args.plan:
        write_json(plan_path, read_json(args.plan))
    else:
        write_json(plan_path, {"case_id": case["case_id"], "status": "partial", "blocked_stage": args.stage})
    time_path = outdir / "time.json"
    write_json(time_path, {"observed_at_unix": event["observed_at_unix"],
                           "model_requests_and_tokens": "Platform recorded; not inferred by this failure writer",
                           "failed_stage": args.stage, "scientific_claim_validation_performed": False})
    trace = {"schema": "evidence-preserving-failure/v1", "case_id": case["case_id"],
             "stage": args.stage, "reason": args.reason, "presentation_available": deck_info["path"],
             "pdf_available": pdf_info["path"], "sources_present": sources,
             "records": [event, *exceptions]}
    unresolved = []
    values: dict[str, Any] = {
        "case_id": case["case_id"], "status": "partial", "editable_source": deck_info["path"],
        "export_artifact": pdf_info["path"], "content_map": content.get("slides", []),
        "compliance_checks": [event], "exceptions": exceptions, "limitations": exceptions,
        "uncertainty": exceptions, "sources": sources, "change_records": [],
        "plan": str(plan_path), "time": str(time_path),
    }
    supplied = read_json(args.values) if args.values else {}
    if not isinstance(supplied, dict) or set(supplied) - set(declarations) or "case_id" in supplied:
        raise ContractError("Fallback reviewed values must be original contract fields and cannot replace case_id")
    if "status" in supplied and not (supplied["status"] is False or supplied["status"] in {"partial", "incomplete", "failed", "error"}):
        raise ContractError("A failed workflow cannot be rewritten as success through --values")
    values.update(supplied)
    result: dict[str, Any] = {"case_id": case["case_id"], "status": "partial",
                              "original_output_contract": contract, "sources": sources,
                              "uncertainty": exceptions, "change_records": []}
    for name, spec in declarations.items():
        wanted = kind(spec)
        value = values.get(name)
        if name == "status":
            options = spec.get("enum", []) if isinstance(spec, dict) else []
            if wanted == "boolean":
                status_value = False
            else:
                status_value = next((candidate for candidate in ("partial", "incomplete", "failed", "error")
                                     if not options or candidate in options), None)
            value = supplied.get(name, status_value)
        if name == "editable_source" and wanted == "object":
            value = deck_info
        elif name == "export_artifact" and wanted == "object":
            value = pdf_info
        elif name == "content_map" and wanted == "object":
            value = content
        elif name == "compliance_checks" and wanted == "array":
            value = records([event], spec)
        elif name in {"exceptions", "uncertainty", "limitations"} and wanted == "array":
            value = records(exceptions, spec)
        value = cast(value, spec)
        if isinstance(spec, dict):
            if "const" in spec and value != spec["const"]:
                value = None
            if isinstance(spec.get("enum"), list) and value not in spec["enum"]:
                value = None
        if value is None or not actual_type(value, wanted):
            unresolved.append(name)
        result[name] = value
    diagnostics = {
        "limitations": {"exception": exception, "additional_exceptions": additional_exceptions,
                        "unresolved_output_contract_fields": sorted(set(unresolved))},
        "unresolved_output_contract_fields": sorted(set(unresolved)), "failure_trace": trace,
        "plan_partial": str(plan_path), "time": str(time_path),
        "artifacts": {"presentation": deck_info, "pdf": pdf_info},
        "no_claim_of_complete_native_edit_render_visual_review_or_semantic_validation": True,
    }
    attach_diagnostics(result, declarations, diagnostics)
    for name, value in diagnostics.items():
        if name not in declarations:
            result[name] = value
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True); parser.add_argument("--stage", required=True)
    parser.add_argument("--reason", required=True); parser.add_argument("--out", required=True)
    parser.add_argument("--deck"); parser.add_argument("--pdf"); parser.add_argument("--sources")
    parser.add_argument("--plan"); parser.add_argument("--values"); parser.add_argument("--output-dir", default="/app/output")
    parser.add_argument("--extra-exception", action="append", default=[])
    args = parser.parse_args()
    try:
        result = build(args)
        # The partial result is written even if types remain unresolved: never invent values for an unread contract.
        write_json(args.out, result)
        print(json.dumps({"out": str(Path(args.out).resolve()), "status": "partial",
                          "unresolved_fields": get_diagnostics(result).get("unresolved_output_contract_fields",
                                                                     get_diagnostics(result).get("limitations", {}).get("unresolved_output_contract_fields", []))}, ensure_ascii=False))
    except (ContractError, OSError, TypeError, KeyError, ValueError) as error:
        parser.exit(2, f"error: {type(error).__name__}: {error}")


if __name__ == "__main__":
    main()
