#!/usr/bin/env python3
"""Copy already verified native/rendered artifacts without changing bytes or audit history."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

from common import ContractError, file_hash, get_diagnostics, read_json, write_json
from native_parts import snapshot_presentation
from render_deck import visual_review_status


def _live_paths(value: Any, mappings: dict[str, str]) -> Any:
    if isinstance(value, dict):
        return {key: _live_paths(item, mappings) for key, item in value.items()}
    if isinstance(value, list):
        return [_live_paths(item, mappings) for item in value]
    return mappings.get(value, value) if isinstance(value, str) else value


def _atomic_json(path: Path, value: Any) -> None:
    with tempfile.NamedTemporaryFile(prefix=".delivery-", suffix=".json", dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
    try:
        write_json(temporary, value)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def deliver(args: argparse.Namespace) -> dict[str, Any]:
    source_result = Path(args.result).expanduser().resolve()
    raw_outdir = Path(args.output_dir).expanduser()
    if raw_outdir.is_symlink():
        raise ContractError("The delivery directory itself must not be a symlink")
    outdir = raw_outdir.resolve()
    protected = Path(args.input_root).expanduser().resolve()
    if outdir == protected or outdir.is_relative_to(protected) or source_result.is_relative_to(protected):
        raise ContractError("Delivery and result sources must be outside the protected input root")
    case = read_json(args.case)
    result = read_json(source_result)
    if not isinstance(result, dict) or result.get("case_id") != case.get("case_id"):
        raise ContractError("The result must preserve the actual case_id")
    if result.get("status") not in {"complete", "completed", "success", "partial", "incomplete", "failed", "error", True, False}:
        raise ContractError("Only a declared complete or partial workflow result can be copied")
    diagnostics = get_diagnostics(result)
    limitations = diagnostics.get("limitations")
    if not diagnostics or not isinstance(limitations, dict):
        raise ContractError("A typed workflow-diagnostics record is required for delivery")
    if limitations.get("hard_validation_failures"):
        raise ContractError("A result with failed native/render hard guards cannot replace accepted artifacts")
    if result["status"] in {"partial", "incomplete", "failed", "error", False} and not any(
            limitations.get(key) or diagnostics.get(key) for key in
            ("exceptions", "source_or_layout_limits", "unresolved_output_contract_fields", "uncertainty")):
        raise ContractError("A partial result must retain at least one specific limitation or unresolved reason")
    deck = Path(args.deck).expanduser().resolve()
    deck_sha = file_hash(deck)
    render = read_json(args.reviewed_render_report)
    if render.get("presentation_path") != str(deck) or render.get("presentation_sha256") != deck_sha:
        raise ContractError("Reviewed render does not match the selected native deck")
    if not render.get("manual_visual_review_confirmed") or not render.get("visual_review_record"):
        raise ContractError("Every current PNG must have actual agent observations before shipping")
    if not visual_review_status(render["visual_review_record"], deck_sha, render.get("previews", [])):
        raise ContractError("Visual observations do not cover all current PNG bytes or they record unresolved issues")
    if len(snapshot_presentation(deck)["slides"]) != len(render["previews"]):
        raise ContractError("The PPTX and reviewed preview page counts differ")
    pdf = Path(render["pdf_path"])
    if file_hash(pdf) != render.get("pdf_sha256") or not pdf.read_bytes().startswith(b"%PDF-"):
        raise ContractError("The actual reviewed PDF is unavailable")
    bindings = diagnostics.get("artifacts", result.get("artifacts", {}))
    if not isinstance(bindings, dict):
        raise ContractError("The current result does not contain usable artifact bindings")
    if bindings.get("presentation", {}).get("sha256") != deck_sha:
        raise ContractError("The result does not bind the selected PPTX")
    if bindings.get("pdf_and_previews", {}).get("pdf", {}).get("sha256") != file_hash(pdf):
        raise ContractError("The result does not bind the selected PDF")

    targets = {deck: outdir / "presentation.pptx", pdf: outdir / "presentation.pdf"}
    preview_pairs = []
    mappings = {str(deck): str(outdir / "presentation.pptx"), str(pdf): str(outdir / "presentation.pdf"),
                str(Path(args.reviewed_render_report).expanduser().resolve()): str(outdir / "render-report.json")}
    for record in sorted(render["previews"], key=lambda row: row["page"]):
        source = Path(record["path"]).resolve()
        if file_hash(source) != record["sha256"]:
            raise ContractError(f"Preview {record['page']} has changed since visual review")
        destination = outdir / "previews" / f"slide-{int(record['page']):02d}.png"
        targets[source] = destination
        preview_pairs.append((source, destination))
        mappings[str(source)] = str(destination)
    text_sources: list[tuple[Path, Path]] = []
    roles = {"content_map.json": "content_map", "claim-source.json": "claim_source",
             "speaker_notes.json": "speaker_notes", "plan.json": "plan",
             "time.json": "time", "changes.json": "changes", "source-to-final.diff.json": "source_to_final_diff"}
    metadata: dict[str, Any] = {}
    for name, role in roles.items():
        if not isinstance(bindings.get(role), str):
            raise ContractError(f"The verified result lacks its required {role} record")
        source_path = Path(bindings[role]).expanduser().resolve()
        if file_hash(source_path) is None:  # Regular-file and source availability check.
            raise ContractError(f"Required {role} record is not a regular input file")
        record = read_json(source_path)
        text_sources.append((source_path, outdir / name))
        mappings[str(source_path)] = str(outdir / name)
        if not isinstance(record, dict):
            raise ContractError(f"Sidecar {role} must be a JSON object")
        if "case_id" in record and record["case_id"] != case["case_id"]:
            raise ContractError(f"Sidecar {role} has a different case_id")
        if name in {"content_map.json", "claim-source.json", "speaker_notes.json", "changes.json"} and record.get("deck_sha256") != deck_sha:
            raise ContractError(f"Sidecar {role} is stale for this presentation")
        if name == "source-to-final.diff.json" and record.get("after_source_sha256") != deck_sha:
            raise ContractError("The source-to-final diff does not bind the selected deck")
        metadata[name] = record
    visual_path = Path(render["visual_review_record"]).expanduser().resolve()
    visual_record = read_json(visual_path)
    if not isinstance(visual_record, dict) or visual_record.get("schema") != "evidence-preserving-visual-review/v1" or visual_record.get("presentation_sha256") != deck_sha:
        raise ContractError("The standalone visual-review record has an invalid schema or deck binding")
    copied_review = _live_paths(visual_record, mappings)
    copied_review["original_record_provenance"] = {"path": str(visual_path), "sha256": file_hash(visual_path)}
    metadata["visual-review.json"] = copied_review
    text_sources.append((visual_path, outdir / "visual-review.json"))
    mappings[str(visual_path)] = str(outdir / "visual-review.json")
    history_path = bindings.get("version_registry")
    if history_path:
        history_path = Path(history_path).expanduser().resolve()
        history = read_json(history_path)
        if not isinstance(history, dict) or not isinstance(history.get("head"), str) or not isinstance(history.get("versions"), list):
            raise ContractError("The selected version registry does not have an explicit head and version records")
        selected = [entry for entry in history["versions"] if isinstance(entry, dict) and entry.get("id") == history["head"]]
        if len(selected) != 1 or selected[0].get("deck_sha256") != deck_sha:
            raise ContractError("The selected registry head does not bind the delivered PPTX bytes")
        if history != metadata["changes.json"].get("version_registry"):
            raise ContractError("The registry file differs from the selected history embedded in the verified result")
        metadata["version-registry.json"] = history
        text_sources.append((history_path, outdir / "version-registry.json"))
        mappings[str(history_path)] = str(outdir / "version-registry.json")
    template_binding = diagnostics.get("template_audit")
    if template_binding:
        if not isinstance(template_binding, dict) or file_hash(template_binding["audit_path"]) != template_binding.get("audit_sha256"):
            raise ContractError("The bound template-audit text is missing or changed")
        audit = read_json(template_binding["audit_path"])
        if audit.get("schema") != "academic-presentation-template/v1" or audit.get("source_sha256") != template_binding.get("template_sha256"):
            raise ContractError("The delivered template audit does not bind the audited template bytes")
        if Path(audit.get("source", "")).resolve() != Path(template_binding["template"]).resolve() or Path(template_binding["template"]).resolve().suffix.lower() != ".pptx":
            raise ContractError("The delivered template audit has a different source path")
        metadata["template-audit.json"] = audit
        text_sources.append((Path(template_binding["audit_path"]).resolve(), outdir / "template-audit.json"))
        mappings[str(Path(template_binding["audit_path"]).resolve())] = str(outdir / "template-audit.json")
    # Validate serialization of all sidecars before any already accepted output is replaced.
    json.dumps(metadata, allow_nan=False, ensure_ascii=False)

    checkpoints = [outdir / name for name in ["result.json", "render-report.json", "delivery-manifest.json", *metadata]]
    checkpoints.extend(targets.values())
    if source_result == outdir / "result.json" or source_result == outdir / "delivery-manifest.json":
        raise ContractError("Preserve the original work result; delivery must reference a separate result file")
    if any(source == destination for source, destination in text_sources):
        raise ContractError("Use a separate delivery directory; original sidecars, registry and visual review are protected history")
    if outdir.exists() and not outdir.is_dir():
        raise ContractError("The delivery output path exists but is not a directory")
    expected_files = set(checkpoints)
    unexpected = {path for path in outdir.rglob("*")
                  if path.is_file() or path.is_symlink()} - expected_files if outdir.exists() else set()
    if unexpected:
        names = sorted(str(path) for path in unexpected)[:20]
        raise ContractError(f"Output contains files outside the verified delivery set; inspect them explicitly, no automatic deletion: {names}")
    for destination in checkpoints:
        if destination.exists() and (destination.is_symlink() or not destination.is_file()):
            raise ContractError(f"Refusing a non-regular delivery target: {destination}")
        if destination.exists() and not args.overwrite_output:
            raise ContractError(f"Existing output requires explicit --overwrite-output after verification: {destination}")
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "previews").mkdir(exist_ok=True)
    for source, destination in targets.items():
        if destination.exists() and file_hash(destination) == file_hash(source):
            continue
        with tempfile.NamedTemporaryFile(prefix=".delivery-", suffix=destination.suffix, dir=destination.parent, delete=False) as handle:
            temporary = Path(handle.name)
        try:
            shutil.copyfile(source, temporary)
            if file_hash(temporary) != file_hash(source):
                raise ContractError("Copied bytes differ from the reviewed source")
            os.replace(temporary, destination)
        finally:
            if temporary.exists():
                temporary.unlink()
    for name, data in metadata.items():
        _atomic_json(outdir / name, data)
    for name in ("editable_source", "editable_file", "export_artifact", "artifacts",
                 "render_record", "page_evidence_map", "content_map", "speaker_notes"):
        if name in result:
            # Replace only exact verified artifact paths; preserve every original field's JSON type.
            result[name] = _live_paths(result[name], mappings)
    if isinstance(diagnostics.get("artifacts"), dict):
        diagnostics["artifacts"] = _live_paths(diagnostics["artifacts"], mappings)
    if isinstance(diagnostics.get("template_audit"), dict):
        diagnostics["template_audit"] = _live_paths(diagnostics["template_audit"], mappings)
    reviewed_copy = _live_paths(render, mappings)
    reviewed_copy.update({"review_source_deck": str(deck), "review_source_pdf": str(pdf),
                          "original_visual_review_record": str(visual_path),
                          "original_preview_paths": [str(source) for source, _ in preview_pairs],
                          "delivery_paths_copied_byte_identically_not_re_rendered": str(outdir)})
    _atomic_json(outdir / "render-report.json", reviewed_copy)
    _atomic_json(outdir / "result.json", result)
    listed = [outdir / "result.json", outdir / "render-report.json", *targets.values()]
    listed.extend(outdir / name for name in metadata)
    manifest = {"schema": "evidence-preserving-delivery-manifest/v1", "case_id": case["case_id"],
                "status_preserved_from_verified_workflow": result["status"],
                "files": [{"path": str(path), "sha256": file_hash(path)} for path in listed],
                "all_copied_binary_bytes_hash_verified": True,
                "original_render_and_observation_paths_retained": True,
                "scope": "Hash delivery verification is not a scientific-quality judgment or a platform score"}
    _atomic_json(outdir / "delivery-manifest.json", manifest)
    return {"output_dir": str(outdir), "status": result["status"], "presentation_sha256": deck_sha,
            "pdf_sha256": file_hash(pdf), "preview_count": len(preview_pairs),
            "original_result": str(source_result)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True); parser.add_argument("--result", required=True)
    parser.add_argument("--deck", required=True); parser.add_argument("--reviewed-render-report", required=True)
    parser.add_argument("--input-root", default="/input"); parser.add_argument("--output-dir", default="/app/output")
    parser.add_argument("--overwrite-output", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(deliver(args), ensure_ascii=False))
    except (ContractError, OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f"error: {type(error).__name__}: {error}")


if __name__ == "__main__":
    main()
