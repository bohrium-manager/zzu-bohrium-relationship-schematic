#!/usr/bin/env python3
"""Inventory the real PowerPoint masters, layouts, typography and dimensions."""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile, BadZipFile

from common import ContractError, file_hash, write_json


def color_map(theme: bytes) -> dict[str, str]:
    if not theme:
        return {}
    root = ET.fromstring(theme)
    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    scheme = root.find(".//a:clrScheme", ns)
    if scheme is None:
        return {}
    colors = {}
    for child in scheme:
        rgb = child.find("a:srgbClr", ns)
        system = child.find("a:sysClr", ns)
        if rgb is not None and rgb.get("val"):
            colors[child.tag.rsplit("}", 1)[-1]] = "#" + rgb.get("val")
        elif system is not None and system.get("lastClr"):
            colors[child.tag.rsplit("}", 1)[-1]] = "#" + system.get("lastClr")
    return colors


def theme_info(archive: ZipFile, name: str) -> dict:
    if name not in archive.namelist():
        return {"part": name, "colors": {}, "major_font": None, "minor_font": None, "available": False}
    data = archive.read(name)
    root = ET.fromstring(data)
    ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
    major = root.find(".//a:majorFont/a:latin", ns)
    minor = root.find(".//a:minorFont/a:latin", ns)
    return {"part": name, "sha256": hashlib.sha256(data).hexdigest(), "available": True,
            "theme_name": root.get("name"), "colors": color_map(data),
            "major_font": major.get("typeface") if major is not None else None,
            "minor_font": minor.get("typeface") if minor is not None else None}


def font_probe(name: str | None) -> dict | None:
    if not name:
        return None
    completed = subprocess.run(["fc-match", "--format=%{family}|%{file}\n", name], capture_output=True, text=True, timeout=15)
    if completed.returncode:
        return {"requested": name, "probe_status": "failed", "return_code": completed.returncode}
    family, _, file = completed.stdout.strip().partition("|")
    return {"requested": name, "reported_family": family, "file": file,
            "same_named_family": name.casefold() in family.casefold()}


def parse_geometry(shape) -> dict:
    return {"x": shape.left, "y": shape.top, "width": shape.width, "height": shape.height}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--template", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        source = Path(args.template)
        if source.suffix.lower() != ".pptx":
            raise ContractError("The native preservation path expects .pptx. Other formats require explicit conversion and preservation review.")
        try:
            from pptx import Presentation
            prs = Presentation(str(source))
            with ZipFile(source) as archive:
                if archive.testzip() is not None or "[Content_Types].xml" not in archive.namelist():
                    raise ContractError("PPTX package is incomplete or corrupt")
                if any(Path(name).is_absolute() or ".." in Path(name).parts for name in archive.namelist()):
                    raise ContractError("Unsafe PPTX member path")
                theme = theme_info(archive, "ppt/theme/theme1.xml")
                protected = {name: hashlib.sha256(archive.read(name)).hexdigest() for name in archive.namelist()
                             if name.startswith(("ppt/slideMasters/", "ppt/theme/")) and name.endswith(".xml")}
        except (BadZipFile, KeyError, ET.ParseError) as error:
            raise ContractError(f"Invalid PowerPoint package: {source.name}: {error}") from error
        layouts, placeholder_limit_records = [], []
        for number, layout in enumerate(prs.slide_layouts):
            placeholders = [{"shape_id": p.shape_id, "idx": p.placeholder_format.idx, "type": str(p.placeholder_format.type),
                             "name": p.name, "box": parse_geometry(p)} for p in layout.placeholders]
            if not any("TITLE" in p["type"] for p in placeholders):
                placeholder_limit_records.append(f"layout {number} ({layout.name}) lacks a TITLE placeholder")
            layouts.append({"index": number, "name": layout.name, "placeholders": placeholders})
        decks = []
        for index, slide in enumerate(prs.slides, 1):
            decks.append({"ordinal": index, "slide_id": slide.slide_id, "layout_name": slide.slide_layout.name,
                          "speaker_notes": slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else "",
                          "shapes": [{"shape_id": shape.shape_id, "name": shape.name,
                                      "type": str(shape.shape_type), "box": parse_geometry(shape),
                                      "has_text": getattr(shape, "has_text_frame", False),
                                      "text": getattr(shape, "text", "")} for shape in slide.shapes]})
        warnings = [f"theme font {font.get('font')} substitution reported: {font.get('reported_family')}"
                    for font in (theme.get("major_font_probe"), theme.get("minor_font_probe")) if font and not font.get("same_named_family", True)]
        report = {"schema": "academic-presentation-template/v1", "source": str(source.resolve()), "source_sha256": file_hash(source),
                  "core_properties": {"title": prs.core_properties.title, "author": prs.core_properties.author},
                  "dimensions": {"width": prs.slide_width, "height": prs.slide_height},
                  "slide_layouts": layouts, "slide_inventory": decks, "theme": theme,
                  "protected_part_hashes": protected, "placeholder_limit_records": placeholder_limit_records,
                  "limits": ["Embedded media, SmartArt, OLE objects and animations are not rendered into editable primitives by this audit.",
                             "Font matching and geometric bounds do not prove cross-machine fidelity; inspect the real PDF/PNG export.",
                             "Existing text beyond supported plain text runs is not overwritten silently."],
                  "warnings": []}
        theme["major_font_probe"] = font_probe(theme.get("major_font"))
        theme["minor_font_probe"] = font_probe(theme.get("minor_font"))
        report["warnings"] = [f"Theme font substitution: {record}" for probe in (theme["major_font_probe"], theme["minor_font_probe"])
                              if probe and not probe.get("same_named_family", True)
                              for record in [f"{probe['requested']} -> {probe.get('reported_family','unavailable')}"]]
        write_json(args.out, report)
        print(json.dumps({"template_sha256": report["source_sha256"], "slides": len(decks), "layouts": len(layouts), "warnings": report["warnings"]}, ensure_ascii=False))
    except ContractError as error:
        parser.exit(2, f"error: {error}")
    except ImportError as error:
        parser.exit(2, f"error: missing python-pptx. Install requirements.txt first: {error}")

if __name__ == "__main__":
    main()
