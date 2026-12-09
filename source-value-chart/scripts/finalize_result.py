#!/usr/bin/env python3
"""Populate standard result fields only from actual chart and validation reports."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from common import collect_output_fields, dump_json, load_json, utc_now


def resolved(path: str | Path) -> str:
    return str(Path(path).resolve())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--chart", required=True)
    parser.add_argument("--data-index", required=True)
    parser.add_argument("--chart-check", required=True)
    parser.add_argument("--verification", required=True)
    parser.add_argument("--export-report", required=True)
    parser.add_argument("--editable-svg", required=True)
    parser.add_argument("--edit-report")
    args = parser.parse_args()
    case = load_json(args.case)
    result_path = Path(args.result).resolve()
    result = load_json(args.result)
    chart = load_json(args.chart)
    index = load_json(args.data_index)
    chart_check = load_json(args.chart_check)
    verification = load_json(args.verification)
    export = load_json(args.export_report)
    expected_id = case.get("case_id", case.get("id"))
    if result.get("case_id") != expected_id or chart.get("case_id") != expected_id:
        raise ValueError("Case, result scaffold, and chart specification case_id values differ")
    result.setdefault("null_reasons", {})
    result["sources"] = [{
        "path": row.get("path"), "input_path": row.get("input_path"), "sha256": row.get("sha256"),
        "version": row.get("version"), "status": row.get("status"), "rows": len(row.get("rows", [])),
        "headers": row.get("headers", []), "errors": row.get("errors", []),
    } for row in index.get("tables", [])]
    result["uncertainty"] = list(chart.get("uncertainty", [])) + [
        {"kind": "data_or_export", "code": row.get("code"), "message": row.get("message"), "path": row.get("path")}
        for row in chart_check.get("warnings", []) + verification.get("warnings", []) + export.get("warnings", [])
    ]
    changed: list[str] = []
    def put(field: str, value: Any) -> None:
        if field in result:
            result[field] = value
            result["null_reasons"].pop(field, None)
            changed.append(field)
    chart_path = resolved(args.chart)
    put("editable_source", {
        "svg": resolved(args.editable_svg), "chart_specification": chart_path,
        "format": "editable SVG + source-value-chart/v1 JSON",
        "layers": ["grid", "axes", "series-lines", "marks", "error-bars", "legend"],
        "text_editable": True, "whole_chart_raster": False,
    })
    put("exported_artifacts", export.get("artifacts", []))
    png = next((row.get("path") for row in export.get("artifacts", []) if row.get("format") == "png" and row.get("exists")), None)
    put("rendered_preview", png)
    if "rendered_preview" in result and png is None:
        result["null_reasons"]["rendered_preview"] = "No actual PNG was produced; see export_report.json"
    put("data_mapping", {
        "chart_check_report": resolved(args.chart_check), "source": chart_check.get("source"),
        "marks": chart_check.get("mapping", []), "mapped_mark_count": len(chart_check.get("mapping", [])),
        "skipped_rows": chart_check.get("skipped_rows", []),
    })
    reports: dict[str, Any] = {
        "chart_check": resolved(args.chart_check), "svg_verification": resolved(args.verification),
        "export_report": resolved(args.export_report), "chart_check_ok": chart_check.get("ok") is True,
        "svg_verification_ok": verification.get("ok") is True, "export_ok": export.get("ok") is True,
        "all_selected_rows_plotted": not chart_check.get("incomplete", True) and not verification.get("incomplete", True),
    }
    if args.edit_report:
        edit = load_json(args.edit_report)
        reports["edit_report"] = resolved(args.edit_report)
        reports["edit_ok"] = edit.get("ok") is True
    put("verification_report", reports)
    original_fields = collect_output_fields(case.get("output_contract"))
    for field in original_fields:
        if field not in changed and result.get(field) is None and field not in {"sources", "uncertainty", "change_records"}:
            result["null_reasons"][field] = "No deterministic semantic mapping; Agent must populate this original contract field from actual artifacts or explicitly retain the limitation"
    complete_checks = all(reports[key] for key in ("chart_check_ok", "svg_verification_ok", "export_ok", "all_selected_rows_plotted")) and reports.get("edit_ok", True)
    unresolved = [field for field in original_fields if result.get(field) is None and field not in {"uncertainty", "change_records"}]
    result["status"] = "complete" if complete_checks and not unresolved and png else "partial"
    result.setdefault("change_records", []).append({
        "timestamp_utc": utc_now(), "operation": "finalize_chart_result_from_actual_reports",
        "inputs": [chart_path, resolved(args.data_index), resolved(args.chart_check), resolved(args.verification), resolved(args.export_report)],
        "outputs": [str(result_path)], "status": "success",
        "details": f"Populated fields: {', '.join(changed)}; final status {result['status']}",
    })
    for field in ("sources", "uncertainty", "change_records", "status"):
        result["null_reasons"].pop(field, None)
    dump_json(result_path, result)
    print({"result": str(result_path), "status": result["status"], "unresolved_original_fields": unresolved})
    return 0 if result["status"] == "complete" else 2


if __name__ == "__main__":
    raise SystemExit(main())
