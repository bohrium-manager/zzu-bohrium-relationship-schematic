#!/usr/bin/env python3
"""Crop an existing PDF page visual losslessly; never synthesize scientific figure content."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from common import ContractError, file_hash, normalize_sources, read_json, write_json


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", required=True)
    parser.add_argument("--source-id", required=True)
    parser.add_argument("--page", type=int, required=True)
    parser.add_argument("--crop", required=True, help="Normalized x,y,width,height relative to the rendered page")
    parser.add_argument("--out", required=True)
    parser.add_argument("--dpi", type=int, default=220)
    args = parser.parse_args()
    try:
        sources = normalize_sources(read_json(args.sources))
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
        if not 50 <= args.dpi <= 600:
            raise ContractError("dpi must be between 50 and 600")
        from PIL import Image
        output = Path(args.out).expanduser().resolve()
        root = Path(normalize_sources(read_json(args.sources))[args.source_id]["_resolved_path"]).parent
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
                  "operation": "pdftoppm followed by a pixel-selecting crop only; no scientific elements were regenerated"}
        write_json(str(output) + ".provenance.json", record)
        print(json.dumps(record, ensure_ascii=False, indent=2))
    except (ContractError, ImportError, json.JSONDecodeError) as error:
        parser.exit(2, f"error: {error}")

if __name__ == "__main__":
    main()
