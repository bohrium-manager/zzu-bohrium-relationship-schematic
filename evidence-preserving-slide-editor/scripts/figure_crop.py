#!/usr/bin/env python3
"""Crop an existing PDF page visual losslessly; never synthesize scientific figure content."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET

from common import ContractError, file_hash, normal_text, normalize_sources, read_json, write_json


def required_text_bbox(source: dict, quote: str) -> dict:
    """Locate one literal word sequence with pdftotext; never infer it from pixels."""
    if source.get("document_type") != "pdf":
        raise ValueError("required PDF text must come from an allowlisted PDF source")
    requested = [normal_text(word) for word in quote.split() if normal_text(word)]
    if not requested:
        raise ValueError("required PDF text is empty")

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    completed = subprocess.run(
        ["pdftotext", "-bbox", "-f", str(source["page"]), "-l", str(source["page"]),
         str(Path(source["file"]).resolve(strict=True)), "-"],
        check=True, capture_output=True, text=True,
    )
    document = ET.fromstring(completed.stdout.encode("utf-8"))
    pages = [node for node in document.iter() if local(node.tag) == "page"]
    if len(pages) != 1:
        raise ValueError("PDF text-bbox export did not yield exactly one selected page")
    page = pages[0]
    width, height = float(page.attrib["width"]), float(page.attrib["height"])
    if not width > 0 or not height > 0:
        raise ValueError("PDF text-bbox page dimensions are invalid")
    words = [{"text": normal_text(node.text or ""),
              "box": [float(node.attrib[name]) for name in ("xMin", "yMin", "xMax", "yMax")]}
             for node in page.iter() if local(node.tag) == "word"]
    matches = [words[index:index + len(requested)] for index in range(len(words) - len(requested) + 1)
               if [word["text"] for word in words[index:index + len(requested)]] == requested]
    if len(matches) != 1:
        raise ValueError(f"Required literal text is not a unique contiguous PDF word sequence on this page: matches={len(matches)}")
    selected = matches[0]
    bounds = [min(word["box"][0] for word in selected), min(word["box"][1] for word in selected),
              max(word["box"][2] for word in selected), max(word["box"][3] for word in selected)]
    normalized = [bounds[0] / width, bounds[1] / height, bounds[2] / width, bounds[3] / height]
    if not (0 <= normalized[0] < normalized[2] <= 1 and 0 <= normalized[1] < normalized[3] <= 1):
        raise ValueError("Required literal PDF text has an invalid text bounding box")
    return {"literal_text": normal_text(quote), "backend": "pdftotext -bbox",
            "page": source["page"], "units": "PDF points", "page_dimensions_points": [width, height],
            "bbox_points": bounds, "bbox_normalized": normalized,
            "word_count": len(selected),
            "scope": "Literal word location only; not OCR, data extraction, semantic entailment, or proof of visual legibility."}


def ensure_text_in_crop(crop: list[float], locator: dict) -> None:
    x, y, width, height = crop
    left, top, right, bottom = locator["bbox_normalized"]
    tolerance = 0.002  # Keep glyph antialiasing inside a boundary nearly touching a word bbox.
    if left < x - tolerance or top < y - tolerance or right > x + width + tolerance or bottom > y + height + tolerance:
        raise ValueError(f"Crop would exclude part of the required literal PDF text: crop={crop}, text_bbox={locator['bbox_normalized']}")
    locator["crop_contains_requested_bbox"] = True
    locator["boundary_tolerance_normalized"] = tolerance


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", required=True)
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--page", type=int, required=True)
    parser.add_argument("--crop", required=True, help="Normalized x,y,width,height relative to the rendered page")
    parser.add_argument("--out", required=True)
    parser.add_argument("--must-include-text", help="Literal PDF words whose true text bounding box must lie inside the selected crop")
    parser.add_argument("--dpi", type=int, default=220)
    args = parser.parse_args()
    try:
        source_index = read_json(args.sources)
        sources = normalize_sources(source_index)
        source = sources.get(args.source_id)
        if source is None or source.get("document_type") != "pdf":
            raise ContractError("The source id must name an actual indexed PDF")
        if not isinstance(args.page, int) or not 1 <= args.page <= len(source.get("pages", [])):
            raise ContractError("Requested PDF page is outside the indexed document")
        crop = json.loads(args.crop)
        if not isinstance(crop, list) or len(crop) != 4 or any(isinstance(x, bool) or not isinstance(x, (int, float)) or not 0 <= x <= 1 for x in crop):
            raise ContractError("crop must be four normalized [x,y,width,height] numbers")
        if crop[2] <= 0 or crop[3] <= 0 or crop[0] + crop[2] > 1 or crop[1] + crop[3] > 1:
            raise ContractError("crop rectangle is empty or goes outside the page")
        required_locator = None
        if args.must_include_text is not None:
            required_locator = required_text_bbox({**source, "file": source["_resolved_path"], "page": args.page}, args.must_include_text)
            ensure_text_in_crop(crop, required_locator)
        if not 50 <= args.dpi <= 600:
            raise ContractError("dpi must be between 50 and 600")
        from PIL import Image
        output = Path(args.out).expanduser().resolve()
        root = Path(source_index.get("root", "")).expanduser().resolve()
        if output.is_relative_to(root):
            raise ContractError("Write crops into /app/work, not over the original material folder")
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="pdf-visual-crop-", dir=output.parent) as temporary:
            prefix = Path(temporary) / "page"
            command = ["pdftoppm", "-f", str(args.page), "-l", str(args.page), "-singlefile", "-r", str(args.dpi), "-png", source["_resolved_path"], str(prefix)]
            result = subprocess.run(command, capture_output=True, text=True, timeout=90)
            rendered = prefix.with_suffix(".png")
            if result.returncode or not rendered.is_file():
                raise ContractError(f"pdftoppm did not render the actual page (exit {result.returncode})")
            with Image.open(rendered) as image:
                width, height = image.size
                left, top = round(crop[0] * width), round(crop[1] * height)
                right, bottom = round((crop[0] + crop[2]) * width), round((crop[1] + crop[3]) * height)
                if right <= left or bottom <= top:
                    raise ContractError("Rendered crop has zero pixels")
                cropped = image.crop((left, top, right, bottom))
                cropped.save(output, dpi=(args.dpi, args.dpi))
        record = {"schema": "academic-presentation-visual-provenance/v1", "source_id": args.source_id,
                  "source_sha256": source["sha256"], "page": args.page, "normalized_crop": crop,
                  "artifact": str(output), "artifact_sha256": file_hash(output), "raster_dpi": args.dpi,
                  "operation": "pdftoppm followed by a pixel-selecting crop only; no scientific elements were regenerated",
                  "required_literal_text_locator": required_locator}
        write_json(str(output) + ".provenance.json", record)
        print(json.dumps(record, ensure_ascii=False, indent=2))
    except (ContractError, ImportError, ValueError, TypeError, OSError,
            subprocess.CalledProcessError, ET.ParseError, json.JSONDecodeError) as error:
        parser.exit(2, f"error: {error}")

if __name__ == "__main__":
    main()
