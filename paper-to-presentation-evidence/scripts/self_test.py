#!/usr/bin/env python3
"""Synthetic-only end-to-end tests; no organizer cases, baselines or benchmark scores."""
from __future__ import annotations

import argparse
import copy
import datetime
import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from zipfile import ZipFile

from common import ContractError, file_hash, read_json, read_json as read, write_json
from create_synthetic_materials import create_pdf, create_template, create_workbook
from source_index import make_index

SCRIPTS = Path(__file__).resolve().parent
PYTHON = sys.executable


def prepare(work: Path, examples: Path, full: bool) -> dict:
    if not examples.is_dir():
        raise ContractError("Example source directory is missing")
    work.mkdir(parents=True, exist_ok=True)
    inputs = work / "inputs"
    inputs.mkdir()
    for name in ("sources.txt", "measurements.csv", "case.json"):
        shutil.copyfile(examples / name, inputs / name)
    create_template(inputs / "synthetic_template.pptx")
    create_pdf(inputs / "synthetic_source.pdf")
    create_workbook(inputs / "interface_workbook.xlsx")
    make_index(str(inputs), str(work / "sources.json"))
    commands, records = [], []

    def run(number, args, expect=0, timeout=180) -> dict:
        start = time.perf_counter()
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        for key in ("BOHR_ACCESS_KEY", "BOHR_TOKEN", "PLAYGROUND_TOKEN", "PLAYGROUND_USERNAME", "PLAYGROUND_PASSWORD", "PLAYGROUND_EMAIL"):
            env.pop(key, None)
        result = subprocess.run([PYTHON, *args], cwd=work, env=env, capture_output=True, text=True, timeout=timeout)
        entry = {"command": [str(Path(args[0]).name), *args[1:]], "expected_exit": expect, "exit": result.returncode,
                 "seconds": round(time.perf_counter() - start, 3), "stdout": result.stdout[-3000:], "stderr": result.stderr[-3000:]}
        records.append(entry)
        commands.append({"args": args, "cwd": str(work)})
        if result.returncode != expect:
            raise AssertionError(f"{Path(args[0]).name}: expected exit {expect}, got {result.returncode}: {result.stderr[-1200:]} {result.stdout[-1200:]}")
        if expect == 0 and result.stdout.strip().startswith("{"):
            try:
                return json.loads(result.stdout)
            except json.JSONDecodeError:
                pass
        return entry

    def cli(name, *arguments, **kwargs):
        return run(name, [str(SCRIPTS / name), *arguments], **kwargs)

    def check(evidence_text: str) -> bool:
        for entry in records:
            if entry["exit"] == 0:
                continue
            blob = entry["stdout"] + entry["stderr"]
            if evidence_text in blob:
                return True
        return False

    audit = cli("audit_case.py", "--case", str(inputs / "case.json"), "--materials", str(inputs), "--out", str(work / "case_audit.json"))
    cli("audit_template.py", "--template", str(inputs / "synthetic_template.pptx"), "--out", str(work / "template_audit.json"))
    cli("resolve_evidence.py", "--sources", str(work / "sources.json"), "--model", str(examples / "model.template.json"),
        "--requests", str(examples / "evidence.json"), "--out", str(work / "model.json"))
    model = read(work / "model.json")
    model["presentation"]["source_deck"] = str(inputs / "synthetic_template.pptx")
    model["presentation"]["source_deck_sha256"] = file_hash(inputs / "synthetic_template.pptx")
    cli("source_data.py", "--sources", str(work / "sources.json"), "--request", str(examples / "chart_request.json"), "--out", str(work / "chart_values.json"))
    cli("figure_crop.py", "--sources", str(work / "sources.json"), "--source-id", "synthetic_source.pdf", "--page", "1",
        "--crop", "[0.05,0.18,0.91,0.60]", "--out", str(work / "original_crop.png"), "--dpi", "180")
    for slide in model["slides"]:
        for element in slide.get("elements", []):
            if element.get("kind") == "chart":
                element["chart_data"] = str(work / "chart_values.json")
                element["chart_data_hash"] = file_hash(work / "chart_values.json")
            elif element.get("kind") == "figure":
                provenance = read(work / "original_crop.png.provenance.json")
                element["artifact_provenance"] = provenance
                element["artifact_sha256"] = provenance["artifact_sha256"]
                element["file"] = str(work / "original_crop.png")
    write_json(work / "model.json", model)
    out = work / "out"
    out.mkdir()
    cli("make_deck.py", "--model", str(work / "model.json"), "--sources", str(work / "sources.json"),
        "--out", str(out / "presentation.pptx"), "--content-map", str(out / "content_map.json"))
    structure_report = cli("verify_deck.py", "--deck", str(out / "presentation.pptx"), "--model", str(work / "model.json"),
                           "--sources", str(work / "sources.json"), "--content-map", str(out / "content_map.json"), "--out", str(out / "verify_native.json"))
    assert structure_report["status"] == "validated", structure_report
    render = cli("render_deck.py", "--deck", str(out / "presentation.pptx"), "--outdir", str(out / "render"), "--dpi", "144")
    assert render["pages"] == 6 and render["png_previews"] == 6
    visual = cli("verify_deck.py", "--deck", str(out / "presentation.pptx"), "--model", str(work / "model.json"),
                 "--sources", str(work / "sources.json"), "--content-map", str(out / "content_map.json"),
                 "--render-report", str(out / "render" / "render_report.json"), "--out", str(out / "verify_before_visual.json"))
    assert visual["status"] == "technical_pass_pending_review", visual
    tests = [{"test":"native PPTX, evidence, notes, chart/workbook, PDF and six PNG previews", "ok":True, "visual_review_pending_as_required":True}]
    if not full:
        return {"work":str(work), "tests":tests,"execution_records":records,"status":"synthetic_interface_smoke_passed",
                "artifact":{"pptx":str(out / "presentation.pptx"),"content_map":str(out / "content_map.json"),"render_report":str(out / "render" / "render_report.json")}}
    from pptx import Presentation
    from layout import shape_nv
    # Negative science/data contracts: evidence mismatch, stale source hash and missing values.
    bad_model = copy.deepcopy(model)
    bad_model["slides"][0]["elements"][0]["evidence"][0]["quote"] = "Not present in the synthetic source"
    write_json(work / "bad_evidence.json", bad_model)
    cli("make_deck.py", "--model", str(work / "bad_evidence.json"), "--sources", str(work / "sources.json"),
        "--out", str(out / "must_not_claim_pass.pptx"), "--content-map", str(out / "bad_evidence_map.json"), expect=2)
    assert check("quote/source locator")
    source = inputs / "sources.txt"
    original = source.read_bytes()
    source.write_bytes(original + b"\n")
    sources_file = inputs / "sources.txt"
    cli("make_deck.py", "--model", str(work / "model.json"), "--sources", str(work / "sources.json"),
        "--out", str(out / "stale_source.pptx"), "--content-map", str(out / "stale_source.json"), expect=2)
    assert check("Source hash mismatch")
    source.write_bytes(original)
    tests.append({"test":"wrong quotation and stale source hash rejected", "ok":check("Source hash mismatch") or any("Source hash mismatch" in r["stdout"]+r["stderr"] for r in records)})
    assert tests[-1]["ok"]
    lines = (inputs / "measurements.csv").read_text().splitlines()
    fields = lines[1].split(","); fields[1] = ""; lines[1] = ",".join(fields)
    (inputs / "measurements.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    make_index(str(inputs), str(work / "missing_sources.json"))
    cli("source_data.py", "--sources", str(work / "missing_sources.json"), "--request", str(examples / "chart_request.json"),
        "--out", str(work / "must_not_impute_zero.json"), expect=2)
    assert check("missing source value")
    lines[1] = "Control,1.0,0.1,synthetic units"
    (inputs / "measurements.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    # The source index is formally consistent again after restoring the original bytes.
    write_json(work / "chart_request.json", read(examples / "chart_request.json"))
    cli("source_data.py", "--sources", str(work / "sources.json"), "--request", str(examples / "chart_request.json"), "--out", str(work / "chart_values.json"))
    tests.append({"test":"missing values are not zero-filled or statistically inferred", "ok":True})
    # Actual cache/notes tampering must be caught, not only invalid input JSON.
    modified = Presentation(str(out / "presentation.pptx"))
    modified.slides[4].notes_slide.notes_text_frame.text = "An unrelated edited note"
    modified.save(out / "tampered_notes.pptx")
    altered_map = read(out / "content_map.json")
    altered_map["presentation"] = "tampered_notes.pptx"
    write_json(out / "tampered_notes_map.json", altered_map)
    cli("verify_deck.py", "--deck", str(out / "tampered_notes.pptx"), "--model", str(work / "model.json"),
        "--sources", str(work / "sources.json"), "--content-map", str(out / "tampered_notes_map.json"), "--out", str(out / "tampered_notes_check.json"), expect=3)
    tampered_report = read(out / "tampered_notes_check.json")
    assert any("speaker notes" in failure for failure in tampered_report["failures"])
    modified = Presentation(str(out / "presentation.pptx"))
    for slide in modified.slides:
        for shape in slide.shapes:
            if getattr(shape, "has_chart", False):
                points = shape.chart.series[0]._element.xpath("./c:val/c:numRef/c:numCache/c:pt")
                points[0].find("{http://schemas.openxmlformats.org/drawingml/2006/chart}v").text = "999"
    modified.save(out / "tampered_chart.pptx")
    altered_map = read(out / "content_map.json")
    altered_map["presentation"] = "tampered_chart.pptx"
    write_json(out / "tampered_chart_map.json", altered_map)
    cli("verify_deck.py", "--deck", str(out / "tampered_chart.pptx"), "--model", str(work / "model.json"),
        "--sources", str(work / "sources.json"), "--content-map", str(out / "tampered_chart_map.json"), "--out", str(out / "tampered_chart_check.json"), expect=3)
    assert any("native chart cache" in fail for fail in read(out / "tampered_chart_check.json")["failures"])
    tests.append({"test":"actual note loss and chart cache tampering rejected", "ok":True})
    # Long text must fail rather than silently shrink or truncate.
    long_model = copy.deepcopy(model); long_model["slides"][0]["elements"][0]["text"] *= 100
    write_json(work / "overflow.json", long_model)
    cli("make_deck.py", "--model", str(work / "overflow.json"), "--sources", str(work / "sources.json"),
        "--out", str(out / "overflow.pptx"), "--content-map", str(out / "overflow.json"), expect=2)
    assert check("not truncated")
    tests.append({"test":"text overflow is explicit, with no silent tiny-font fitting", "ok":True})
    # Replacing an actual PNG after rendering must invalidate that preview even
    # when the PPTX, notes and native chart are otherwise unchanged.
    render_record = read(out / "render/render_report.json")
    corrupted = out / "stale_preview/page1_replaced.png"
    corrupted.parent.mkdir()
    source_second = render_record["previews"][1]["path"]
    shutil.copyfile(source_second, corrupted)
    assert file_hash(corrupted) != render_record["previews"][0]["sha256"]
    render_record["previews"][0]["path"] = str(corrupted)
    write_json(out / "stale_preview/render_record_with_replaced_png.json", render_record)
    cli("verify_deck.py", "--deck", str(out / "presentation.pptx"), "--model", str(work / "model.json"),
        "--sources", str(work / "sources.json"), "--content-map", str(out / "content_map.json"),
        "--render-report", str(out / "stale_preview/render_record_with_replaced_png.json"), "--out", str(out / "stale_preview/check.json"), expect=3)
    assert any("Preview was replaced" in item for item in read(out / "stale_preview/check.json")["failures"])
    tests.append({"test":"replaced preview bytes are detected rather than accepted as a current real preview", "ok":True})
    # Exercise a real XLSX with explicit physical row/header selection. Formula B6
    # deliberately has no cached value; the converter must not evaluate it to 7.
    sheet_source = next(source for source in read_json(work / "sources.json")["sources"] if source["id"] == "interface_workbook.xlsx")
    workbook_rows = {row["row_number"]: row for row in sheet_source["worksheets"][0]["rows"]}
    header_cells = workbook_rows[2]["cells"]
    workbook_request = {"source_id":"interface_workbook.xlsx", "worksheet":"InterfaceOnly", "header_row":2,
                        "source_rows":[3,4], "type":"bar", "category_column":header_cells["A"], "unit_y":str(workbook_rows[3]["cells"]["D"]),
                        "series":[{"name":"Workbook outcome", "column":header_cells["B"], "unit_column":header_cells["D"],
                                   "error_column":header_cells["C"], "error_meaning":"literal synthetic spread", "error_unit":"synthetic units"}]}
    write_json(work / "workbook_chart_request.json", workbook_request)
    cli("source_data.py", "--sources", str(work / "sources.json"), "--request", str(work / "workbook_chart_request.json"), "--out", str(work / "workbook_chart.json"))
    workbook_chart = read(work / "workbook_chart.json")
    assert workbook_chart["source_rows"] == [3, 4]
    assert [item["cell_map"]["cell"] for item in workbook_chart["series"][0]["values"]] == ["B3", "B4"]
    assert all(item["cell_map"]["worksheet"] == "InterfaceOnly" for item in workbook_chart["series"][0]["values"])
    def cell_evidence(address):
        column = address[0]
        value = workbook_rows[int(address[1:])]["cells"][column]
        return {"source_id":"interface_workbook.xlsx", "locator_kind":"worksheet_cell", "worksheet":"InterfaceOnly",
                "cell":address, "quote":str(value), "display":"InterfaceOnly!" + address}
    workbook_model = {"schema":"academic-presentation/v1", "case_id":model["case_id"], "operation":"compose",
        "presentation":{**model["presentation"], "expected_slide_count":1, "max_slide_count":1},
        "slides":[{"id":"workbook-native", "title":"Workbook native chart", "title_kind":"navigation", "layout":"Title Only",
                   "elements":[{"id":"workbook-chart", "kind":"chart", "chart_data":str(work / "workbook_chart.json"),
                                "chart_data_hash":file_hash(work / "workbook_chart.json"), "evidence":[cell_evidence("B3"), cell_evidence("B4"), cell_evidence("C3"), cell_evidence("C4")],
                                "box":[.07,.24,.86,.57], "data_labels":True}],
                   "notes":{"body":"这页从例子工作表的物理行3和4读取数值，不把没有缓存结果的公式单元格自行计算成结果。该页面仍只测试原生图表、单元格映射和渲染。",
                            "evidence":[cell_evidence("B3"), cell_evidence("B4")]}}]}
    write_json(work / "workbook_model.json", workbook_model)
    cli("make_deck.py", "--model", str(work / "workbook_model.json"), "--sources", str(work / "sources.json"),
        "--out", str(out / "workbook_native.pptx"), "--content-map", str(out / "workbook_map.json"))
    cli("verify_deck.py", "--deck", str(out / "workbook_native.pptx"), "--model", str(work / "workbook_model.json"),
        "--sources", str(work / "sources.json"), "--content-map", str(out / "workbook_map.json"),
        "--out", str(out / "workbook_verify_native.json"))
    failing_request = dict(workbook_request, source_rows=[3,4,6])
    write_json(work / "workbook_uncached.json", failing_request)
    cli("source_data.py", "--sources", str(work / "sources.json"), "--request", str(work / "workbook_uncached.json"),
        "--out", str(work / "must_not_evaluate_formula.json"), expect=2)
    assert check("formula cached result is missing")
    cli("render_deck.py", "--deck", str(out / "workbook_native.pptx"), "--outdir", str(out / "workbook_render"), "--dpi", "144")
    cli("verify_deck.py", "--deck", str(out / "workbook_native.pptx"), "--model", str(work / "workbook_model.json"),
        "--sources", str(work / "sources.json"), "--content-map", str(out / "workbook_map.json"),
        "--render-report", str(out / "workbook_render/render_report.json"), "--out", str(out / "workbook_verify_pending.json"))
    tests.append({"test":"real XLSX row/cell mapped into an editable chart and exported; formula without cached result rejected", "ok":True})
    # Patch one native text object in the produced deck, preserving every untouched slide and XML media/master part.
    prs = Presentation(str(out / "presentation.pptx"))
    body_id = None
    for shape in prs.slides[0].shapes:
        desc = shape_nv(shape).get("descr", "")
        if desc.startswith("{"):
            try:
                attachment = json.loads(desc)
                if attachment.get("element_id") == "scope":
                    body_id = shape.shape_id
            except json.JSONDecodeError:
                pass
    if not isinstance(body_id, int):
        raise AssertionError("Cannot locate the actual native patch target")
    refs = read(examples / "evidence.json")
    from resolve_evidence import matching_spans
    source_text = next(source["text"] for source in read_json(work / "sources.json")["sources"] if source["id"] == "sources.txt")
    ev = refs["edit_rule"]
    start, end = matching_spans(source_text, ev["quote"])[0]
    evidence = [{"source_id":"sources.txt","locator_kind":"text_span","start":start,"end":end,"quote":ev["quote"],"display":"sources.txt:edit rule"}]
    patch_model = {"schema":"academic-presentation/v1","case_id":model["case_id"],"operation":"patch",
        "presentation":{**model["presentation"],"source_deck":str(out / "presentation.pptx"),"source_deck_sha256":file_hash(out / "presentation.pptx")},
        "slides":[{"id":"patched-opening","source_ordinal":1,"mode":"edit",
                   "elements":[{"id":"patched-body","kind":"text","target_shape_id":body_id,"text":"只修改得到授权的目标形状，不删除同页其他对象。","evidence":evidence}],
                   "notes":{"body":"这一版只修改指定形状，并保留未指定页面。这是现有演示稿编辑测试，不是重新生成整张封面。","evidence":evidence}}]}
    write_json(work / "patch_model.json", patch_model)
    cli("edit_deck.py", "--model", str(work / "patch_model.json"), "--sources", str(work / "sources.json"),
        "--out", str(out / "patched.pptx"), "--content-map", str(out / "patched_map.json"))
    with ZipFile(out / "presentation.pptx") as before, ZipFile(out / "patched.pptx") as after:
        for index in range(2, 7):
            member = f"ppt/slides/slide{index}.xml"
            assert before.read(member) == after.read(member), f"Untargeted slide changed: {member}"
    cli("render_deck.py", "--deck", str(out / "patched.pptx"), "--outdir", str(out / "patched_render"), "--dpi", "144")
    cli("verify_deck.py", "--deck", str(out / "patched.pptx"), "--model", str(work / "patch_model.json"),
        "--sources", str(work / "sources.json"), "--content-map", str(out / "patched_map.json"),
        "--render-report", str(out / "patched_render" / "render_report.json"), "--out", str(out / "patched_verify.json"))
    tests.append({"test":"one authorized native patch preserves untouched slide bytes and exports a new real preview", "ok":True})
    preservation_model = json.loads(json.dumps(patch_model))
    preservation_model["slides"][0]["notes"] = {"mode":"preserve", "body":"preserve 与新正文冲突，不允许静默丢弃", "evidence":patch_model["slides"][0]["notes"]["evidence"]}
    write_json(work / "preserve_conflict_model.json", preservation_model)
    cli("edit_deck.py", "--model", str(work / "preserve_conflict_model.json"), "--sources", str(work / "sources.json"),
        "--out", str(out / "must_not_ignore_notes.pptx"), "--content-map", str(out / "must_not_ignore_notes.json"), expect=2)
    assert check("notes.mode=preserve")
    starting_hash = file_hash(out / "presentation.pptx")
    cli("edit_deck.py", "--model", str(work / "patch_model.json"), "--sources", str(work / "sources.json"),
        "--out", str(out / "presentation.pptx"), "--content-map", str(out / "must_not_overwrite.json"), expect=2)
    assert check("read-only") and file_hash(out / "presentation.pptx") == starting_hash
    tests.append({"test":"notes preserve conflicts block discarded body; same-path overwrite is refused", "ok":True})
    artifact = {"pptx":str(out / "presentation.pptx"),"content_map":str(out / "content_map.json"),"render_report":str(out / "render" / "render_report.json"),
                "patched_pptx":str(out / "patched.pptx"),"patch_report":str(out / "patched_verify.json"),
                "workbook_pptx":str(out / "workbook_native.pptx"), "workbook_render_report":str(out / "workbook_render/render_report.json"),
                "sources":str(work / "sources.json")}
    return {"work":str(work), "tests":tests, "execution_records":records, "status":"all_synthetic_interface_tests_passed", "artifact":artifact}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--examples", default=str(Path(__file__).resolve().parent.parent / "examples" / "minimal"))
    parser.add_argument("--work")
    parser.add_argument("--smoke-only", action="store_true")
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    parent = Path(args.work).expanduser().resolve() if args.work else Path(tempfile.mkdtemp(prefix="editable-presentation-test-"))
    parent.mkdir(parents=True, exist_ok=True)
    temporary = tempfile.mkdtemp(prefix="synthetic-case-", dir=parent)
    root = Path(temporary)
    started = time.perf_counter()
    try:
        report = prepare(root, Path(args.examples).resolve(), not args.smoke_only)
        report["python_pptx_version"] = importlib.metadata.version("python-pptx")
        report["elapsed_seconds"] = round(time.perf_counter() - started, 3)
        report["not_a_challenge_score"] = True
    except Exception as error:
        report = {"work":str(root), "status":"failed", "error_type":type(error).__name__, "error":str(error), "elapsed_seconds":round(time.perf_counter()-started,3)}
        write_json(args.report, report)
        raise
    write_json(args.report, report)
    print(json.dumps({"status":report["status"], "tests":len(report["tests"]), "elapsed_seconds":report["elapsed_seconds"], "work":str(root), "artifacts":report["artifact"], "report":str(Path(args.report).resolve())}, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()
