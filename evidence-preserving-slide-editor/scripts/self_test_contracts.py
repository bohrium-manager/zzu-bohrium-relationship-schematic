#!/usr/bin/env python3
"""Synthetic-only checks for native geometry, report chaining, and actual contract types.

This is an implementation test, not an organizer case, scientific study, formal
comparison, visual-quality certificate, or platform evaluation. No review flag or
score is invented. Pass --work with a path that does not yet exist.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import subprocess
import sys
import traceback
from pathlib import Path
from types import SimpleNamespace
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import attach_diagnostics, file_hash, get_diagnostics, read_json, write_json
from failure_result import build as build_failure
from native_parts import snapshot_presentation

CASE_ID = "SYN-GEOMETRY-CONTRACTS"
SEMANTICS = "Synthetic interface testing only; not a research result or formal evaluation."


def run(script: str, arguments: list[str], expected: int = 0, timeout: int = 180) -> subprocess.CompletedProcess:
    completed = subprocess.run([sys.executable, str(SCRIPT_DIR / script), *arguments],
                               capture_output=True, text=True, timeout=timeout, check=False)
    if completed.returncode != expected:
        raise RuntimeError(f"{script}: exit={completed.returncode}, expected={expected}\n"
                           f"stdout={completed.stdout}\nstderr={completed.stderr}")
    return completed


def failure_checks(work: Path) -> list[dict[str, Any]]:
    case = {
        "case_id": "SYN-FAILURE-CONTRACT", "output_contract": {
            "case_id": {"type": "string"}, "status": {"type": "boolean"},
            "editable_source": {"type": "object"}, "export_artifact": {"type": "string"},
            "content_map": {"type": "object"}, "compliance_checks": {"type": "array"},
            "exceptions": {"type": "array", "items": {"type": "string"}}, "limitations": {"type": "string"},
            "_workflow_diagnostics": {"type": "boolean"},
        },
    }
    case_path, extra_path = work / "failure-case.json", work / "extra-exceptions.json"
    write_json(case_path, case)
    write_json(extra_path, {"exceptions": [{"code": "synthetic_missing_source_text",
                                              "message": "Synthetic missing-text limitation retained as a separate exception."}]})
    args = SimpleNamespace(case=str(case_path), stage="synthetic_material_audit",
                           reason="Synthetic source text unavailable; no fabricated presentation facts.",
                           deck=None, pdf=None, sources=None, plan=None, values=None,
                           output_dir=str(work / "failure-output"), extra_exception=[str(extra_path)])
    result = build_failure(args)
    diagnostic = get_diagnostics(result)
    assert result["status"] is False
    assert result["_workflow_diagnostics"] is None  # Original field, not overwritten by internal diagnostics.
    assert isinstance(result["limitations"], str) and "unavailable" in result["limitations"]
    assert any(record.get("check_id") == "synthetic_missing_source_text"
               for record in diagnostic["failure_trace"]["records"]), diagnostic["failure_trace"]
    assert len(result["exceptions"]) == 2 and all(isinstance(item, str) for item in result["exceptions"])
    assert "_workflow_diagnostics" in diagnostic["unresolved_output_contract_fields"]
    assert diagnostic["limitations"]["additional_exceptions"][0]["blocks_completion"] is True
    bad_values = work / "forbidden-success-values.json"
    write_json(bad_values, {"status": "complete"})
    args.values = str(bad_values)
    try:
        build_failure(args)
    except ValueError as error:
        rejected = "cannot be rewritten as success" in str(error)
    else:
        rejected = False
    assert rejected
    return [{"check_id": "failure_respects_actual_types_supplemental_exceptions_and_metadata_collision",
             "status": "pass", "observed": {"status_is_boolean_false": result["status"] is False,
                                            "limitations_is_string": isinstance(result["limitations"], str),
                                            "original_collision_value": result["_workflow_diagnostics"],
                                            "supplemental_exception_retained": True}},
            {"check_id": "failure_cannot_be_promoted_by_values", "status": "pass", "observed": rejected}]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, help="A new directory for every synthetic fixture and output")
    args = parser.parse_args()
    work = Path(args.work).expanduser().absolute()
    if os.path.lexists(work) or not work.name or work.parent == work:
        parser.exit(2, f"error: --work must be a new, bounded path: {work}")
    checks: list[dict[str, Any]] = []
    try:
        from pptx import Presentation
        from pptx.util import Inches, Pt
        from PIL import Image

        work.mkdir(parents=True, exist_ok=False)
        checks.extend(failure_checks(work))
        inputs = work / "input"
        inputs.mkdir()
        source_path = inputs / "starting-deck.pptx"
        pixel_path = inputs / "color-matrix.png"
        pixels = [(255, 255, 255), (31, 119, 180), (31, 119, 180), (255, 255, 255)]
        raster = Image.new("RGB", (2, 2))
        raster.putdata(pixels)
        raster.save(pixel_path)
        prs = Presentation()
        prs.slide_width, prs.slide_height = Inches(13.333333), Inches(7.5)
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        title = slide.shapes.add_textbox(Inches(0.5), Inches(0.25), Inches(8.0), Inches(0.6))
        title.text = "SYNTHETIC GEOMETRY CONTRACT"
        title.text_frame.paragraphs[0].runs[0].font.size = Pt(24)
        picture = slide.shapes.add_picture(str(pixel_path), Inches(0.5), Inches(3.6), width=Inches(2), height=Inches(1))
        line = slide.shapes.add_connector(1, Inches(4.0), Inches(1.0), Inches(5.0), Inches(1.0))
        slide.notes_slide.notes_text_frame.text = (
            "This synthetic interface slide tests native picture and line geometry only. "
            "Its pixel matrix and positions make no scientific claim; current-page visual review remains pending."
        )
        prs.core_properties.author = ""
        prs.core_properties.comments = SEMANTICS
        prs.save(source_path)
        contract = {
            "case_id": {"type": "string"}, "status": {"type": "boolean"},
            "editable_source": {"type": "object"}, "export_artifact": {"type": "object"},
            "content_map": {"type": "object"}, "speaker_notes": {"type": "string"},
            "limitations": {"type": "string"},
        }
        case = {"case_id": CASE_ID, "instruction": SEMANTICS, "output_contract": contract}
        case_path = inputs / "case.json"
        source_index_path = work / "source-index.json"
        write_json(case_path, case)
        write_json(source_index_path, {"schema": "academic-presentation-sources/v1", "root": str(inputs),
                                       "sources": [], "limits": ["Synthetic geometry fixture: no scientific source claims."]})
        source_snapshot = snapshot_presentation(source_path)
        source_slide = source_snapshot["slides"][0]
        slide_id = source_slide["slide_id"]
        versions = work / "versions"
        run("native_versions.py", ["baseline", "--source", str(source_path), "--kind", "starting_deck",
                                      "--versions-root", str(versions), "--out", str(work / "baseline.json")])
        baseline = read_json(work / "baseline.json")
        empty_sha = hashlib.sha256(b"").hexdigest()
        targets = [
            (picture.shape_id, (0.10, 0.20, 0.26, 0.28), "Move only the synthetic picture; preserve its bitmap."),
            (line.shape_id, (0.48, 0.68, 0.40, 0.12), "Move only the synthetic native line; preserve its object type."),
        ]
        changeset = {
            "schema": "evidence-preserving-changeset/v1", "case_id": CASE_ID,
            "base_deck_sha256": file_hash(source_path),
            "lineage_map": {source_slide["native_uid"]: f"starting_deck:{slide_id}"},
            "scope": {"slide_ids": [slide_id], "allow_geometry": True},
            "constraints": {"slide_count": {"exact": 1}},
            "operations": [{"op_id": f"synthetic-geometry-{shape_id}", "kind": "set_shape_geometry",
                            "target_slide_id": slide_id, "source_ordinal": 1, "target_shape_id": shape_id,
                            "box": box,
                            "expected_text": "", "expected_text_sha256": empty_sha, "reason": reason}
                           for shape_id, box, reason in targets],
        }
        changeset_path = work / "geometry.changeset.json"
        write_json(changeset_path, changeset)
        candidate = versions / "candidate" / "presentation.pptx"
        edit_origins, edit_report_path = work / "geometry.origins.json", work / "geometry.edit-report.json"
        run("native_edit.py", ["--source", str(source_path), "--case", str(case_path), "--input-root", str(inputs),
                                 "--changeset", str(changeset_path), "--sources", str(source_index_path),
                                 "--out", str(candidate), "--origins", str(edit_origins), "--report", str(edit_report_path)])
        edit_report = read_json(edit_report_path)
        selected = Presentation(str(candidate))
        observed_shapes = {shape.shape_id: shape for shape in selected.slides[0].shapes}
        for shape_id, box, _ in targets:
            shape = observed_shapes[shape_id]
            expected = (int(box[0] * selected.slide_width), int(box[1] * selected.slide_height),
                        int((box[0] + box[2]) * selected.slide_width) - int(box[0] * selected.slide_width),
                        int((box[1] + box[3]) * selected.slide_height) - int(box[1] * selected.slide_height))
            assert (shape.left, shape.top, shape.width, shape.height) == expected
        assert all(record["after_text"] is None and record["after_text_sha256"] is None
                   and record["before_geometry"] != record["after_geometry"] for record in edit_report["operations"])
        snapshot_after = snapshot_presentation(candidate, baseline["lineage_map"] if "lineage_map" in baseline else None)
        embedded = [part for name, part in snapshot_after["package_parts"].items() if name.endswith(".png")]
        assert len(embedded) == 1 and embedded[0]["raw_sha256"] == file_hash(pixel_path)
        assert edit_report["native_invariants"]["preexisting_present_binary_payloads_preserved"] is True
        checks.append({"check_id": "native_picture_and_line_geometry_and_binary_preservation", "status": "pass",
                       "observed": {"native_slide_id": slide_id, "operations": edit_report["operations"],
                                    "source_unchanged": file_hash(source_path) == changeset["base_deck_sha256"]}})
        run("native_versions.py", ["checkpoint", "--versions-root", str(versions), "--candidate", str(candidate),
                                      "--reason", "Checkpoint audited synthetic picture and line geometry without flattening.",
                                      "--origins-json", str(edit_origins), "--report", str(work / "v001.checkpoint.json")])
        registry_path = versions / "versions.json"
        registry = read_json(registry_path)
        final_deck = Path(registry["versions"][-1]["deck_path"])
        accepted_sha, registry_sha = file_hash(final_deck), file_hash(registry_path)
        render_dir = work / "render"
        run("render_deck.py", ["--deck", str(final_deck), "--outdir", str(render_dir), "--dpi", "96"], timeout=300)
        render_path = render_dir / "render_report.json"
        render = read_json(render_path)
        assert render["manual_visual_review_confirmed"] is None and render["visual_review_record"] is None
        assert render["page_count"] == 1 and len(render["previews"]) == 1
        assert Path(render["pdf_path"]).read_bytes().startswith(b"%PDF-")
        assert Path(render["previews"][0]["path"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        checks.append({"check_id": "default_render_path_and_actual_pdf_png_without_visual_claim", "status": "pass",
                       "observed": {"default_report": str(render_path), "page_count": 1,
                                    "manual_review": render["manual_visual_review_confirmed"]}})
        plan = {"case_id": CASE_ID, "slide_count": {"exact": 1},
                "presentation_time": {"planned_seconds": 12, "synthetic_only": True, "measured_delivery": False},
                "slides": [{"native_slide_id": slide_id, "role": "navigation", "claim": "SYNTHETIC GEOMETRY CONTRACT",
                            "evidence": [], "preexisting_preserved_content": True, "planned_seconds": 12,
                            "changes": [{"kind": row["kind"], "reason": row["reason"]} for row in changeset["operations"]]}],
                "exceptions": []}
        plan_path, values_path = work / "plan.json", work / "values.json"
        write_json(plan_path, plan)
        write_json(values_path, {"limitations": "No current Agent visual review; this synthetic geometry result is partial."})
        result_path = work / "result.json"
        run("workflow_result.py", ["--case", str(case_path), "--plan", str(plan_path), "--kind", "edit",
                                    "--deck", str(final_deck), "--native-report", str(edit_report_path),
                                    "--sources", str(source_index_path), "--render", str(render_path),
                                    "--registry", str(registry_path), "--values", str(values_path),
                                    "--output-dir", str(work / "result-files"), "--out", str(result_path)])
        result = read_json(result_path)
        diagnostics = get_diagnostics(result)
        assert result["status"] is False and result["case_id"] == CASE_ID
        assert isinstance(result["limitations"], str) and isinstance(result["content_map"], dict)
        assert result["editable_source"]["sha256"] == accepted_sha
        assert result["export_artifact"]["pdf"]["sha256"] == render["pdf_sha256"]
        assert diagnostics["limitations"]["hard_validation_failures"] == []
        assert diagnostics["artifacts"]["presentation"]["sha256"] == accepted_sha
        checks.append({"check_id": "typed_boolean_partial_string_limitation_and_diagnostic_bindings", "status": "pass",
                       "observed": {"status": result["status"], "limitations": result["limitations"],
                                    "unresolved": result["unresolved_output_contract_fields"]}})
        # Deliberately wrong adaptation bytes must never be mistaken for a valid predecessor.
        bad_adapt_path = work / "deliberately-wrong-adapt-report.json"
        bad_adapt = {"schema": "academic-presentation-native-adapt-report/v1", "status": "native_opc_graph_adapt_verified",
                     "output_sha256": "0" * 64, "warnings": [], "synthetic_deliberately_invalid_fixture": True}
        write_json(bad_adapt_path, bad_adapt)
        bad_plan = copy.deepcopy(plan)
        bad_plan_path = work / "wrong-chain-plan.json"
        write_json(bad_plan_path, bad_plan)
        run("workflow_result.py", ["--case", str(case_path), "--plan", str(bad_plan_path), "--kind", "edit",
                                    "--deck", str(final_deck), "--native-report", str(bad_adapt_path),
                                    "--native-report", str(edit_report_path), "--sources", str(source_index_path),
                                    "--render", str(render_path), "--registry", str(registry_path), "--values", str(values_path),
                                    "--output-dir", str(work / "wrong-chain-files"), "--out", str(work / "wrong-chain-result.json")])
        wrong = read_json(work / "wrong-chain-result.json")
        failures = get_diagnostics(wrong)["limitations"]["hard_validation_failures"]
        assert failures and any("source hash does not match" in item for item in failures), failures
        assert file_hash(final_deck) == accepted_sha and file_hash(registry_path) == registry_sha
        assert read_json(registry_path)["head"] == "v001-change"
        checks.append({"check_id": "mismatched_adapt_edit_chain_is_a_hard_failure_without_version_advance", "status": "pass",
                       "observed": {"hard_validation_failures": failures, "accepted_head_sha256": accepted_sha,
                                    "head": read_json(registry_path)["head"],
                                    "wrong_adapt_fixture": str(bad_adapt_path)}})
        assert not any(path.is_symlink() for path in work.rglob("*"))
        write_json(work / "actual-result.json", result)
        report = {"schema": "evidence-preserving-contract-self-test/v1", "synthetic_only": True,
                  "formal_comparison": False, "platform_score": None, "visual_review_performed": False,
                  "status": "technical_checks_pass_partial_pending_visual_review",
                  "check_count": len(checks), "checks_passed": sum(item["status"] == "pass" for item in checks),
                  "checks": checks, "native_edit_report": str(edit_report_path),
                  "render_report": str(render_path), "typed_result": str(result_path),
                  "registry": str(registry_path), "no_delivery_or_promotion": True}
        write_json(work / "report.json", report)
        print(json.dumps({"status": report["status"], "checks": f"{report['checks_passed']}/{report['check_count']}",
                          "report": str(work / "report.json")}, ensure_ascii=False))
        return 0
    except Exception as error:
        failure = {"schema": "evidence-preserving-contract-self-test/v1", "synthetic_only": True,
                   "formal_comparison": False, "platform_score": None, "visual_review_performed": False,
                   "status": "failed", "error": str(error), "traceback": traceback.format_exc(),
                   "checks": checks, "no_delivery_or_promotion": True}
        write_json(work / "report.json", failure)
        print(json.dumps({"status": "failed", "error": str(error), "report": str(work / "report.json")}, ensure_ascii=False))
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
