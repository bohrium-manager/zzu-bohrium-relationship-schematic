#!/usr/bin/env python3
"""Build the actual native-ID run plan or summarize the synthetic compose run.

Required example runtime: Python standard library only. This helper never opens a
PNG and never creates visual-review evidence. Report hashes are file-byte checks,
not visual observations.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shlex
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def read_json(path: str | Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path: str | Path, value: Any) -> None:
    target = Path(path).expanduser().resolve(strict=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def existing_file(value: str | Path) -> Path:
    path = Path(value).expanduser().resolve(strict=True)
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Not a regular file: {path}")
    return path


def evidence_from(value: Any) -> list[dict]:
    """Collect resolved evidence dictionaries without reconstructing locators."""
    found: list[dict] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if key == "evidence" and isinstance(child, list):
                found.extend(item for item in child if isinstance(item, dict))
            else:
                found.extend(evidence_from(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(evidence_from(child))
    unique: dict[str, dict] = {}
    for item in found:
        unique[json.dumps(item, ensure_ascii=False, sort_keys=True)] = item
    return list(unique.values())


def plan_main(args: argparse.Namespace) -> None:
    case, model = read_json(args.case), read_json(args.model)
    registry, snapshot = read_json(args.registry), read_json(args.native_snapshot)
    if case.get("case_id") != "SYN-COMPOSE-001" or model.get("case_id") != case["case_id"]:
        raise ValueError("case/model identity mismatch")
    if registry.get("head") != "v001-change" or len(registry.get("versions", [])) != 2:
        raise ValueError("Expected actual baseline plus v001 compose checkpoint")
    head = registry["versions"][-1]
    deck = existing_file(head["deck_path"])
    if snapshot.get("source_sha256") != sha256(deck) or head.get("deck_sha256") != snapshot["source_sha256"]:
        raise ValueError("Native snapshot/registry/deck bytes disagree")
    native_slides = snapshot.get("slides", [])
    model_slides = model.get("slides", [])
    if len(native_slides) != 6 or len(model_slides) != 6:
        raise ValueError("The actual current native snapshot must contain six pages")
    planned = []
    for model_slide, native_slide in zip(model_slides, native_slides):
        if not model_slide.get("notes", {}).get("body", "").strip() or not native_slide.get("notes", {}).get("body_text", "").strip():
            raise ValueError(f"Missing speaker notes at {model_slide['id']}")
        evidence = evidence_from(model_slide)
        if not evidence:
            raise ValueError(f"Resolved model evidence missing at {model_slide['id']}")
        planned.append({
            "model_slide_id": model_slide["id"],
            "native_slide_id": native_slide["slide_id"],
            "uid": native_slide["uid"],
            "native_partname": native_slide["partname"],
            "role": model_slide["role"],
            "claim": model_slide["title"],
            "evidence": evidence,
            "planned_seconds": 40,
            "speaker_notes_source": "resolved model notes.body; actual native notes snapshot is nonempty",
            "changes": [{
                "operation": "compose",
                "target_model_slide_id": model_slide["id"],
                "reason": f"Compose the synthetic {model_slide['id']} page from the resolved model; this is not an existing-slide edit or a real scientific assertion."
            }],
            "constraints": {"synthetic_only": True, "minimum_body_font_pt": 16}
        })
    plan = {
        "schema": "synthetic-compose-run-plan/v1",
        "case_id": case["case_id"],
        "operation": "compose",
        "slide_count": {"exact": 6},
        "deck_path": str(deck),
        "deck_sha256": snapshot["source_sha256"],
        "native_snapshot": str(Path(args.native_snapshot).resolve(strict=True)),
        "presentation_time": {
            "target_minutes": 4,
            "planned_seconds_per_slide": 40,
            "synthetic_time_allocation": True,
            "measured_delivery": False
        },
        "slides": planned,
        "exceptions": [],
        "visual_completion": "Not requested here: all six current PNGs still require actual agent inspection."
    }
    write_json(args.out, plan)

    render = read_json(args.render_report)
    values = {
        "editable_file": str(deck),
        "page_evidence_map": str(Path(args.result_dir).resolve() / "content_map.json"),
        "speaker_notes": str(Path(args.result_dir).resolve() / "speaker_notes.json"),
        "render_record": {
            "render_report": str(Path(args.render_report).resolve(strict=True)),
            "version_registry": str(Path(args.registry).resolve(strict=True)),
            "pdf": render["pdf_path"],
            "preview_paths": [item["path"] for item in render["previews"]]
        }
    }
    write_json(args.values_out, values)
    print(json.dumps({"plan": str(Path(args.out).resolve()), "values": str(Path(args.values_out).resolve()),
                      "case_id": case["case_id"], "native_slide_ids": [row["native_slide_id"] for row in planned],
                      "planned_seconds": [40] * 6}, ensure_ascii=False))


def optional_json(path: Path) -> Any:
    return read_json(path) if path.is_file() else None


def optional_hash(path: Path) -> str | None:
    return sha256(path) if path.is_file() else None


def report_main(args: argparse.Namespace) -> None:
    root = Path(args.root).expanduser().resolve(strict=True)
    commands_path = root / "logs" / "commands.jsonl"
    commands = [json.loads(line) for line in commands_path.read_text(encoding="utf-8").splitlines() if line.strip()] if commands_path.is_file() else []
    checks: list[dict] = []

    def check(check_id: str, condition: bool, observed: Any, expected_unknown: bool = False) -> None:
        checks.append({"check_id": check_id,
                       "status": "pass" if condition else "unknown" if expected_unknown else "fail",
                       "observed": observed})

    for index, command in enumerate(commands, 1):
        check(f"command_{index:02d}_{command['step']}_exit_zero", command.get("exit_code") == 0,
              {"command": command.get("shell_command"), "exit_code": command.get("exit_code"),
               "argv": command.get("argv"), "log_path": command.get("log_path")})
    if args.failed_step:
        check("run_aborted_at_failed_command", False, {"step": args.failed_step, "exit_code": args.failed_exit})

    paths = {
        "input": root / "input",
        "case": root / "input" / "case.json",
        "task": root / "input" / "task.md",
        "material": root / "input" / "material.json",
        "workorder": root / "input" / "artifacts" / "slide-workorder.json",
        "target_template": root / "input" / "target-template.pptx",
        "scientific_text": root / "input" / "sources.txt",
        "scientific_pdf": root / "input" / "synthetic_source.pdf",
        "scientific_csv": root / "input" / "measurements.csv",
        "discovery": root / "case-work" / "discovery.json",
        "source_allowlist": root / "case-work" / "scientific-documents.json",
        "source_index": root / "case-work" / "evidence" / "source-index.json",
        "template_audit": root / "case-work" / "template-audit.json",
        "baseline_report": root / "case-work" / "baseline.json",
        "version_registry": root / "case-versions" / "versions.json",
        "crop": root / "case-work" / "crops" / "original_crop.png",
        "crop_provenance": root / "case-work" / "crops" / "original_crop.png.provenance.json",
        "chart_data": root / "case-work" / "data" / "chart_values.json",
        "prepared_model": root / "case-work" / "model.prepared.json",
        "current_model": root / "case-work" / "model.resolved.json",
        "origins": root / "case-work" / "origins.json",
        "candidate_deck": root / "case-versions" / "candidate" / "presentation.pptx",
        "make_content_map": root / "case-work" / "make-content-map.json",
        "checkpoint": root / "case-work" / "checkpoint-v001.json",
        "current_native_snapshot": root / "case-versions" / "v001-change" / "snapshot.json",
        "current_deck": root / "case-versions" / "v001-change" / "presentation.pptx",
        "render_report": root / "render" / "render_report.json",
        "pdf": root / "render" / "presentation.pdf",
        "previews_directory": root / "render" / "previews",
        "verify_deck": root / "validation" / "verify_deck.json",
        "run_plan": root / "case-work" / "run-plan.json",
        "contract_values": root / "case-work" / "contract-values.json",
        "workflow_result": root / "result-files" / "result.json",
        "workflow_content_map": root / "result-files" / "content_map.json",
        "speaker_notes": root / "result-files" / "speaker_notes.json",
        "claim_source": root / "result-files" / "claim-source.json"
    }
    data = {name: optional_json(path) for name, path in paths.items() if path.suffix == ".json"}
    case, model, origins = data.get("case"), data.get("current_model"), data.get("origins")
    registry, snapshot = data.get("version_registry"), data.get("current_native_snapshot")
    sources, chart, crop = data.get("source_index"), data.get("chart_data"), data.get("crop_provenance")
    render, verify, plan, result = data.get("render_report"), data.get("verify_deck"), data.get("run_plan"), data.get("workflow_result")

    check("all_case_json_inputs_exist_utf8_documents", all(paths[name].is_file() for name in
          ("case", "task", "material", "workorder")), {name: str(paths[name]) for name in ("case", "task", "material", "workorder")})
    identity = [value.get("case_id") if isinstance(value, dict) else None for value in (case, data.get("material"), data.get("workorder"), model, origins, plan, result)]
    check("case_id_identical_across_case_model_origins_plan_result", bool(identity) and all(value == "SYN-COMPOSE-001" for value in identity), identity)
    check("root_case_contract_is_retained", isinstance(case, dict) and isinstance(case.get("output_contract"), dict) and
          {"editable_file", "page_evidence_map", "speaker_notes", "render_record", "status", "sources", "limitations", "case_id"}.issubset(case["output_contract"]),
          list(case.get("output_contract", {})) if isinstance(case, dict) else None)

    allowlist = data.get("source_allowlist", {}).get("documents", []) if isinstance(data.get("source_allowlist"), dict) else []
    allowed_names = [item.get("path") for item in allowlist]
    check("source_allowlist_exactly_three", allowed_names == ["measurements.csv", "sources.txt", "synthetic_source.pdf"] or
          set(allowed_names) == {"measurements.csv", "sources.txt", "synthetic_source.pdf"} and len(allowed_names) == 3, allowed_names)
    indexed = sources.get("sources", []) if isinstance(sources, dict) else []
    source_types = {item.get("id"): item.get("document_type") for item in indexed}
    check("three_actual_reference_types_resolve", source_types == {"measurements.csv": "csv", "sources.txt": "txt", "synthetic_source.pdf": "pdf"}, source_types)
    excluded = {"case.json", "task.md", "material.json", "artifacts/slide-workorder.json", "target-template.pptx"}
    check("workorders_template_and_material_not_scientific_sources", not excluded.intersection(source_types), sorted(source_types))

    if isinstance(model, dict):
        template_path = Path(model.get("presentation", {}).get("source_deck", ""))
        check("model_uses_actual_absolute_template_and_hash", template_path.is_absolute() and template_path == paths["target_template"].resolve() and
              model["presentation"].get("source_deck_sha256") == optional_hash(template_path),
              {"path": str(template_path), "recorded_hash": model["presentation"].get("source_deck_sha256"), "actual_hash": optional_hash(template_path)})
        figures = [el for slide in model["slides"] for el in slide.get("elements", []) if el.get("kind") == "figure"]
        charts = [el for slide in model["slides"] for el in slide.get("elements", []) if el.get("kind") == "chart"]
        figure = figures[0] if len(figures) == 1 else {}
        chart_element = charts[0] if len(charts) == 1 else {}
        check("figure_binds_actual_crop_path_hash_provenance", len(figures) == 1 and
              Path(figure.get("file", "")) == paths["crop"].resolve() and
              figure.get("artifact_sha256") == optional_hash(paths["crop"]) and
              isinstance(crop, dict) and crop.get("artifact_sha256") == figure.get("artifact_sha256") and
              crop.get("source_sha256") == next((s["sha256"] for s in indexed if s["id"] == "synthetic_source.pdf"), None) and
              figure.get("artifact_provenance") == crop and
              crop.get("required_literal_text_locator", {}).get("literal_text") == "Figure 1. Synthetic interface illustration, not a research result." and
              crop.get("required_literal_text_locator", {}).get("crop_contains_requested_bbox") is True,
              {"figure": {key: figure.get(key) for key in ("file", "artifact_sha256")}, "crop_provenance": crop})
        check("chart_binds_actual_parsed_json_hash", len(charts) == 1 and
              Path(chart_element.get("chart_data", "")) == paths["chart_data"].resolve() and
              chart_element.get("chart_data_hash") == optional_hash(paths["chart_data"]),
              {"path": chart_element.get("chart_data"), "hash": chart_element.get("chart_data_hash"), "actual_hash": optional_hash(paths["chart_data"])})
    else:
        check("model_uses_actual_absolute_template_and_hash", False, None)
        check("figure_binds_actual_crop_path_hash_provenance", False, None)
        check("chart_binds_actual_parsed_json_hash", False, None)

    check("native_chart_source_cells_and_errors_parsed", isinstance(chart, dict) and chart.get("source_id") == "measurements.csv" and
          chart.get("source_rows") == [2, 3] and chart.get("categories") == ["Control", "Response"] and
          chart.get("series", [{}])[0].get("values", [{}])[0].get("raw") == "1.0" and
          chart.get("series", [{}])[0].get("values", [{}, {}])[1].get("raw") == "2.0" and
          chart.get("series", [{}])[0].get("error", {}).get("magnitudes") == [0.1, 0.2],
          {"source_id": chart.get("source_id") if isinstance(chart, dict) else None,
           "source_rows": chart.get("source_rows") if isinstance(chart, dict) else None,
           "series": chart.get("series") if isinstance(chart, dict) else None})
    resolved_evidence = evidence_from(model) if isinstance(model, dict) else []
    locator_kinds = sorted({item.get("locator_kind") for item in resolved_evidence})
    check("text_pdf_and_data_row_evidence_have_locators", {"text_span", "pdf_page", "data_row"}.issubset(set(locator_kinds)) and
          all(item.get("source_id") and item.get("quote") and item.get("display") for item in resolved_evidence),
          {"resolved_evidence_records": len(resolved_evidence), "locator_kinds": locator_kinds})

    versions = registry.get("versions", []) if isinstance(registry, dict) else []
    baseline = versions[0] if versions else {}
    head = versions[-1] if versions else {}
    baseline_snapshot = optional_json(root / "case-versions" / "v000-source" / "snapshot.json") or {}
    check("template_baseline_is_not_an_existing_deck_edit", baseline.get("kind") == "template" and baseline.get("id") == "v000-source" and
          baseline_snapshot.get("slides") == [], {"kind": baseline.get("kind"), "source_slides": len(baseline_snapshot.get("slides", []))})
    current_deck_hash = optional_hash(paths["current_deck"])
    check("checkpoint_v001_binds_current_deck", isinstance(registry, dict) and registry.get("head") == "v001-change" and len(versions) == 2 and
          head.get("deck_sha256") == current_deck_hash and isinstance(snapshot, dict) and snapshot.get("source_sha256") == current_deck_hash,
          {"head": registry.get("head") if isinstance(registry, dict) else None, "deck_sha256": current_deck_hash})
    expected_uids = [f"compose:{slide['id']}" for slide in model.get("slides", [])] if isinstance(model, dict) else []
    lineage = origins.get("lineage_map", {}) if isinstance(origins, dict) else {}
    actual_native = snapshot.get("slides", []) if isinstance(snapshot, dict) else []
    check("actual_native_ids_and_meaningful_compose_uids", len(actual_native) == 6 and len({slide.get("slide_id") for slide in actual_native}) == 6 and
          [slide.get("uid") for slide in actual_native] == expected_uids and list(lineage.values()) == expected_uids and
          all(str(key) == f"native:{slide['slide_id']}" for key, slide in zip(lineage, actual_native)),
          [{"native_slide_id": slide.get("slide_id"), "native_partname": slide.get("partname"), "uid": slide.get("uid")} for slide in actual_native])
    check("six_actual_native_notes_nonempty", len(actual_native) == 6 and all(slide.get("notes", {}).get("body_text", "").strip() for slide in actual_native),
          [{"native_slide_id": slide.get("slide_id"), "notes_characters": len(slide.get("notes", {}).get("body_text", ""))} for slide in actual_native])

    if isinstance(render, dict):
        previews = render.get("previews", [])
        preview_paths = [Path(item.get("path", "")) for item in previews]
        real_previews = len(previews) == 6 and all(path.is_file() and path.suffix == ".png" and sha256(path) == item.get("sha256") and
                          path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" for path, item in zip(preview_paths, previews))
        pdf_ok = paths["pdf"].is_file() and paths["pdf"].read_bytes()[:5] == b"%PDF-" and sha256(paths["pdf"]) == render.get("pdf_sha256")
        check("actual_pdf_and_six_hashed_png_previews_at_96dpi", pdf_ok and real_previews and render.get("page_count") == 6 and render.get("requested_dpi") == 96,
              {"pdf": str(paths["pdf"]), "pdf_sha256": optional_hash(paths["pdf"]), "png_count": len(previews), "dpi": render.get("requested_dpi")})
        check("preview_paths_inside_actual_test_render_root", all(path.is_absolute() and path.parent == paths["previews_directory"].resolve() for path in preview_paths), [str(path) for path in preview_paths])
        check("manual_visual_review_flag_is_not_true", render.get("manual_visual_review_confirmed") is not True and render.get("visual_review_record") is None,
              {"manual_visual_review_confirmed": render.get("manual_visual_review_confirmed"), "visual_review_record": render.get("visual_review_record")}, expected_unknown=True)
    else:
        for name in ("actual_pdf_and_six_hashed_png_previews_at_96dpi", "preview_paths_inside_actual_test_render_root", "manual_visual_review_flag_is_not_true"):
            check(name, False, None, expected_unknown=name == "manual_visual_review_flag_is_not_true")

    check("legacy_compose_verifier_technical_pass_pending_review", isinstance(verify, dict) and verify.get("ok") is True and
          verify.get("ready_for_complete_result") is False and verify.get("status") == "technical_pass_pending_review" and
          verify.get("failures") == [] and verify.get("deck_sha256") == current_deck_hash and len(verify.get("native_chart_checks", [])) == 1 and
          all(item.get("workbook_verified") for item in verify.get("native_chart_checks", [])),
          verify)
    make_map = data.get("make_content_map") or {}
    check("make_deck_content_map_has_six_current_pages", make_map.get("presentation") == "presentation.pptx" and len(make_map.get("slides", [])) == 6 and
          all(page.get("speaker_notes", "").strip() for page in make_map.get("slides", [])),
          {"presentation": make_map.get("presentation"), "pages": len(make_map.get("slides", []))})

    planned = plan.get("slides", []) if isinstance(plan, dict) else []
    check("run_plan_binds_all_actual_native_ids_roles_claims_evidence", isinstance(plan, dict) and plan.get("slide_count") == {"exact": 6} and
          len(planned) == 6 and [row.get("native_slide_id") for row in planned] == [slide.get("slide_id") for slide in actual_native] and
          all(row.get("role") and row.get("claim") and row.get("evidence") and row.get("changes", [{}])[0].get("reason") for row in planned),
          [{"native_slide_id": row.get("native_slide_id"), "role": row.get("role"), "claim": row.get("claim"), "evidence_count": len(row.get("evidence", []))} for row in planned])
    check("four_minutes_and_forty_seconds_are_synthetic_only", isinstance(plan, dict) and
          plan.get("presentation_time") == {"target_minutes": 4, "planned_seconds_per_slide": 40, "synthetic_time_allocation": True, "measured_delivery": False} and
          [row.get("planned_seconds") for row in planned] == [40] * 6,
          plan.get("presentation_time") if isinstance(plan, dict) else None)

    diagnostics = result.get("_workflow_diagnostics", {}).get("limitations", {}) if isinstance(result, dict) else {}
    legacy_diagnostics = result.get("limitations", {}) if isinstance(result, dict) and isinstance(result.get("limitations"), dict) else {}
    workflow_failures = diagnostics.get("hard_validation_failures", legacy_diagnostics.get("hard_validation_failures", ["workflow diagnostics missing"]))
    unresolved = result.get("unresolved_output_contract_fields", []) if isinstance(result, dict) else ["workflow result missing"]
    check("workflow_partial_only_for_expected_noncompletion", isinstance(result, dict) and result.get("status") == "partial" and workflow_failures == [] and not unresolved and
          result.get("artifacts", {}).get("presentation", {}).get("sha256") == current_deck_hash and
          result.get("artifacts", {}).get("pdf_and_previews", {}).get("all_current_pngs_reviewed") is False,
          {"status": result.get("status") if isinstance(result, dict) else None, "hard_validation_failures": workflow_failures,
           "unresolved_output_contract_fields": unresolved, "uncertainty": result.get("uncertainty") if isinstance(result, dict) else None})
    check("full_original_output_contract_and_every_field_bound", isinstance(result, dict) and isinstance(case, dict) and
          result.get("original_output_contract") == case.get("output_contract") and all(name in result and result[name] is not None for name in case.get("output_contract", {})),
          {name: result.get(name) if isinstance(result, dict) else None for name in (case.get("output_contract", {}) if isinstance(case, dict) else {})})
    final_map = data.get("workflow_content_map") or {}
    final_pages = final_map.get("slides", [])
    check("finalizer_content_map_uses_current_plan_pages_evidence_notes", len(final_pages) == 6 and final_map.get("deck_sha256") == current_deck_hash and
          [page.get("native_slide_id") for page in final_pages] == [row.get("native_slide_id") for row in planned] and
          [page.get("claim") for page in final_pages] == [row.get("claim") for row in planned] and
          [page.get("narrative_role") for page in final_pages] == [row.get("role") for row in planned] and
          all(page.get("sources") and page.get("speaker_notes_present") and page.get("change_reasons") for page in final_pages),
          [{"native_slide_id": page.get("native_slide_id"), "claim": page.get("claim"), "sources": len(page.get("sources", [])),
            "notes": page.get("speaker_notes_present"), "change_reasons": page.get("change_reasons")} for page in final_pages])
    check("no_agent_visual_review_record_exists_and_none_claimed", not (root / "visual-review.json").exists() and
          not (root / "render" / "visual-review.json").exists() and
          isinstance(result, dict) and "No current-version visual-review record supplied" in result.get("uncertainty", []),
          {"visual_review_performed": False, "visual_review_record_created": False}, expected_unknown=True)

    pending_review_core_bug = (isinstance(verify, dict) and verify.get("ok") is True and
                               verify.get("ready_for_complete_result") is False and
                               verify.get("status") == "technical_pass_pending_review" and
                               workflow_failures == ["Compose object/evidence verification failed or is stale"])
    check("core_does_not_turn_pending_visual_review_into_compose_hard_failure", not pending_review_core_bug,
          {"detected": pending_review_core_bug,
           "core_location": "scripts/workflow_result.py, compose branch requiring legacy.ready_for_complete_result",
           "verify_status": verify.get("status") if isinstance(verify, dict) else None,
           "ready_for_complete_result": verify.get("ready_for_complete_result") if isinstance(verify, dict) else None,
           "workflow_hard_validation_failures": workflow_failures})

    hard_failures = [f"{item['check_id']}: {item.get('observed')}" for item in checks if item["status"] == "fail"]
    if isinstance(workflow_failures, list):
        hard_failures.extend(str(item) for item in workflow_failures)
    status = "partial" if not hard_failures and isinstance(result, dict) and result.get("status") == "partial" else "failed" if hard_failures else "unknown"
    previews = render.get("previews", []) if isinstance(render, dict) else []
    core_issues = ([{"issue_id": "compose_pending_review_misclassified_as_hard_failure",
                     "severity": "core_bug_preserved_not_modified",
                     "script": "scripts/workflow_result.py",
                     "observed": "verify_deck ok=true/status=technical_pass_pending_review/ready_for_complete_result=false is rejected as 'Compose object/evidence verification failed or is stale' even though visual review is separately optional and absent.",
                     "impact": "The desired hard_validation_failures=[] cannot be obtained truthfully without changing the core validator or forging verify_deck readiness; neither was done."}]
                   if pending_review_core_bug else [])
    report = {
        "schema": "synthetic-compose-proof/v1",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        "synthetic_only": True,
        "formal_comparison": False,
        "platform_score": None,
        "work_root": str(root),
        "case_id": "SYN-COMPOSE-001",
        "status": status,
        "delivery_completed": False,
        "shipment_promoted": False,
        "visual_review": {"performed": False, "record_created": False, "reviewed_png_count": 0,
                          "pending_png_count": len(previews), "note": "PNG hashes/geometry only were checked by code. No PNG was viewed; an actual agent must inspect all six before completion."},
        "actual_check_count": len(checks),
        "technical_checks_passed_count": sum(item["status"] == "pass" for item in checks),
        "expected_unknown_check_count": sum(item["status"] == "unknown" for item in checks),
        "hard_validation_failures": hard_failures,
        "checks": checks,
        "commands": commands,
        "paths": {name: str(path) for name, path in paths.items()},
        "actual_artifacts": {"pptx": str(paths["current_deck"]), "pptx_sha256": current_deck_hash,
                             "pdf": str(paths["pdf"]), "pdf_sha256": optional_hash(paths["pdf"]),
                             "png_previews": previews},
        "hashes": {"current_model_sha256": optional_hash(paths["current_model"]),
                   "prepared_model_sha256": optional_hash(paths["prepared_model"]),
                   "target_template_sha256": optional_hash(paths["target_template"]),
                   "candidate_deck_sha256": optional_hash(paths["candidate_deck"]),
                   "current_deck_sha256": current_deck_hash,
                   "registry_sha256": optional_hash(paths["version_registry"]),
                   "source_index_sha256": optional_hash(paths["source_index"]),
                   "render_report_sha256": optional_hash(paths["render_report"]),
                   "workflow_result_sha256": optional_hash(paths["workflow_result"])},
        "current_native_snapshot": snapshot,
        "current_run_plan": plan,
        "verify_deck_status": verify.get("status") if isinstance(verify, dict) else None,
        "workflow_status": result.get("status") if isinstance(result, dict) else None,
        "unresolved_output_contract_fields": unresolved,
        "core_issues": core_issues,
        "limitations": ["No agent visual review was performed and no visual-review record was created.",
                        "This is a synthetic interface generation proof, not a scientific evaluation, formal comparison, delivery, or platform score."]
    }
    write_json(args.out, report)
    print(json.dumps({"report": str(Path(args.out).resolve()), "status": status,
                      "actual_check_count": len(checks), "hard_validation_failures": hard_failures,
                      "pptx": str(paths["current_deck"]), "pdf": str(paths["pdf"]),
                      "png_count": len(previews)}, ensure_ascii=False))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    plan = subparsers.add_parser("plan")
    for name in ("case", "model", "registry", "native-snapshot", "render-report", "result-dir", "out", "values-out"):
        plan.add_argument("--" + name, required=True)
    report = subparsers.add_parser("report")
    report.add_argument("--root", required=True)
    report.add_argument("--out", required=True)
    report.add_argument("--failed-step")
    report.add_argument("--failed-exit", type=int)
    args = parser.parse_args()
    try:
        plan_main(args) if args.command == "plan" else report_main(args)
    except (OSError, ValueError, TypeError, KeyError, IndexError, json.JSONDecodeError) as error:
        parser.exit(2, f"error: {type(error).__name__}: {error}")


if __name__ == "__main__":
    main()
