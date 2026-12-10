#!/usr/bin/env python3
"""Independently read back native PPTX objects, evidence metadata, charts and rendered output."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import io
import json
import posixpath
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from common import CHART_SCHEMA, ContractError, check_evidence, compact_text, file_hash, normal_text, normalize_sources, read_json, write_json
from layout import note_similarity, plain_notes, shape_nv
from native_parts import snapshot_presentation

REL_NS = {"r": "http://schemas.openxmlformats.org/package/2006/relationships"}


def check_relationships(archive: ZipFile) -> list[str]:
    failures, members = [], set(archive.namelist())
    for name in members:
        if not name.endswith(".rels"):
            continue
        for relationship in ET.fromstring(archive.read(name)).findall("r:Relationship", REL_NS):
            if relationship.get("TargetMode") == "External":
                continue
            target = relationship.get("Target", "")
            if name == "_rels/.rels":
                owner = ""
            else:
                parent = str(Path(name).parent.parent).replace("\\", "/")
                owner = parent + "/" + Path(name).name.removesuffix(".rels")
            resolved = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(posixpath.dirname(owner), target))
            if resolved not in members:
                failures.append(f"{name}: unresolved target {target}")
    return failures


def numbers(nodes) -> list[str]:
    values = [(int(node.get("idx", -1)), node.findtext("{http://schemas.openxmlformats.org/drawingml/2006/chart}v") or "") for node in nodes]
    return [text for _, text in sorted(values)]


def workbook_bytes(archive: ZipFile, partname: str) -> bytes:
    directory, filename = posixpath.split(partname)
    rel_name = f"{directory}/_rels/{filename}.rels"
    rels = ET.fromstring(archive.read(rel_name)).findall("r:Relationship", REL_NS)
    targets = [rel for rel in rels if str(rel.get("Type", "")).endswith("/package") and rel.get("TargetMode") != "External"]
    if len(targets) != 1:
        raise ContractError(f"Native chart {partname} must have exactly one editable embedded workbook")
    target = posixpath.normpath(posixpath.join(directory, targets[0].get("Target", "")))
    if target not in archive.namelist():
        raise ContractError(f"Chart workbook is not present at the actual relationship target: {target}")
    return archive.read(target)


def verify_chart(shape, element, source_index: dict, archive: ZipFile) -> dict:
    data = read_json(element["chart_data"])
    if data.get("schema") != CHART_SCHEMA:
        raise ContractError(f"{element['id']}: unrecognized chart evidence schema")
    if source_index[data["source_id"]]["sha256"] != data["source_sha256"]:
        raise ContractError(f"{element['id']}: raw dataset hash changed")
    from source_data import cell_value, number, selected_records
    original_rows = data.get("source_rows") or sorted({pair["source_row"] for spec in data["series"] for pair in spec["values"]})
    records = {record["source_row"]: record for record in selected_records(source_index[data["source_id"]], original_rows, data)}
    for expected in data["series"]:
        for position, pair in enumerate(expected["values"]):
            source_record = records[pair["source_row"]]
            actual = number(cell_value(source_record, expected["column"]), f"{pair['source_row']} {expected['column']}")
            if actual != pair["value"]:
                raise ContractError(f"{element['id']}: original source number differs at row {pair['source_row']}: {expected['column']}")
            unit_column = expected.get("unit_column")
            if unit_column and str(cell_value(source_record, unit_column)) != data["unit_y"]:
                raise ContractError(f"{element['id']}: original unit differs at row {pair['source_row']}: {unit_column}")
            if expected.get("error"):
                error = number(cell_value(source_record, expected["error"]["source_column"]), f"{pair['source_row']} {expected['error']['source_column']}")
                if error != expected["error"]["magnitudes"][position]:
                    raise ContractError(f"{element['id']}: error magnitude differs at the original selected row")
    # For a non-repeating series the expected error vector is positional; the row
    # mapping above stores original raw and unit-cell access performed by that vector.
    for position, pair in enumerate(data["series"][0]["values"]):
        if data["categories"][position] != str(cell_value(records[pair["source_row"]], data["category_column"])):
            raise ContractError(f"{element['id']}: category differs at the original selected row")
    chart = shape.chart
    if len(chart.series) != len(data["series"]):
        raise ContractError(f"{element['id']}: different number of native and source series")
    states = []
    for expected, series in zip(data["series"], chart.series):
        xml = series._element
        cached = xml.xpath("./c:val/c:numRef/c:numCache/c:pt" if data["type"] != "scatter" else "./c:yVal/c:numRef/c:numCache/c:pt")
        real = [float(value) for value in numbers(cached)]
        source_values = [pair["value"] for pair in expected["values"]]
        if real != source_values:
            raise ContractError(f"{element['id']}: native chart cache differs from validated physical source values")
        if data["type"] == "scatter":
            x_values = [float(value) for value in numbers(xml.xpath("./c:xVal/c:numRef/c:numCache/c:pt"))]
            if x_values != data["x_values"]:
                raise ContractError(f"{element['id']}: native scatter x cache differs from physical source x column")
        if expected.get("error"):
            errors = expected["error"]["magnitudes"]
            for direction in ("plus", "minus"):
                observed = [float(value) for value in numbers(xml.xpath(f"./c:errBars/c:{direction}/c:numLit/c:pt"))]
                if observed != errors:
                    raise ContractError(f"{element['id']}: {direction} error-bar magnitude differs from the source rows")
            if not expected["error"].get("meaning") or expected["error"].get("unit") != data["unit_y"]:
                raise ContractError(f"{element['id']}: error-bar meaning/unit cannot be inferred or omitted")
        states.append({"series": expected["name"], "values": real, "unit_y": data["unit_y"]})
    book = workbook_bytes(archive, str(chart.part.partname).removeprefix("/"))
    try:
        from openpyxl import load_workbook
        workbook = load_workbook(io.BytesIO(book), read_only=True, data_only=False)
        worksheet = workbook.active
        if data["type"] != "scatter":
            for row_index, category in enumerate(data["categories"], 2):
                if str(worksheet.cell(row_index, 1).value) != category:
                    raise ContractError(f"{element['id']}: workbook category differs at row {row_index}")
            for column, expected in enumerate(data["series"], 2):
                for row_index, pair in enumerate(expected["values"], 2):
                    if worksheet.cell(row_index, column).value != pair["value"]:
                        raise ContractError(f"{element['id']}: editable workbook cell differs at {worksheet.cell(row_index, column).coordinate}")
        else:
            # XyChartData emits successive [x, y] column pairs per series; do not assume a bar workbook layout.
            for column, expected in enumerate(data["series"], 1):
                for row_index, x_value in enumerate(data["x_values"], 2):
                    if worksheet.cell(row_index, 2 * column - 1).value != x_value:
                        raise ContractError(f"{element['id']}: scatter workbook x differs at row {row_index}")
                    if worksheet.cell(row_index, 2 * column).value != expected["values"][row_index - 2]["value"]:
                        raise ContractError(f"{element['id']}: scatter workbook y differs at row {row_index}")
    except ImportError as error:
        raise ContractError("openpyxl is required to verify the actual editable workbook; editable XML alone is insufficient") from error
    return {"source_id": data["source_id"], "source_sha256": data["source_sha256"], "series": states,
            "chart_part": str(chart.part.partname), "workbook_verified": True, "floating_point_mapping": "source float parsed as IEEE double; raw source values remain preserved in chart_data/source_index"}


def element_metadata(prs) -> dict[tuple[int, str], dict]:
    result = {}
    for ordinal, slide in enumerate(prs.slides, 1):
        for shape in slide.shapes:
            description = shape_nv(shape).get("descr", "")
            if not description.startswith("{"):
                continue
            try:
                metadata = json.loads(description)
            except json.JSONDecodeError:
                continue
            if metadata.get("schema") == "academic-presentation-element/v1":
                key = (ordinal, metadata.get("element_id"))
                if key in result:
                    raise ContractError(f"Semantic object id repeated on slide {ordinal}: {key[1]}")
                result[key] = {"metadata": metadata, "shape": shape}
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--deck", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--sources", required=True)
    parser.add_argument("--content-map", required=True)
    parser.add_argument("--render-report")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    failures, warnings, chart_checks = [], [], []
    try:
        model, sources = read_json(args.model), normalize_sources(read_json(args.sources))
        deck = Path(args.deck).expanduser().resolve()
        content_map = read_json(args.content_map)
        from pptx import Presentation
        prs = Presentation(str(deck))
        with ZipFile(deck) as archive:
            bad_member = archive.testzip()
            if bad_member or any(Path(name).is_absolute() or ".." in Path(name).parts for name in archive.namelist()):
                failures.append("Invalid ZIP member/path")
            failures.extend(check_relationships(archive))
            original = (model.get("presentation") or {}).get("source_deck")
            source_ordinal_by_id = {}
            if original:
                source_path = Path(original).expanduser().resolve()
                expected_hash = (model.get("presentation") or {}).get("source_deck_sha256")
                try:
                    if file_hash(source_path) != expected_hash:
                        failures.append("Starting deck hash differs from the plan/audit")
                    with ZipFile(source_path) as original_archive:
                        for member in original_archive.namelist():
                            if member.startswith(("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/", "ppt/notesMasters/", "ppt/media/")) and file_hash(source_path) == expected_hash:
                                if member not in archive.namelist() or original_archive.read(member) != archive.read(member):
                                    failures.append(f"Protected source template/media part changed: {member}")
                        if model.get("operation") == "patch":
                            targets = {item.get("source_ordinal") for item in model["slides"] if item.get("mode") == "edit"}
                            original_slides = snapshot_presentation(source_path)["slides"]
                            for ordinal, original_slide in enumerate(original_slides, 1):
                                if ordinal not in targets:
                                    path = original_slide["partname"]
                                    parent, basename = path.rsplit("/", 1)
                                    parts = [path]
                                    rels = f"{parent}/_rels/{basename}.rels"
                                    if rels in original_archive.namelist():
                                        parts.append(rels)
                                    for part in parts:
                                        if part not in archive.namelist() or original_archive.read(part) != archive.read(part):
                                            failures.append(f"Untargeted source slide changed: {part}")
                    # Protected source entries were compared byte-for-byte above.
                except (ValueError, ContractError) as error:
                    failures.append(str(error))
            meta = element_metadata(prs)
            original_count = len(Presentation(str(original)).slides) if original else 0
            pages_from_model = {}
            for numeric, item in enumerate(model["slides"], 1):
                ordinal = item.get("source_ordinal", original_count + numeric) if item.get("mode") == "edit" or model.get("operation") == "patch" else original_count + numeric
                pages_from_model[ordinal] = item
                slide = prs.slides[ordinal - 1]
                if not (item.get("mode") == "edit" and "title" not in item):
                    if slide.shapes.title is None or slide.shapes.title.text != item["title"]:
                        failures.append(f"{item['id']}: title differs on actual slide {ordinal}")
                    title_info = meta.get((ordinal, item["id"] + "__title"))
                    if not title_info:
                        failures.append(f"{item['id']}: title lacks stable semantic metadata")
                    elif item["title_kind"] == "scientific":
                        check_evidence(title_info["metadata"].get("evidence"), sources, item["id"] + " title readback")
                else:
                    mapped = content_map.get("slides", [])[ordinal - 1]
                    retained_title = mapped.get("title")
                    actual_title = slide.shapes.title.text if slide.shapes.title is not None else ""
                    if actual_title != retained_title:
                        failures.append(f"{item['id']}: preserved original title differs from its recorded source title")
                for element in item.get("elements", []):
                    if element.get("kind") in {"text", "flow"}:
                        if element.get("kind") == "text":
                            groups = [(element["id"], element.get("paragraphs", [element]))]
                        else:
                            groups = [(element["id"] + "_" + step["id"], [step]) for step in element["paragraphs"]]
                            if len({identifier for identifier, _ in groups}) != len(groups):
                                failures.append(f"{element['id']}: repeated method-step semantic id")
                        for eid, paragraphs in groups:
                            info = meta.get((ordinal, eid))
                            if not info:
                                failures.append(f"{eid}: missing independent native text object on actual slide {ordinal}")
                                continue
                            if not getattr(info["shape"], "has_text_frame", False):
                                failures.append(f"{eid}: no longer an editable text frame")
                                continue
                            actual_text = [p.text for p in info["shape"].text_frame.paragraphs]
                            if actual_text != [row["text"] for row in paragraphs]:
                                failures.append(f"{eid}: editable text differs from the reviewed model")
                            if info["metadata"].get("kind") != "text":
                                failures.append(f"{eid}: lost semantic text role")
                            for row in paragraphs:
                                check_evidence(row.get("evidence"), sources, eid + " readback")
                                if not any(record.get("text") == row["text"] and record.get("evidence") == row.get("evidence") for record in info["metadata"].get("evidence", [])):
                                    failures.append(f"{eid}: visible text-to-evidence binding differs from the reviewed model")
                    elif element.get("kind") == "figure":
                        info = meta.get((ordinal, element["id"]))
                        if not info or not hasattr(info["shape"], "image"):
                            failures.append(f"{element['id']}: original figure is not an editable native picture shape")
                        elif hashlib.sha256(info["shape"].image.blob).hexdigest() != element["artifact_sha256"]:
                            failures.append(f"{element['id']}: picture bytes differ from the source-bound crop/original")
                    elif element.get("kind") == "chart":
                        info = meta.get((ordinal, element["id"]))
                        if not info or not getattr(info["shape"], "has_chart", False):
                            failures.append(f"{element['id']}: expected a native editable chart, found only a picture or text")
                        else:
                            chart_checks.append(verify_chart(info["shape"], element, sources, archive))
                notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
                mapped = content_map.get("slides", [])[ordinal - 1]
                expected = mapped.get("speaker_notes")
                if not isinstance(expected, str):
                    failures.append(f"{item['id']}: no structured speaker-note expectation in content_map")
                    expected = ""
                if isinstance(item.get("notes"), dict) and plain_notes(item["notes"]) not in expected:
                    failures.append(f"{item['id']}: reviewed explanatory note body is not retained in content_map")
                if notes != expected:
                    failures.append(f"{item['id']}: speaker notes differ from the structured note record or were not persisted")
                if not normal_text(notes):
                    failures.append(f"{item['id']}: actual speaker notes missing")
                else:
                    model_note = plain_notes(item.get("notes"))
                    body = ([item["title"]] if "title" in item else []) + [row["text"] for element in item.get("elements", []) for row in element.get("paragraphs", [element]) if isinstance(row.get("text"), str)]
                    if item.get("notes") is not None and note_similarity(model_note, body):
                        failures.append(f"{item['id']}: notes duplicate the entire visible page")
                for shape in slide.shapes:
                    if None in (shape.left, shape.top, shape.width, shape.height) or shape.width <= 0 or shape.height <= 0:
                        raise ContractError(f"{item['id']}: shape {shape.shape_id} lacks physical dimensions")
                    if shape.left < 0 or shape.top < 0 or shape.left + shape.width > prs.slide_width or shape.top + shape.height > prs.slide_height:
                        warnings.append(f"Shape outside slide at ordinal {ordinal}, id={shape.shape_id}; inspect before completion")
        expected_count = (model.get("presentation") or {}).get("expected_slide_count")
        if expected_count is not None and len(prs.slides) != expected_count:
            failures.append(f"Actual PPTX has {len(prs.slides)} slides, work order requires {expected_count}")
        maximum = (model.get("presentation") or {}).get("max_slide_count")
        if maximum is not None and len(prs.slides) > maximum:
            failures.append("Actual PPTX exceeds slide limit")
        if args.render_report:
            render = read_json(args.render_report)
            if render.get("presentation_sha256") != file_hash(deck):
                failures.append("Stale rendering: PDF/PNG report refers to a different PPTX version")
            if render.get("page_count") != len(prs.slides) or len(render.get("previews", [])) != len(prs.slides):
                failures.append("Actual PDF/PNG count differs from PPTX slide count")
            for index, preview in enumerate(render.get("previews", []), 1):
                path = Path(preview["path"])
                try:
                    if file_hash(path) != preview["sha256"]:
                        failures.append(f"Preview was replaced after its recorded render: page {index}")
                except ContractError as error:
                    failures.append(str(error))
                page_text = render.get("page_text", [])[index - 1] if index <= len(render.get("page_text", [])) else ""
                model_slide = pages_from_model.get(index)
                rendered_title = model_slide.get("title") if model_slide else None
                if rendered_title is None and index <= len(content_map.get("slides", [])):
                    rendered_title = content_map["slides"][index - 1].get("title", "")
                if rendered_title and compact_text(rendered_title) not in compact_text(page_text):
                    failures.append(f"Rendered title is missing or altered on PDF page {index}")
            if not render.get("manual_visual_review_confirmed"):
                warnings.append("Visual review of every rendered preview has not been confirmed; do not mark the complete case final yet")
            if render.get("all_reported_fonts_embedded") is False:
                warnings.append("The export reports one or more fonts without embedding; inspect fallback/readability")
        if content_map.get("presentation") != deck.name:
            failures.append("Content map points to a different presentation filename")
        complete = not failures and not warnings
        report = {"schema": "academic-presentation-validation/v1", "deck_sha256": file_hash(deck), "model_sha256": file_hash(args.model),
                  "python_pptx_version": importlib.metadata.version("python-pptx"),
                  "actual_slide_count": len(prs.slides), "notes_pages_read_back": len(model["slides"]), "native_chart_checks": chart_checks,
                  "template_mode": model.get("operation", "compose"), "failures": failures, "warnings": warnings,
                  "ok": not failures, "ready_for_complete_result": complete,
                  "status": "validated" if complete else "technical_pass_pending_review" if not failures else "failed",
                  "scope": "Package relationships, object editability, source-value consistency, notes and actual render links. Not a certificate of scientific claims, visual quality or future edits."}
        write_json(args.out, report)
        print(json.dumps({"status": report["status"], "slides": len(prs.slides), "native_chart_checks": len(chart_checks), "failures": failures, "warnings": warnings}, ensure_ascii=False))
        if failures:
            raise SystemExit(3)
    except ContractError as error:
        # Once a PPTX was opened, source/value violations are validation results,
        # not a success and not merely an unreadable command invocation.
        if "prs" in locals():
            report = {"schema": "academic-presentation-validation/v1", "deck_sha256": file_hash(deck), "model_sha256": file_hash(args.model),
                      "python_pptx_version": importlib.metadata.version("python-pptx"), "actual_slide_count": len(prs.slides),
                      "native_chart_checks": chart_checks, "template_mode": model.get("operation", "compose"),
                      "failures": failures + [str(error)], "warnings": warnings, "ok": False,
                      "ready_for_complete_result": False, "status": "failed"}
            write_json(args.out, report)
            print(json.dumps({"status": "failed", "failures": failures + [str(error)], "warnings": warnings}, ensure_ascii=False))
            raise SystemExit(3)
        parser.exit(2, f"error: {error}")
    except (ImportError, BadZipFile, ET.ParseError, OSError, KeyError, IndexError, AttributeError) as error:
        parser.exit(2, f"error: {type(error).__name__}: {error}")

if __name__ == "__main__":
    main()
