#!/usr/bin/env python3
"""Export the actual editable PPTX with LibreOffice and Poppler, including real PNG previews."""
from __future__ import annotations

import argparse
import json
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from common import ContractError, file_hash, normal_text, write_json


def png_geometry(file: Path) -> dict:
    data = file.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise ContractError(f"Not an actual PNG preview: {file.name}")
    width, height = struct.unpack(">II", data[16:24])
    marker = data.find(b"pHYs")
    density = None
    if marker >= 0 and marker + 13 <= len(data):
        x_ppm, y_ppm, unit = struct.unpack(">IIB", data[marker + 4:marker + 13])
        if unit == 1:
            density = {"dpi_x": x_ppm * .0254, "dpi_y": y_ppm * .0254}
    return {"width": width, "height": height, "pixels": width * height, "raster_density": density}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--deck", required=True)
    parser.add_argument("--outdir", required=True)
    parser.add_argument("--dpi", type=int, default=144)
    parser.add_argument("--confirm-visual-review", action="store_true", help="Use only after actually reading every rendered preview")
    args = parser.parse_args()
    try:
        if Path(args.deck).suffix.lower() != ".pptx":
            raise ContractError("Only the native PPTX is passed to the Office renderer")
        deck = Path(args.deck).expanduser().resolve()
        if not 40 <= args.dpi <= 600:
            raise ContractError("Preview dpi must be 40–600")
        if not shutil.which("libreoffice") or not all(shutil.which(x) for x in ("pdftoppm", "pdfinfo", "pdffonts", "pdftotext")):
            raise ContractError("Actual LibreOffice and Poppler tools are required; file existence cannot substitute for rendering")
        outdir = Path(args.outdir).expanduser().resolve()
        outdir.mkdir(parents=True, exist_ok=True)
        preview_dir = outdir / "previews"
        preview_dir.mkdir(exist_ok=True)
        prefix = deck.stem + "-slide-"
        for existing in preview_dir.glob(prefix + "*.png"):
            # Only exact generated previews inside the explicit preview directory are replaced.
            if existing.is_symlink() or existing.parent.resolve() != preview_dir.resolve():
                raise ContractError(f"Unexpected preview path: {existing}")
            target = preview_dir / existing.name
            target.unlink()
        with tempfile.TemporaryDirectory(prefix="pptx-render-", dir=outdir) as temporary:
            temporary = Path(temporary)
            profile = temporary / "libreoffice-profile"
            exported = temporary / "exported"
            exported.mkdir()
            version = subprocess.run(["libreoffice", "--version"], capture_output=True, text=True, timeout=30)
            command = ["libreoffice", f"-env:UserInstallation={profile.as_uri()}", "--headless", "--convert-to", "pdf", "--outdir", str(exported), str(deck)]
            done = subprocess.run(command, capture_output=True, text=True, timeout=300)
            generated = exported / (deck.stem + ".pdf")
            if done.returncode or not generated.is_file() or generated.stat().st_size < 100:
                raise ContractError(f"LibreOffice did not export a usable PDF; exit={done.returncode}")
            pdf = outdir / (deck.stem + ".pdf")
            shutil.copyfile(generated, pdf)
            info = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, check=True, timeout=30).stdout
            pages_match = re.search(r"^Pages:\s+(\d+)", info, re.MULTILINE)
            if not pages_match:
                raise ContractError("Cannot obtain actual PDF page count")
            pages = int(pages_match.group(1))
            rasterize = subprocess.run(["pdftoppm", "-r", str(args.dpi), "-png", str(pdf), str(preview_dir / prefix)], capture_output=True, text=True, timeout=300)
            if rasterize.returncode:
                raise ContractError(f"pdftoppm failed, exit={rasterize.returncode}")
            preview_files = sorted(preview_dir.glob(prefix + "*.png"), key=lambda p: int(re.search(r"-(\d+)\.png$", p.name).group(1)))
            if len(preview_files) != pages:
                raise ContractError(f"PDF/PNG page mismatch: PDF={pages}, PNG={len(preview_files)}")
            previews = [{"page": index, "path": str(file), "sha256": file_hash(file), **png_geometry(file)}
                        for index, file in enumerate(preview_files, 1)]
            document_text = subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True, timeout=60)
            if document_text.returncode:
                raise ContractError("pdftotext could not read the exported slide deck")
            texts = document_text.stdout.decode("utf-8").split("\f")
            if texts and not texts[-1].strip():
                texts.pop()
            font_output = subprocess.run(["pdffonts", str(pdf)], capture_output=True, text=True, check=True, timeout=30).stdout
            fonts, embedded = [], []
            for line in font_output.splitlines()[2:]:
                fields = line.split()
                if not fields:
                    continue
                fonts.append({"postscript_name": fields[0], "font_row": " ".join(fields[:-5]),
                              "embedding_flags": fields[-5:-2] if len(fields) >= 6 else fields})
                embedded.append("yes" in fields[-5:-2])
            report = {"schema": "academic-presentation-render/v1", "presentation_path": str(deck), "presentation_sha256": file_hash(deck),
                      "pdf_path": str(pdf), "pdf_sha256": file_hash(pdf), "requested_dpi": args.dpi,
                      "actual_backend": {"PowerPoint_export": version.stdout.strip(), "pdf_to_png": "pdftoppm", "font_inspection": "pdffonts"},
                      "page_count": pages, "page_size": next((line.strip() for line in info.splitlines() if line.startswith("Page size:")), None),
                      "previews": previews, "page_text": texts, "fonts": fonts, "all_reported_fonts_embedded": bool(fonts) and all(embedded),
                      "unconfirmed_visual_review": not args.confirm_visual_review,
                      "manual_visual_review_confirmed": bool(args.confirm_visual_review),
                      "completion_requirement": "Read every actual preview before confirming. This record counts pages and embedding flags; it does not certify scientific content, readability or overlap freedom."}
        write_json(outdir / "render_report.json", report)
        print(json.dumps({"pdf": str(pdf), "pages": pages, "png_previews": len(previews), "manual_review_confirmed": report["manual_visual_review_confirmed"], "pdf_sha256": report["pdf_sha256"]}, ensure_ascii=False))
    except (ContractError, subprocess.SubprocessError, UnicodeDecodeError, OSError) as error:
        parser.exit(2, f"error: {type(error).__name__}: {error}")

if __name__ == "__main__":
    main()
