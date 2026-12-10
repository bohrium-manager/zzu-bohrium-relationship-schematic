#!/usr/bin/env python3
"""Synthetic-only end-to-end proof for the guarded native PPTX workflow.

The test creates every fixture below a newly created ``--work`` directory.  It
never writes to a platform input directory, never fetches a hyperlink, never
claims agent visual review, and never modifies the implementation modules.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.metadata
import json
import os
import posixpath
import shutil
import subprocess
import sys
import time
import traceback
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from common import ContractError, check_evidence, file_hash, get_diagnostics, normalize_sources, read_json, write_json
from native_parts import snapshot_presentation
from native_versions import checkpoint

CASE_ID = "SYN-NATIVE-EDIT"
TEXT_QUOTE = "SYNTHETIC locator sentence for native-copy integration testing only."
PDF_QUOTE = "SYNTHETIC PDF literal quote."
ORIGINAL_CHART_TITLE = "SYNTHETIC NATIVE CHART - ORIGINAL"
EDITED_CHART_TITLE = "SYNTHETIC NATIVE CHART - TEXT EDITED"
TITLE_SHAPE_NAME = "SYNTHETIC Source Two Title"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
DML_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"


class IntegrationFailure(RuntimeError):
    """An observed integration result did not satisfy its explicit check."""


def sha_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def require(checks: list[dict[str, Any]], name: str, condition: bool, observed: Any) -> None:
    checks.append({"name": name, "passed": bool(condition), "observed": observed})
    if not condition:
        raise IntegrationFailure(f"{name}: observed={observed!r}")


def run_cli(
    logs: list[dict[str, Any]],
    script: str,
    arguments: list[str],
    *,
    expected_exit: int | None = 0,
    timeout: int = 600,
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-B", str(SCRIPT_DIR / script), *arguments]
    environment = os.environ.copy()
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    done = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False, env=environment)
    logs.append({
        "script": script,
        "command": command,
        "actual_exit_code": done.returncode,
        "stdout": done.stdout,
        "stderr": done.stderr,
    })
    if expected_exit is not None and done.returncode != expected_exit:
        raise IntegrationFailure(
            f"{script} actual exit {done.returncode}, expected {expected_exit}; "
            f"stdout={done.stdout!r}; stderr={done.stderr!r}"
        )
    return done


def write_value(path: Path, value: Any) -> None:
    write_json(path, value)


def make_text_pdf(path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure = plt.figure(figsize=(8.5, 3.0))
    figure.text(0.08, 0.72, PDF_QUOTE, fontsize=20)
    figure.text(0.08, 0.46, "SYNTHETIC synthetic value 1.25; no research interpretation.", fontsize=13)
    figure.text(0.08, 0.25, "SYNTHETIC ONLY - generated integration fixture", fontsize=12)
    figure.savefig(path, format="pdf", bbox_inches="tight")
    plt.close(figure)


def make_png(path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    figure, axis = plt.subplots(figsize=(4.0, 2.6), dpi=120)
    axis.bar(["SYNTHETIC A", "SYNTHETIC B"], [1.25, 2.5], color=["#4472C4", "#ED7D31"])
    axis.set_title("SYNTHETIC ONLY")
    axis.set_ylabel("synthetic units")
    figure.tight_layout()
    figure.savefig(path, format="png")
    plt.close(figure)


def put_single_run(shape: Any, text: str) -> Any:
    frame = shape.text_frame
    frame.clear()
    run = frame.paragraphs[0].add_run()
    run.text = text
    return run


def add_textbox(slide: Any, name: str, text: str, box: tuple[float, float, float, float]) -> Any:
    from pptx.util import Inches

    shape = slide.shapes.add_textbox(*(Inches(value) for value in box))
    shape.name = name
    put_single_run(shape, text)
    return shape


def create_source_deck(path: Path, image_path: Path) -> None:
    from pptx.chart.data import ChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.opc.constants import RELATIONSHIP_TYPE as RT
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    prs.slide_width = Inches(13.333333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]
    first = prs.slides.add_slide(blank)
    second = prs.slides.add_slide(blank)

    add_textbox(first, "SYNTHETIC Source One Title", "SYNTHETIC NATIVE SOURCE PAGE", (0.7, 0.45, 11.9, 0.8))
    internal = add_textbox(first, "SYNTHETIC Internal Link", "Open the SYNTHETIC native chart page", (0.85, 1.7, 6.2, 0.6))
    internal_run = internal.text_frame.paragraphs[0].runs[0]
    internal_rid = first.part.relate_to(second.part, RT.SLIDE)
    internal_hlink = internal_run._r.get_or_add_rPr().get_or_add_hlinkClick()
    internal_hlink.rId = internal_rid
    internal_hlink.set("action", "ppaction://hlinksldjump")
    external = add_textbox(first, "SYNTHETIC External Link", "Literal external example; never fetched", (0.85, 2.55, 6.2, 0.6))
    external.text_frame.paragraphs[0].runs[0].hyperlink.address = "https://example.invalid/SYNTHETIC"
    first.notes_slide.notes_text_frame.text = "SYNTHETIC source page one original narration."

    add_textbox(second, TITLE_SHAPE_NAME, ORIGINAL_CHART_TITLE, (0.7, 0.4, 11.9, 0.8))
    add_textbox(second, "SYNTHETIC Source Two Body", "SYNTHETIC chart and image are native-copy fixtures.", (0.7, 1.25, 11.9, 0.45))
    chart_data = ChartData()
    chart_data.categories = ["SYNTHETIC A", "SYNTHETIC B"]
    chart_data.add_series("SYNTHETIC only", (1.25, 2.5))
    frame = second.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED,
        Inches(0.75), Inches(1.9), Inches(6.0), Inches(4.65), chart_data,
    )
    frame.name = "SYNTHETIC Only Native Chart"
    frame.chart.has_legend = False
    picture = second.shapes.add_picture(str(image_path), Inches(7.15), Inches(2.0), Inches(5.35), Inches(3.8))
    picture.name = "SYNTHETIC Generated PNG"
    second.notes_slide.notes_text_frame.text = "SYNTHETIC source page two original narration."
    path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(path)


def create_template(path: Path) -> None:
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    prs.slide_width = Inches(13.333333)
    prs.slide_height = Inches(7.5)
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    slide.shapes.title.text = "SYNTHETIC TEMPLATE COVER"
    for placeholder in slide.placeholders:
        if placeholder != slide.shapes.title and getattr(placeholder, "has_text_frame", False):
            placeholder.text = "SYNTHETIC template-owned placeholder"
            break
    slide.notes_slide.notes_text_frame.text = "SYNTHETIC template original notes."
    path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(path)


def rels_owner(name: str) -> str:
    if name == "_rels/.rels":
        return ""
    prefix, leaf = name.rsplit("/_rels/", 1)
    return f"{prefix}/{leaf[:-5]}"


def rewrite_zip(path: Path, rename: dict[str, str], font_family: str | None = None) -> None:
    """Rewrite fixture OPC relationships and/or theme fonts, preserving every part."""
    with zipfile.ZipFile(path) as archive:
        entries = [(copy.copy(info), archive.read(info.filename)) for info in archive.infolist() if not info.is_dir()]
    old_slide_part = "ppt/slides/slide2.xml"
    new_slide_part = "ppt/slides/slide9.xml"
    output: list[tuple[Any, bytes]] = []
    for info, data in entries:
        old_name = info.filename
        new_name = rename.get(old_name, old_name)
        if old_name == "[Content_Types].xml":
            root = etree.fromstring(data)
            for node in root.findall(f"{{{CT_NS}}}Override"):
                part = node.get("PartName", "").removeprefix("/")
                if part in rename:
                    node.set("PartName", "/" + rename[part])
            data = etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
        elif old_name.endswith(".rels"):
            root = etree.fromstring(data)
            owner = rels_owner(old_name)
            new_owner = rename.get(owner, owner)
            for relation in root.findall(f"{{{REL_NS}}}Relationship"):
                if relation.get("TargetMode", "Internal") == "External":
                    continue
                target = relation.get("Target", "")
                if not target or "\\" in target:
                    continue
                resolved = posixpath.normpath(
                    target.lstrip("/") if target.startswith("/")
                    else posixpath.join(posixpath.dirname(owner), target)
                )
                mapped = rename.get(resolved, resolved)
                if mapped != resolved:
                    relation.set("Target", posixpath.relpath(mapped, posixpath.dirname(new_owner) or "."))
            data = etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
        elif font_family and old_name.startswith("ppt/theme/") and old_name.endswith(".xml"):
            root = etree.fromstring(data)
            for node in root.findall(f".//{{{DML_NS}}}majorFont/{{{DML_NS}}}latin"):
                node.set("typeface", font_family)
            for node in root.findall(f".//{{{DML_NS}}}minorFont/{{{DML_NS}}}latin"):
                node.set("typeface", font_family)
            for node in root.findall(f".//{{{DML_NS}}}majorFont/{{{DML_NS}}}ea"):
                node.set("typeface", font_family)
            for node in root.findall(f".//{{{DML_NS}}}minorFont/{{{DML_NS}}}ea"):
                node.set("typeface", font_family)
            data = etree.tostring(root, encoding="UTF-8", xml_declaration=True, standalone=True)
        if old_slide_part == old_name:
            assert new_name == new_slide_part
        info.filename = new_name
        output.append((info, data))
    temporary = path.with_name(path.name + ".rewriting")
    with zipfile.ZipFile(temporary, "w") as archive:
        for info, data in output:
            archive.writestr(info, data)
    with zipfile.ZipFile(temporary) as archive:
        if archive.testzip() is not None:
            raise IntegrationFailure("Fixture ZIP CRC check failed")
    os.replace(temporary, path)


def move_second_source_part(path: Path) -> None:
    rewrite_zip(path, {
        "ppt/slides/slide2.xml": "ppt/slides/slide9.xml",
        "ppt/slides/_rels/slide2.xml.rels": "ppt/slides/_rels/slide9.xml.rels",
    })


def available_font() -> str:
    done = subprocess.run(
        ["fc-match", "-f", "%{family}\\n", "Noto Sans CJK SC"],
        capture_output=True, text=True, timeout=60, check=False,
    )
    if done.returncode or not done.stdout.strip():
        raise IntegrationFailure(f"fc-match failed: rc={done.returncode}, stderr={done.stderr!r}")
    return done.stdout.strip().splitlines()[0].split(",")[0].strip()


def text_evidence(source_text: str) -> dict[str, Any]:
    start = source_text.index(TEXT_QUOTE)
    return {
        "source_id": "data/source.txt",
        "locator_kind": "text_span",
        "start": start,
        "end": start + len(TEXT_QUOTE),
        "quote": TEXT_QUOTE,
        "display": "SYNTHETIC source.txt literal span",
    }


def pdf_evidence() -> dict[str, Any]:
    return {
        "source_id": "data/source.pdf",
        "locator_kind": "pdf_page",
        "page": 1,
        "quote": PDF_QUOTE,
        "display": "SYNTHETIC source.pdf page 1 literal quote",
    }


def csv_evidence() -> dict[str, Any]:
    return {
        "source_id": "data/measurements.csv",
        "locator_kind": "data_row",
        "source_row": 2,
        "column": "synthetic_value",
        "quote": "1.25",
        "display": "SYNTHETIC measurements.csv row 2",
    }


def tool_versions() -> dict[str, Any]:
    packages = {}
    for name in ("python-pptx", "XlsxWriter", "matplotlib", "lxml", "Pillow", "openpyxl"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    commands = {}
    for name, arguments in (
        ("libreoffice", ["--version"]),
        ("pdftoppm", ["-v"]),
        ("pdfinfo", ["-v"]),
        ("pdftotext", ["-v"]),
    ):
        try:
            done = subprocess.run([name, *arguments], capture_output=True, text=True, timeout=45, check=False)
            commands[name] = {
                "path": shutil.which(name),
                "exit_code": done.returncode,
                "version": (done.stdout or done.stderr).strip().splitlines()[0] if (done.stdout or done.stderr).strip() else None,
            }
        except (OSError, subprocess.SubprocessError) as error:
            commands[name] = {"path": shutil.which(name), "error": f"{type(error).__name__}: {error}"}
    return {"python": sys.version, "packages": packages, "commands": commands}


def execute_suite(work: Path, checks: list[dict[str, Any]], logs: list[dict[str, Any]]) -> dict[str, Any]:
    from pptx import Presentation

    input_root = work / "input"
    case_work = work / "case-work"
    data_dir = input_root / "data"
    artifacts_dir = input_root / "artifacts"
    assets_dir = input_root / "assets"
    data_dir.mkdir(parents=True)
    artifacts_dir.mkdir(parents=True)
    assets_dir.mkdir(parents=True)

    output_contract = {
        "case_id": {"type": "string"},
        "status": {"type": "string", "enum": ["partial", "complete"]},
        "editable_source": {"type": "object"},
        "export_artifact": {"type": "object"},
        "content_map": {"type": "array"},
        "compliance_checks": {"type": "array"},
        "exceptions": {"type": "array"},
        "synthetic_metadata": {"type": "object"},
    }
    case = {
        "case_id": CASE_ID,
        "output_contract": output_contract,
        "synthetic_only": True,
    }
    source_text = (
        "SYNTHETIC text source.\n"
        + TEXT_QUOTE
        + "\nNo scientific meaning is inferred from labels.\n"
    )
    (input_root / "case.json").write_text(json.dumps(case, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_value(input_root / "material.json", {
        "demo_kind": "synthetic_native_material_bundle",
        "count": 3,
        "files": ["data/source.txt", "data/source.pdf", "data/measurements.csv"],
        "synthetic_only": True,
    })
    write_value(artifacts_dir / "slide-workorder.json", {
        "demo_kind": "synthetic_native_edit_workorder",
        "count": 3,
        "requested_operations": ["native_adapt", "replace_text", "set_notes"],
        "synthetic_only": True,
    })
    (input_root / "task.md").write_text(
        "# SYNTHETIC ONLY\n\nExercise native adaptation and guarded edits. This is not a scientific task.\n",
        encoding="utf-8",
    )
    (data_dir / "source.txt").write_text(source_text, encoding="utf-8")
    (data_dir / "measurements.csv").write_text(
        "category,synthetic_value\nSYNTHETIC A,1.25\nSYNTHETIC B,2.5\n",
        encoding="utf-8",
    )
    make_text_pdf(data_dir / "source.pdf")
    image_path = assets_dir / "synthetic-plot.png"
    make_png(image_path)
    starting = input_root / "starting-deck.pptx"
    template = input_root / "target-template.pptx"
    create_source_deck(starting, image_path)
    create_template(template)
    original_template_sha = file_hash(template)
    selected_font = available_font()
    rewrite_zip(template, {}, selected_font)
    require(checks, "template theme/style differs from source", file_hash(template) != original_template_sha and file_hash(template) != file_hash(starting), {
        "template_sha256": file_hash(template), "theme_typeface": selected_font,
    })
    debug_dir = work / "debug-fixtures"
    debug_dir.mkdir()
    shutil.copyfile(starting, debug_dir / "starting-before-noncontiguous-rename.pptx")
    move_second_source_part(starting)
    # Both an ordinary application-level reader and the OPC/C14N reader must resolve the renamed graph.
    ordinary_source = Presentation(str(starting))
    source_snapshot = snapshot_presentation(starting)
    require(checks, "two source PPTX roles and noncontiguous real part", len(ordinary_source.slides) == 2 and source_snapshot["slides"][1]["partname"] == "ppt/slides/slide9.xml", {
        "slides": len(ordinary_source.slides),
        "native_ids": [slide["slide_id"] for slide in source_snapshot["slides"]],
        "partnames": [slide["partname"] for slide in source_snapshot["slides"]],
    })
    source_internal = [row for row in source_snapshot["slides"][0]["relations"] if row["type_name"] == "slide"]
    source_external = [row for row in source_snapshot["slides"][0]["relations"] if row["target_mode"] == "External"]
    require(checks, "real text run has internal second-slide and literal external relationships",
            len(source_internal) == 1 and source_internal[0]["target_partname"] == "ppt/slides/slide9.xml"
            and any(row["target"] == "https://example.invalid/SYNTHETIC" for row in source_external),
            {"internal": source_internal, "external": source_external})
    template_snapshot = snapshot_presentation(template)
    require(checks, "template owns one placeholder cover slide", len(template_snapshot["slides"]) == 1 and any(
        shape.get("placeholder") for shape in template_snapshot["slides"][0]["shapes"]
    ), template_snapshot["slides"][0]["partname"])
    dimensions = (ordinary_source.slide_width, ordinary_source.slide_height)
    template_prs = Presentation(str(template))
    require(checks, "source and target sizes match", dimensions == (template_prs.slide_width, template_prs.slide_height), {
        "source": dimensions, "target": (template_prs.slide_width, template_prs.slide_height),
    })
    # Discovery requires case-work to be fresh; retain audits beside it, not inside it.
    audits = work / "audits"
    write_value(audits / "starting.snapshot.json", source_snapshot)
    write_value(audits / "target-template.snapshot.json", template_snapshot)
    write_value(audits / "actual-layouts.json", {
        "source": [layout.name for layout in ordinary_source.slide_layouts],
        "target": [layout.name for layout in template_prs.slide_layouts],
    })

    context_path = case_work / "context.json"
    run_cli(logs, "prepare_case.py", [
        "discover", "--input-dir", str(input_root), "--work", str(case_work),
        "--workorder", str(artifacts_dir / "slide-workorder.json"), "--out", str(context_path),
    ])
    context = read_json(context_path)
    require(checks, "discovery separates original documents and both PPTX roles", context["case_id"] == CASE_ID
            and context["presentation_roles"]["starting_deck"].get("sha256") == file_hash(starting)
            and context["presentation_roles"]["target_template"].get("sha256") == file_hash(template), {
        "case_id": context["case_id"], "roles": context["presentation_roles"],
    })
    candidate_paths = {entry["relative_path"] for entry in context["scientific_file_candidates"]}
    require(checks, "case material and workorder are not scientific sources",
            "material.json" not in candidate_paths and "artifacts/slide-workorder.json" not in candidate_paths
            and "case.json" not in candidate_paths, sorted(candidate_paths))

    source_list = case_work / "source-list.json"
    run_cli(logs, "prepare_case.py", [
        "source-list", "--context", str(context_path),
        "--path", str(data_dir / "source.pdf"), "--path", str(data_dir / "source.txt"),
        "--path", str(data_dir / "measurements.csv"), "--out", str(source_list),
    ])
    # This index is deliberately outside both input/ and case-work/.
    source_index_path = work / "source-index.json"
    run_cli(logs, "source_index.py", [
        "--materials", str(input_root), "--documents", str(source_list), "--out", str(source_index_path),
    ])
    source_index = read_json(source_index_path)
    source_ids = [entry["id"] for entry in source_index["sources"]]
    require(checks, "explicit source allowlist contains exactly three data files", set(source_ids) == {
        "data/source.pdf", "data/source.txt", "data/measurements.csv",
    } and len(source_ids) == 3, source_ids)
    require(checks, "source PDF has a nonempty text layer", all(
        not entry.get("empty_text_pages") for entry in source_index["sources"] if entry["document_type"] == "pdf"
    ), [entry.get("empty_text_pages") for entry in source_index["sources"] if entry["document_type"] == "pdf"])
    normalized_sources = normalize_sources(source_index)
    for evidence in (text_evidence(source_text), pdf_evidence(), csv_evidence()):
        check_evidence([evidence], normalized_sources, "SYNTHETIC preflight literal locator")
    checks.append({"name": "three literal quote locators resolve", "passed": True, "observed": ["text_span", "pdf_page", "data_row"]})

    versions_root = work / "case-versions"
    # native_versions.baseline must create this path itself.
    run_cli(logs, "native_versions.py", [
        "baseline", "--source", str(starting), "--kind", "starting_deck",
        "--versions-root", str(versions_root), "--out", str(work / "baseline-report.json"),
    ])
    registry_path = versions_root / "versions.json"
    registry = read_json(registry_path)
    baseline_entry = registry["versions"][0]
    require(checks, "baseline lineage uses source UIDs and exact starting bytes",
            registry["head"] == "v000-source" and baseline_entry["deck_sha256"] == file_hash(starting)
            and baseline_entry["lineage_map"] == {"native:256": "starting_deck:256", "native:257": "starting_deck:257"},
            {"head": registry["head"], "lineage": baseline_entry["lineage_map"]})

    # Preserve a focused library-behavior diagnostic before the real adapter runs.
    # Merely accessing Presentation.slides in python-pptx 1.0.2 renumbers slide parts.
    probe = Presentation(str(starting))
    package_before = sorted(str(part.partname).removeprefix("/") for part in probe.part.package.iter_parts()
                            if str(part.partname).startswith("/ppt/slides/slide"))
    proxy_records = [{"native_id": slide.slide_id, "partname": str(slide.part.partname).removeprefix("/")}
                     for slide in probe.slides]
    package_after = sorted(str(part.partname).removeprefix("/") for part in probe.part.package.iter_parts()
                           if str(part.partname).startswith("/ppt/slides/slide"))
    diagnosis_path = work / "python-pptx-noncontiguous-diagnosis.json"
    write_value(diagnosis_path, {
        "synthetic_only": True,
        "opc_snapshot_partnames_before_python_pptx": [row["partname"] for row in source_snapshot["slides"]],
        "python_pptx_package_partnames_before_slides_access": package_before,
        "python_pptx_slide_proxy_records_after_slides_access": proxy_records,
        "python_pptx_package_partnames_after_slides_access": package_after,
        "observed_library_behavior": "Presentation.slides renumbers noncontiguous slide parts in memory; this diagnosis does not modify either deck.",
    })
    checks.append({"name": "python-pptx noncontiguous-part diagnostic recorded", "passed": True,
                   "observed": {"path": str(diagnosis_path), "proxy_records": proxy_records}})

    adapted = versions_root / "adapted-candidate.pptx"
    origins_path = work / "adapt-origins.json"
    adapt_report_path = work / "adapt-report.json"
    run_cli(logs, "native_adapt.py", [
        "--starting", str(starting), "--starting-sha256", file_hash(starting),
        "--template", str(template), "--template-sha256", file_hash(template),
        "--layout", "Title and Content", "--allow-template-slides",
        "--out", str(adapted), "--origins", str(origins_path), "--report", str(adapt_report_path),
    ])
    origins = read_json(origins_path)
    adapt_report = read_json(adapt_report_path)
    verification = adapt_report["verification"]
    require(checks, "full adapt verification passed all native graph checks",
            adapt_report["status"] == "native_opc_graph_adapt_verified"
            and verification["visible_text_and_notes_match_every_slide"]
            and verification["native_shape_inventory_matches_every_slide"]
            and verification["notes_master_and_cyclic_backlinks_verified"]
            and verification["all_officeDocument_relationship_attributes_resolve"]
            and verification["final_slide_count"] == 3,
            {"status": adapt_report["status"], "verification_flags": {
                key: value for key, value in verification.items() if isinstance(value, (bool, int))
            }})
    binary = verification["copied_binary_parts"]
    require(checks, "adapt preserved embedded workbook and PNG bytes", all(row["byte_identical"] for row in binary)
            and any(row["target_part"].endswith(".xlsx") for row in binary)
            and any(row["target_part"].endswith(".png") for row in binary), binary)
    chart_checks = verification["native_charts_and_embedded_workbooks"]
    require(checks, "one native chart retains its embedded workbook relationship", len(chart_checks) == 1
            and chart_checks[0]["workbook_bytes_preserved"] and chart_checks[0]["target_workbook_parts"], chart_checks)
    require(checks, "source native 256/257 became target 257/258",
            origins["source_to_target_native_id"] == {"256": 257, "257": 258}
            and origins["ordered_origins"][0]["source_slide_part"] == "ppt/slides/slide1.xml"
            and origins["ordered_origins"][1]["source_slide_part"] == "ppt/slides/slide9.xml"
            and origins["lineage_map"] == {
                "native:256": "template:256", "native:257": "starting_deck:256", "native:258": "starting_deck:257",
            }, {
                "id_map": origins["source_to_target_native_id"],
                "part_map": origins["source_to_target_part"],
                "lineage": origins["lineage_map"],
            })
    adapted_snapshot = snapshot_presentation(adapted, origins["lineage_map"])
    require(checks, "actual native IDs and part names survive lineage-aware snapshot",
            [slide["slide_id"] for slide in adapted_snapshot["slides"]] == [256, 257, 258]
            and adapted_snapshot["slide_uid_order"] == ["template:256", "starting_deck:256", "starting_deck:257"]
            and all(slide["partname"] in adapted_snapshot["package_parts"] for slide in adapted_snapshot["slides"]),
            [{"id": row["slide_id"], "uid": row["uid"], "part": row["partname"]} for row in adapted_snapshot["slides"]])
    write_value(audits / "adapted.snapshot.json", adapted_snapshot)

    run_cli(logs, "native_versions.py", [
        "checkpoint", "--versions-root", str(versions_root), "--candidate", str(adapted),
        "--reason", "Checkpoint verified native OPC graph adaptation of the SYNTHETIC source into the one-slide template.",
        "--origins-json", str(origins_path), "--report", str(work / "v001-checkpoint.json"),
    ])
    registry = read_json(registry_path)
    require(checks, "adapt checkpoint is v001 head", registry["head"] == "v001-change", registry["head"])
    v001_entry = next(row for row in registry["versions"] if row["id"] == "v001-change")
    v001_deck = Path(v001_entry["deck_path"])
    v001_snapshot = snapshot_presentation(v001_deck, v001_entry["lineage_map"])
    final_prs = Presentation(str(v001_deck))
    target_slide = next(slide for slide in final_prs.slides if slide.slide_id == 258)
    title_shape = next(shape for shape in target_slide.shapes if shape.name == TITLE_SHAPE_NAME)
    require(checks, "target title remains one simple run before replacement",
            title_shape.text == ORIGINAL_CHART_TITLE and len(title_shape.text_frame.paragraphs) == 1
            and len([run for run in title_shape.text_frame.paragraphs[0].runs if run.text]) == 1,
            {"shape_id": title_shape.shape_id, "text": title_shape.text})
    notes_by_id = {slide["slide_id"]: slide["notes"]["body_text"] for slide in v001_snapshot["slides"]}
    note_bodies = {
        256: "SYNTHETIC speaker script cover: describe only this generated template-preservation fixture; no scientific claim is made.",
        257: "SYNTHETIC speaker script linked page: explain native relationship preservation without reading the visible title aloud.",
        258: "SYNTHETIC speaker script chart page: state that copied chart, workbook, and picture bytes are test evidence only.",
    }
    operations: list[dict[str, Any]] = [{
        "op_id": "synthetic-replace-chart-title",
        "kind": "replace_text",
        "target_slide_id": 258,
        "source_ordinal": 3,
        "target_shape_id": title_shape.shape_id,
        "expected_text": title_shape.text,
        "expected_text_sha256": sha_text(title_shape.text),
        "new_text": EDITED_CHART_TITLE,
        "reason": "Exercise an exact guarded text replacement on the second original source page.",
    }]
    for native_id in (256, 257, 258):
        operations.append({
            "op_id": f"synthetic-notes-{native_id}",
            "kind": "set_notes",
            "target_slide_id": native_id,
            "expected_notes": notes_by_id[native_id],
            "mode": "replace",
            "body": note_bodies[native_id],
            "reason": f"Replace page {native_id} notes with unique SYNTHETIC-only narration, not copied slide text.",
        })
    model = {
        "schema": "evidence-preserving-changeset/v1",
        "case_id": CASE_ID,
        "base_deck_sha256": file_hash(v001_deck),
        "lineage_map": v001_entry["lineage_map"],
        "scope": {"slide_ids": [256, 257, 258], "allow_notes": True},
        "constraints": {"slide_count": {"exact": 3}},
        "operations": operations,
    }
    changeset_path = work / "edit-changeset.json"
    write_value(changeset_path, model)
    edited = versions_root / "edited-candidate.pptx"
    edit_origins_path = work / "edit-origins.json"
    edit_report_path = work / "edit-report.json"
    run_cli(logs, "native_edit.py", [
        "--source", str(v001_deck), "--case", str(input_root / "case.json"), "--input-root", str(input_root),
        "--changeset", str(changeset_path), "--sources", str(source_index_path),
        "--out", str(edited), "--origins", str(edit_origins_path), "--report", str(edit_report_path),
    ])
    edit_origins = read_json(edit_origins_path)
    edit_report = read_json(edit_report_path)
    require(checks, "guarded edit changed one title and exactly three notes",
            edit_report["operation_count"] == 4 and edit_report["slide_count"] == 3
            and len(edit_report["diff"]["shape_text_changes"]) == 1
            and len(edit_report["diff"]["notes_changed"]) == 3
            and edit_report["diff"]["shape_text_changes"][0]["after_text"] == EDITED_CHART_TITLE,
            {"operations": edit_report["operation_count"], "diff": edit_report["diff"]["summary"]})
    run_cli(logs, "native_versions.py", [
        "checkpoint", "--versions-root", str(versions_root), "--candidate", str(edited),
        "--reason", "Checkpoint guarded SYNTHETIC title replacement and three verified speaker-note replacements.",
        "--origins-json", str(edit_origins_path), "--report", str(work / "v002-checkpoint.json"),
    ])
    registry = read_json(registry_path)
    require(checks, "edit checkpoint is v002 head", registry["head"] == "v002-change", registry["head"])
    v002_entry = next(row for row in registry["versions"] if row["id"] == "v002-change")
    final_deck = Path(v002_entry["deck_path"])
    accepted_head_sha = file_hash(final_deck)
    final_snapshot = snapshot_presentation(final_deck, v002_entry["lineage_map"])
    write_value(audits / "v002.snapshot.json", final_snapshot)
    before_binary = {name: row["raw_sha256"] for name, row in v001_snapshot["package_parts"].items()
                     if name.endswith((".xlsx", ".png"))}
    after_binary = {name: row["raw_sha256"] for name, row in final_snapshot["package_parts"].items()
                    if name.endswith((".xlsx", ".png"))}
    require(checks, "point edit leaves chart workbook and picture bytes unchanged",
            before_binary == after_binary and edit_report["native_invariants"]["preexisting_present_binary_payloads_preserved"],
            {"before": before_binary, "after": after_binary})
    final_slide_snapshot = next(row for row in final_snapshot["slides"] if row["slide_id"] == 258)
    final_shape_texts = [shape["text"] for shape in final_slide_snapshot["shapes"]]
    require(checks, "chart page image chart and body remain while title changes",
            ORIGINAL_CHART_TITLE not in final_shape_texts and EDITED_CHART_TITLE in final_shape_texts
            and "SYNTHETIC chart and image are native-copy fixtures." in final_shape_texts
            and any(shape["type"] == "graphicFrame" for shape in final_slide_snapshot["shapes"])
            and any(shape["type"] == "pic" for shape in final_slide_snapshot["shapes"]), final_shape_texts)
    copied_first = next(row for row in final_snapshot["slides"] if row["slide_id"] == 257)
    copied_second_part = final_slide_snapshot["partname"]
    slide_links = [row for row in copied_first["relations"] if row["type_name"] == "slide"]
    external_links = [row for row in copied_first["relations"] if row["target_mode"] == "External"]
    require(checks, "internal hyperlink follows renamed copied slide and external target is literal",
            len(slide_links) == 1 and slide_links[0]["target_partname"] == copied_second_part
            and any(row["target"] == "https://example.invalid/SYNTHETIC" for row in external_links),
            {"slide_links": slide_links, "external_links": external_links})

    # Every rejected operation must leave the accepted v002 bytes and registry head untouched.
    rejection_specs = [
        ("wrong_expected_text_sha", "wrong_expected_text_sha", "expected_text_sha256 does not match expected_text"),
        ("stale_base_deck_sha", "stale_base_deck_sha", "Stale or missing base_deck_sha256"),
        ("new_numeric_fact_without_evidence", "new_numeric_fact_without_evidence", "new scientific numeric tokens need source-bound evidence"),
        ("unauthorized_target_slide", "unauthorized_target_slide", "slide is outside the explicit work-order scope"),
    ]
    rejection_results = []
    for name, kind, expected_message in rejection_specs:
        bad_model = copy.deepcopy(model)
        if kind == "wrong_expected_text_sha":
            bad_model["operations"][0]["expected_text_sha256"] = "0" * 64
        elif kind == "stale_base_deck_sha":
            bad_model["base_deck_sha256"] = "0" * 64
        elif kind == "new_numeric_fact_without_evidence":
            title_op = copy.deepcopy(model["operations"][0])
            title_op["new_text"] = "SYNTHETIC unsupported 99"
            title_op.pop("evidence", None)
            bad_model["operations"] = [title_op]
        elif kind == "unauthorized_target_slide":
            bad_model["operations"] = [copy.deepcopy(model["operations"][0])]
            bad_model["scope"]["slide_ids"] = [256, 257]
        bad_path = work / "guards" / f"{name}.json"
        write_value(bad_path, bad_model)
        rejected_out = versions_root / "rejected" / f"{name}.pptx"
        rejected_origins = work / "guards" / f"{name}.origins.json"
        rejected_report = work / "guards" / f"{name}.report.json"
        done = run_cli(logs, "native_edit.py", [
            "--source", str(v001_deck), "--case", str(input_root / "case.json"), "--input-root", str(input_root),
            "--changeset", str(bad_path), "--sources", str(source_index_path),
            "--out", str(rejected_out), "--origins", str(rejected_origins), "--report", str(rejected_report),
        ], expected_exit=None)
        registry_after = read_json(registry_path)
        observed = {
            "name": name,
            "expected_rejection_substring": expected_message,
            "actual_exit_code": done.returncode,
            "actual_stderr": done.stderr.strip(),
            "actual_stdout": done.stdout.strip(),
            "candidate_created": rejected_out.exists(),
            "accepted_head_sha256_after": file_hash(final_deck),
            "registry_head_after": registry_after["head"],
        }
        require(checks, f"guard rejected: {name}", done.returncode == 2 and expected_message in done.stderr
                and not rejected_out.exists() and not rejected_origins.exists() and not rejected_report.exists()
                and file_hash(final_deck) == accepted_head_sha and registry_after["head"] == "v002-change", observed)
        rejection_results.append(observed)

    render_dir = work / "render-v002"
    run_cli(logs, "render_deck.py", ["--deck", str(final_deck), "--outdir", str(render_dir), "--dpi", "96"], timeout=600)
    render_report_path = render_dir / "render_report.json"
    render_report = read_json(render_report_path)
    require(checks, "real LibreOffice PDF and all three Poppler PNGs",
            render_report["presentation_sha256"] == file_hash(final_deck)
            and Path(render_report["pdf_path"]).read_bytes().startswith(b"%PDF-")
            and render_report["page_count"] == 3 and len(render_report["previews"]) == 3
            and all(Path(row["path"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n") for row in render_report["previews"])
            and not render_report["manual_visual_review_confirmed"],
            {"pdf": render_report["pdf_path"], "page_count": render_report["page_count"],
             "pngs": [row["path"] for row in render_report["previews"]],
             "manual_visual_review_confirmed": render_report["manual_visual_review_confirmed"],
             "all_fonts_embedded": render_report["all_reported_fonts_embedded"]})
    require(checks, "render font embedding leaves no extra partial limitation",
            render_report["all_reported_fonts_embedded"], render_report["fonts"])

    roles = {256: "template_cover", 257: "native_linked_source_page", 258: "native_chart_source_page"}
    claims = {
        256: "SYNTHETIC template-owned cover was retained; this fixture makes no scientific claim.",
        257: "SYNTHETIC source text and its slide relationship were copied with native identity lineage.",
        258: "SYNTHETIC native chart, embedded workbook, and PNG survived adaptation and guarded title editing.",
    }
    evidences = {
        256: [text_evidence(source_text)],
        257: [text_evidence(source_text), pdf_evidence()],
        258: [text_evidence(source_text), csv_evidence(), pdf_evidence()],
    }
    change_rows = {
        256: [{"kind": "preserve_and_set_notes", "reason": "Retain template cover and apply only the reviewed SYNTHETIC note replacement."}],
        257: [{"kind": "adapt_and_set_notes", "reason": "Copy complete native source graph and replace only the SYNTHETIC narration."}],
        258: [{"kind": "adapt_text_and_notes", "reason": "Preserve chart/workbook/image/body while changing the exact title and SYNTHETIC narration."}],
    }
    plan = {
        "case_id": CASE_ID,
        "synthetic_only": True,
        "slide_count": {"exact": 3},
        "presentation_time": {"planned_seconds": 36, "synthetic_only": True},
        "slides": [{
            "native_slide_id": native_id,
            "role": roles[native_id],
            "claim": claims[native_id],
            "evidence": evidences[native_id],
            "preexisting_preserved_content": True,
            "planned_seconds": 12,
            "constraints": {"target_seconds": 12},
            "changes": change_rows[native_id],
        } for native_id in [256, 257, 258]],
        "exceptions": [],
    }
    plan_path = work / "final-plan.json"
    write_value(plan_path, plan)
    values_path = work / "contract-values.json"
    write_value(values_path, {"synthetic_metadata": {
        "synthetic_only": True,
        "formal_comparison": False,
        "agent_visual_review": None,
    }})
    result_path = work / "result.json"
    result_dir = work / "result-files"
    run_cli(logs, "workflow_result.py", [
        "--case", str(input_root / "case.json"), "--plan", str(plan_path), "--kind", "adapt",
        "--deck", str(final_deck), "--native-report", str(adapt_report_path),
        "--native-report", str(edit_report_path), "--sources", str(source_index_path),
        "--render", str(render_report_path), "--registry", str(registry_path),
        "--context", str(context_path), "--values", str(values_path),
        "--output-dir", str(result_dir), "--out", str(result_path),
    ])
    result = read_json(result_path)
    diagnostic_limitations = get_diagnostics(result)["limitations"]
    require(checks, "workflow result is partial solely because no agent reviewed PNGs",
            result["status"] == "partial" and result["case_id"] == CASE_ID
            and diagnostic_limitations["hard_validation_failures"] == []
            and diagnostic_limitations["exceptions"] == []
            and diagnostic_limitations["source_or_layout_limits"] == ["No current-version visual-review record supplied"]
            and result["uncertainty"] == ["No current-version visual-review record supplied"]
            and not result["artifacts"]["pdf_and_previews"]["all_current_pngs_reviewed"], {
                "status": result["status"], "uncertainty": result["uncertainty"],
                "hard_validation_failures": diagnostic_limitations["hard_validation_failures"],
            })
    compliance = result["compliance_checks"]
    require(checks, "all workflow hard guard checks computed pass", all(row["status"] == "pass" for row in compliance
            if row["check_id"] != "all_current_previews_reviewed_by_agent")
            and next(row for row in compliance if row["check_id"] == "all_current_previews_reviewed_by_agent")["status"] == "unknown",
            compliance)
    require(checks, "original output contract and every typed field retained",
            result["original_output_contract"] == output_contract
            and all(name in result and result[name] is not None for name in output_contract)
            and not result["unresolved_output_contract_fields"]
            and result["synthetic_metadata"]["synthetic_only"] is True, {
                "contract_fields": list(output_contract),
                "unresolved": result.get("unresolved_output_contract_fields", []),
            })
    require(checks, "result binds exact v002 PPTX PDF and three PNG paths",
            result["artifacts"]["presentation"]["sha256"] == accepted_head_sha
            and result["artifacts"]["presentation"]["version_id"] == "v002-change"
            and result["artifacts"]["pdf_and_previews"]["pdf"]["sha256"] == render_report["pdf_sha256"]
            and len(result["artifacts"]["pdf_and_previews"]["previews"]) == 3,
            result["artifacts"])

    readback = Presentation(str(final_deck))
    notes_readback = {slide.slide_id: slide.notes_slide.notes_text_frame.text for slide in readback.slides}
    title_readback = next(shape.text for slide in readback.slides if slide.slide_id == 258
                          for shape in slide.shapes if shape.name == TITLE_SHAPE_NAME)
    require(checks, "PPTX title and unique notes read back without fabricated visual review",
            title_readback == EDITED_CHART_TITLE and notes_readback == note_bodies
            and len(set(notes_readback.values())) == 3
            and all(body not in "\n".join(shape.text for shape in slide.shapes if getattr(shape, "has_text_frame", False))
                    for slide in readback.slides for body in [notes_readback[slide.slide_id]]), {
                "edited_title": title_readback, "notes": notes_readback,
            })

    restored = versions_root / "recovered-v000-candidate.pptx"
    rollback_report_path = work / "rollback-v000.json"
    run_cli(logs, "native_versions.py", [
        "rollback", "--registry", str(registry_path), "--to-version", "v000-source",
        "--out", str(restored), "--report", str(rollback_report_path),
    ])
    rollback_report = read_json(rollback_report_path)
    registry_after_rollback = read_json(registry_path)
    require(checks, "rollback restored exact original input bytes without moving head",
            restored.read_bytes() == starting.read_bytes() and rollback_report["candidate_sha256"] == file_hash(starting)
            and rollback_report["snapshot_verified_before_restore"] and rollback_report["restored_native_snapshot_verified"]
            and not rollback_report["registry_head_changed"] and not rollback_report["promoted_to_delivery"]
            and registry_after_rollback["head"] == "v002-change", {
                "starting_sha256": file_hash(starting), "restored_sha256": file_hash(restored),
                "head": registry_after_rollback["head"],
            })
    recovery_origins = work / "recovery-origins.json"
    write_value(recovery_origins, {"lineage_map": baseline_entry["lineage_map"], "synthetic_only": True})
    recovery_checkpoint_path = work / "v003-recovery-checkpoint.json"
    # Direct API use proves the normal candidate checkpoint chain accepts the restored candidate.
    recovery = checkpoint(
        versions_root, restored,
        "Checkpoint exact v000 rollback bytes to retain SYNTHETIC recovery history without promotion.",
        recovery_origins, recovery_checkpoint_path,
    )
    final_registry = read_json(registry_path)
    require(checks, "restored bytes continued through normal checkpoint custody",
            recovery["head"] == "v003-change" and final_registry["head"] == "v003-change"
            and recovery["deck_sha256"] == file_hash(starting)
            and len(final_registry["versions"]) == 4 and final_registry["versions"][-1]["parent_version_id"] == "v002-change",
            {"current_head": final_registry["head"], "versions": [row["id"] for row in final_registry["versions"]],
             "restored_checkpoint_sha256": recovery["deck_sha256"]})
    require(checks, "no symlinks or outputs entered public resources and work remains intact",
            not any(path.is_symlink() for path in work.rglob("*")),
            {"work": str(work), "files": sum(1 for path in work.rglob("*") if path.is_file())})

    return {
        "selected_theme_typeface": selected_font,
        "source_native_ids": [slide["slide_id"] for slide in source_snapshot["slides"]],
        "source_partnames": [slide["partname"] for slide in source_snapshot["slides"]],
        "adapted_native_ids": [slide["slide_id"] for slide in adapted_snapshot["slides"]],
        "adapted_partnames": [slide["partname"] for slide in adapted_snapshot["slides"]],
        "result_path": str(result_path),
        "result_version_id": "v002-change",
        "result_deck": str(final_deck),
        "result_deck_sha256": accepted_head_sha,
        "pdf": render_report["pdf_path"],
        "previews": [row["path"] for row in render_report["previews"]],
        "render_report": str(render_report_path),
        "source_index": str(source_index_path),
        "adapt_report": str(adapt_report_path),
        "edit_report": str(edit_report_path),
        "registry": str(registry_path),
        "current_version_head": final_registry["head"],
        "current_head_deck": recovery["deck_path"],
        "rollback_candidate": str(restored),
        "rollback_report": str(rollback_report_path),
        "recovery_checkpoint": str(recovery_checkpoint_path),
        "failure_injections": rejection_results,
        "hard_validation_failures": diagnostic_limitations["hard_validation_failures"],
        "workflow_status": result["status"],
        "workflow_uncertainty": result["uncertainty"],
        "agent_visual_review_performed": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, help="New directory; all synthetic fixtures and outputs are created here")
    args = parser.parse_args()
    supplied = Path(args.work).expanduser()
    if not supplied.is_absolute():
        supplied = (Path.cwd() / supplied).absolute()
    if os.path.lexists(supplied):
        print(f"error: --work must be a new path; refusing existing path: {supplied}", file=sys.stderr)
        return 2
    if supplied.name in {"", ".", ".."} or supplied.parent == supplied:
        print(f"error: unsafe --work path: {supplied}", file=sys.stderr)
        return 2
    try:
        supplied.mkdir(parents=True, exist_ok=False)
    except OSError as error:
        print(f"error: cannot create new --work directory {supplied}: {error}", file=sys.stderr)
        return 2
    work = supplied.resolve(strict=True)
    checks: list[dict[str, Any]] = []
    logs: list[dict[str, Any]] = []
    started = time.time()
    report: dict[str, Any] = {
        "schema": "synthetic-native-self-test/v1",
        "synthetic_only": True,
        "formal_comparison": False,
        "platform_score": None,
        "work_root": str(work),
        "entrypoint": str(Path(__file__).resolve()),
        "started_unix": started,
        "checks": checks,
        "agent_visual_review_performed": False,
        "scientific_content_claimed": False,
    }
    exit_code = 0
    try:
        report["tool_versions"] = tool_versions()
        report.update(execute_suite(work, checks, logs))
        report["test_status"] = "pass"
        require(checks, "all executed checks passed", all(row["passed"] for row in checks), len(checks))
    except Exception as error:
        exit_code = 1
        report["test_status"] = "fail"
        report["failure"] = {"type": type(error).__name__, "message": str(error), "traceback": traceback.format_exc()}
        traceback.print_exc()
    finally:
        report["finished_unix"] = time.time()
        report["wallclock_seconds"] = round(time.time() - started, 3)
        report["check_count"] = len(checks)
        report["checks_passed"] = sum(1 for row in checks if row["passed"])
        report["actual_command_count"] = len(logs)
        write_value(work / "command-log.json", logs)
        report["command_log"] = str(work / "command-log.json")
        write_value(work / "report.json", report)
    print(json.dumps({
        "test_status": report["test_status"], "report": str(work / "report.json"),
        "checks_passed": report["checks_passed"], "check_count": report["check_count"],
        "failure": report.get("failure", {}).get("message"),
    }, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
