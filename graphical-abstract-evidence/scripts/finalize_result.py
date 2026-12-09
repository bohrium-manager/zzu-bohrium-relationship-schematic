#!/usr/bin/env python3
"""Fill standard result fields from actual model and verification/export reports."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from common import CHART_SCHEMA_VERSION, collect_output_fields, dump_json, load_json, utc_now


def resolved(path: str | Path) -> str:
    return str(Path(path).resolve())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--source-index", required=True)
    parser.add_argument("--model-check", required=True)
    parser.add_argument("--verification", required=True)
    parser.add_argument("--export-report", required=True)
    parser.add_argument("--editable-svg", required=True)
    parser.add_argument("--edit-report")
    args = parser.parse_args()
    case = load_json(args.case)
    result_path = Path(args.result).resolve()
    result = load_json(args.result)
    model = load_json(args.model)
    index = load_json(args.source_index)
    model_check = load_json(args.model_check)
    verification = load_json(args.verification)
    export = load_json(args.export_report)
    if result.get("case_id") != model.get("case_id") or result.get("case_id") != case.get("case_id", case.get("id")):
        raise ValueError("Case, scaffold, and model case_id values differ")
    result.setdefault("null_reasons", {})
    is_chart = model.get("schema_version") == CHART_SCHEMA_VERSION
    result["sources"] = [
        {
            "path": row.get("path"), "input_path": row.get("input_path"),
            "sha256": row.get("sha256"), "status": row.get("status"),
            "extractor": row.get("extractor"), "format": row.get("format"), "error": row.get("error"),
        }
        for row in index.get("files", index.get("tables", []))
    ]
    model_sources = [model.get("source", {})] if is_chart else model.get("sources", [])
    model_versions = {row.get("path"): row.get("version") for row in model_sources}
    for source in result["sources"]:
        source["version"] = model_versions.get(source["path"])
    result["uncertainty"] = list(model.get("uncertainty", [])) + [
        {"kind": "export", "message": row.get("message"), "code": row.get("code")}
        for row in export.get("warnings", [])
    ]
    changed: list[str] = []
    def put(field: str, value: Any) -> None:
        if field in result:
            result[field] = value
            result["null_reasons"].pop(field, None)
            changed.append(field)
    svg_path = resolved(args.editable_svg)
    model_path = resolved(args.model)
    export_path = resolved(args.export_report)
    layers = (["panels"] if model.get("panels") else []) + (["grid", "axes", "series-lines", "marks", "error-bars", "legend"] if is_chart else ["regions", "groups", "relations", "entities", "legend"])
    put("editable_source", {
        "svg": svg_path, "model": model_path, "format": f"SVG + {model.get('schema_version')} JSON",
        "layers": layers, "text_editable": True, "whole_figure_raster": False,
    })
    put("exported_artifacts", export.get("artifacts", []))
    put("export_artifact", export.get("artifacts", []))
    png = next((row.get("path") for row in export.get("artifacts", []) if row.get("format") == "png" and row.get("exists")), None)
    put("rendered_preview", png)
    if "rendered_preview" in result and png is None:
        result["null_reasons"]["rendered_preview"] = "No actual PNG was produced; see export_report.json"
    if is_chart:
        content_map = {
            "model": model_path, "chart_type": model.get("chart_type"),
            "counts": {"marks": len(model_check.get("marks", [])), "sources": 1},
            "encoding": model.get("encoding", {}), "marks_to_sources": model_check.get("mapping", []),
            "x_domain": model_check.get("x_domain"), "y_domain": model_check.get("y_domain"),
            "series": model_check.get("series", []), "provenance_verified": model_check.get("ok") is True,
            "incomplete_source_selection": verification.get("incomplete", False),
        }
    else:
        content_map = {
            "model": model_path,
            "counts": {"panels": len(model.get("panels", [])), "entities": len(model.get("entities", [])), "relations": len(model.get("relations", [])), "groups": len(model.get("groups", [])), "regions": len(model.get("regions", []))},
            "panels": model.get("panels", []),
            "entities": [{"id": row.get("id"), "label": row.get("label"), "kind": row.get("kind"), "evidence": row.get("evidence")} for row in model.get("entities", [])],
            "relations": [{"id": row.get("id"), "source": row.get("source"), "target": row.get("target"), "type": row.get("type"), "direction": row.get("direction"), "evidence": row.get("evidence")} for row in model.get("relations", [])],
            "regions": model.get("regions", []), "localizations": model.get("localizations", []),
            "groups": model.get("groups", []), "charts": model.get("charts", []), "evidence_required": True,
        }
    put("data_mapping", content_map)
    put("entity_relation_table", content_map)
    put("content_map", content_map)
    report_map: dict[str, Any] = {
        "model_check": resolved(args.model_check), "svg_verification": resolved(args.verification),
        "export_report": export_path, "model_check_ok": model_check.get("ok") is True,
        "svg_verification_ok": verification.get("ok") is True, "export_ok": export.get("ok") is True,
    }
    if args.edit_report:
        edit = load_json(args.edit_report)
        report_map["edit_report"] = resolved(args.edit_report)
        report_map["edit_ok"] = edit.get("ok") is True
    put("verification_report", report_map)
    put("compliance_checks", report_map)
    exceptions = list(result["uncertainty"]) + list(model_check.get("warnings", [])) + list(verification.get("warnings", []))
    put("exceptions", exceptions)
    original_fields = collect_output_fields(case.get("output_contract"))
    for field in original_fields:
        if field not in changed and result.get(field) is None and field not in {"sources", "uncertainty", "change_records"}:
            result["null_reasons"][field] = "No deterministic semantic mapping; Agent must populate this original contract field from actual artifacts or explicitly retain the limitation"
    scientific_and_export_ok = all(report_map[key] for key in ("model_check_ok", "svg_verification_ok", "export_ok")) and report_map.get("edit_ok", True) and not verification.get("incomplete", False)
    unresolved = [field for field in original_fields if result.get(field) is None and field not in {"uncertainty", "change_records"}]
    result["status"] = "complete" if scientific_and_export_ok and not unresolved and png else "partial"
    records = result.setdefault("change_records", [])
    records.append({
        "timestamp_utc": utc_now(), "operation": "finalize_result_from_actual_reports",
        "inputs": [model_path, resolved(args.source_index), resolved(args.model_check), resolved(args.verification), export_path],
        "outputs": [str(result_path)], "status": "success",
        "details": f"Populated fields: {', '.join(changed)}; final status {result['status']}",
    })
    result["null_reasons"].pop("change_records", None)
    result["null_reasons"].pop("sources", None)
    result["null_reasons"].pop("uncertainty", None)
    result["null_reasons"].pop("status", None)
    dump_json(result_path, result)
    print({"result": str(result_path), "status": result["status"], "unresolved_original_fields": unresolved})
    return 0 if result["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
