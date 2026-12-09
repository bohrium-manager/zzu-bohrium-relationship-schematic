#!/usr/bin/env python3
"""Validate chart result contract, artifact existence, signatures, and status."""
from __future__ import annotations

import argparse
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import collect_output_fields, dump_json, issue, load_json, utc_now

PATH_SUFFIXES = {".json", ".svg", ".png", ".pdf", ".csv", ".tsv", ".txt"}


def walk_paths(value: Any, prefix: str = "result") -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for key, item in value.items():
            rows.extend(walk_paths(item, f"{prefix}.{key}"))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            rows.extend(walk_paths(item, f"{prefix}[{index}]"))
    elif isinstance(value, str) and value.startswith("/") and Path(value).suffix.lower() in PATH_SUFFIXES:
        rows.append((prefix, value))
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--out")
    args = parser.parse_args()
    case = load_json(args.case)
    result_path = Path(args.result).resolve()
    result = load_json(args.result)
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    if not isinstance(result, dict):
        raise ValueError("result.json must contain an object")
    expected_id = case.get("case_id", case.get("id"))
    if result.get("case_id") != expected_id:
        errors.append(issue("case_id_mismatch", f"Expected {expected_id!r}, got {result.get('case_id')!r}", "case_id"))
    fields = collect_output_fields(case.get("output_contract"))
    for field in fields:
        if field not in result:
            errors.append(issue("contract_field_missing", field, field))
    status = result.get("status")
    if status not in {"running", "complete", "partial", "failed_input"}:
        errors.append(issue("status_invalid", str(status), "status"))
    for field in ("sources", "uncertainty", "change_records"):
        if not isinstance(result.get(field), list):
            errors.append(issue("required_list_missing", field, field))
    null_reasons = result.get("null_reasons")
    if not isinstance(null_reasons, dict):
        errors.append(issue("null_reasons_missing", "Object required", "null_reasons"))
        null_reasons = {}
    for field in fields:
        if field in result and result[field] is None and not null_reasons.get(field):
            errors.append(issue("null_reason_missing", field, field))
        if status == "complete" and field in result and result[field] is None:
            errors.append(issue("complete_with_null", field, field))
    if status == "complete" and (not result.get("sources") or not result.get("change_records")):
        errors.append(issue("complete_provenance_missing", "Complete result needs actual sources and change records"))
    paths = walk_paths(result)
    for pointer, raw in paths:
        path = Path(raw)
        if not path.is_file():
            errors.append(issue("artifact_missing", raw, pointer))
            continue
        try:
            suffix = path.suffix.lower()
            if suffix == ".png" and not path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
                errors.append(issue("png_signature_invalid", raw, pointer))
            elif suffix == ".pdf" and not path.read_bytes().startswith(b"%PDF-"):
                errors.append(issue("pdf_signature_invalid", raw, pointer))
            elif suffix == ".svg" and ET.parse(path).getroot().tag != "{http://www.w3.org/2000/svg}svg":
                errors.append(issue("svg_root_invalid", raw, pointer))
            elif suffix == ".json":
                data = load_json(path)
                if isinstance(data, dict) and data.get("schema_version", "").startswith("source-value-chart-"):
                    if "ok" in data and data.get("ok") is False:
                        errors.append(issue("linked_verification_failed", f"{raw} reports ok=false", pointer))
                    if status == "complete" and data.get("incomplete") is True:
                        errors.append(issue("complete_with_unplotted_rows", f"{raw} reports incomplete source-row coverage", pointer))
        except Exception as exc:
            errors.append(issue("artifact_unreadable", f"{raw}: {type(exc).__name__}: {exc}", pointer))
    output_dir = result_path.parent
    if status == "complete":
        if not list(output_dir.glob("*.svg")):
            errors.append(issue("editable_svg_missing", "Complete result needs an editable SVG"))
        if not list(output_dir.glob("*.png")):
            errors.append(issue("rendered_preview_missing", "Complete result needs an actual PNG preview"))
        if not list(output_dir.glob("*chart*.json")):
            warnings.append(issue("chart_spec_filename", "No *chart*.json found; explicit contract paths are still checked"))
    report = {
        "schema_version": "source-value-chart-result-check/v1", "checked_at_utc": utc_now(),
        "case": str(Path(args.case).resolve()), "result": str(result_path), "ok": not errors,
        "original_contract_fields": fields, "checked_paths": [raw for _, raw in paths],
        "summary": {"errors": len(errors), "warnings": len(warnings)}, "errors": errors, "warnings": warnings,
    }
    report_path = Path(args.out).resolve() if args.out else output_dir / "result_check.json"
    dump_json(report_path, report)
    print({"ok": report["ok"], "summary": report["summary"], "errors": errors, "warnings": warnings, "report": str(report_path)})
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
