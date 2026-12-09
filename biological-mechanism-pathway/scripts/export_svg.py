#!/usr/bin/env python3
"""Export real PNG/PDF artifacts with backend records and compliance checks."""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import struct
import subprocess
import tempfile
import zlib
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from common import dump_json, issue, load_json, sha256_file, utc_now

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def svg_dimensions(path: Path) -> tuple[float, float]:
    root = ET.parse(path).getroot()
    dimensions = []
    for attribute in ("width", "height"):
        match = re.fullmatch(r"\s*([0-9]+(?:\.[0-9]+)?)\s*", root.get(attribute, ""))
        if not match:
            raise ValueError("SVG numeric width/height are required for 300-dpi export")
        dimensions.append(float(match.group(1)))
    return dimensions[0], dimensions[1]


def set_png_dpi(path: Path, dpi: int = 300) -> None:
    data = path.read_bytes()
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("Not a PNG file")
    ppm = round(dpi / 0.0254)
    payload = struct.pack(">IIB", ppm, ppm, 1)
    chunk = struct.pack(">I", len(payload)) + b"pHYs" + payload + struct.pack(">I", zlib.crc32(b"pHYs" + payload) & 0xFFFFFFFF)
    output = bytearray(PNG_SIGNATURE)
    offset = len(PNG_SIGNATURE)
    inserted = False
    while offset + 12 <= len(data):
        length = struct.unpack(">I", data[offset:offset+4])[0]
        kind = data[offset+4:offset+8]
        whole = data[offset:offset+12+length]
        offset += 12 + length
        if kind == b"pHYs":
            continue
        output.extend(whole)
        if kind == b"IHDR" and not inserted:
            output.extend(chunk)
            inserted = True
    path.write_bytes(bytes(output))


def png_info(path: Path) -> dict[str, Any]:
    data = path.read_bytes()
    result: dict[str, Any] = {"valid_signature": data.startswith(PNG_SIGNATURE)}
    if not result["valid_signature"] or len(data) < 33:
        return result
    result["width_px"], result["height_px"] = struct.unpack(">II", data[16:24])
    offset = 8
    while offset + 12 <= len(data):
        length = struct.unpack(">I", data[offset:offset+4])[0]
        kind = data[offset+4:offset+8]
        if kind == b"pHYs" and length == 9:
            x, y, unit = struct.unpack(">IIB", data[offset+8:offset+17])
            result["pixels_per_meter"] = [x, y]
            result["unit_is_meter"] = unit == 1
            if unit == 1:
                result["dpi"] = [round(x * 0.0254, 3), round(y * 0.0254, 3)]
            break
        offset += 12 + length
    return result


def pdf_info(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {"valid_signature": path.read_bytes().startswith(b"%PDF-")}
    executable = shutil.which("pdfinfo")
    if executable:
        proc = subprocess.run([executable, str(path)], capture_output=True, text=True, timeout=60, check=False)
        result["pdfinfo_exit_code"] = proc.returncode
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                if line.startswith(("Pages:", "Page size:", "PDF version:")):
                    key, value = line.split(":", 1)
                    result[key.lower().replace(" ", "_")] = value.strip()
        else:
            result["pdfinfo_error"] = proc.stderr.strip()[:1000]
    else:
        result["pdfinfo"] = "unavailable"
    fonts = shutil.which("pdffonts")
    if fonts:
        proc = subprocess.run([fonts, str(path)], capture_output=True, text=True, timeout=60, check=False)
        result["pdffonts_exit_code"] = proc.returncode
        result["fonts_output"] = proc.stdout.strip().splitlines()[:50]
        if proc.returncode != 0:
            result["pdffonts_error"] = proc.stderr.strip()[:1000]
    else:
        result["font_embedding_check"] = "pdffonts unavailable; embedding not claimed"
    return result


def run_command(command: list[str], timeout: int = 180) -> dict[str, Any]:
    record: dict[str, Any] = {"command": command, "timeout_s": timeout}
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
        record.update(return_code=proc.returncode, stdout=proc.stdout.strip()[-2000:], stderr=proc.stderr.strip()[-2000:])
    except Exception as exc:
        record.update(return_code=None, error=f"{type(exc).__name__}: {exc}")
    return record


def artifact(path: Path, fmt: str, backend: str) -> dict[str, Any]:
    row: dict[str, Any] = {
        "path": str(path.resolve()), "format": fmt, "backend": backend,
        "exists": path.is_file(), "size_bytes": path.stat().st_size if path.is_file() else 0,
        "sha256": sha256_file(path) if path.is_file() else None,
    }
    if path.is_file() and fmt == "png":
        row["checks"] = png_info(path)
    elif path.is_file() and fmt == "pdf":
        row["checks"] = pdf_info(path)
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--svg", required=True)
    parser.add_argument("--model")
    parser.add_argument("--source-index")
    parser.add_argument("--verification")
    parser.add_argument("--out", required=True)
    parser.add_argument("--name", default="figure")
    parser.add_argument("--png", action="store_true")
    parser.add_argument("--pdf", action="store_true")
    args = parser.parse_args()
    if not args.png and not args.pdf:
        parser.error("Request at least one of --png or --pdf")
    svg = Path(args.svg).resolve()
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if not svg.is_file():
        raise FileNotFoundError(svg)
    if args.verification:
        verification = load_json(args.verification)
        if not verification.get("ok"):
            raise ValueError("SVG verification contains errors; refusing compliant-export claim")
    attempts: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    copied: list[dict[str, Any]] = []
    editable_svg = out / f"{args.name}.svg"
    if svg != editable_svg:
        shutil.copy2(svg, editable_svg)
    copied.append(artifact(editable_svg, "svg", "source-copy"))
    for raw in (args.model, args.source_index, args.verification):
        if raw:
            source = Path(raw).resolve()
            if source.is_file():
                target = out / source.name
                if source != target:
                    shutil.copy2(source, target)
                copied.append(artifact(target, "json", "source-copy"))
            else:
                warnings.append(issue("companion_missing", str(source)))
    width_px, height_px = svg_dimensions(svg)
    png_path = out / f"{args.name}_300dpi.png"
    pdf_path = out / f"{args.name}.pdf"
    artifacts: list[dict[str, Any]] = []
    cairo = importlib.util.find_spec("cairosvg") if shutil.which("python") or True else None
    cairo_available = cairo is not None
    if cairo_available:
        try:
            import cairosvg
            if args.png:
                cairosvg.svg2png(url=str(svg), write_to=str(png_path), output_width=round(width_px * 300 / 96), output_height=round(height_px * 300 / 96), dpi=300)
                set_png_dpi(png_path, 300)
                attempts.append({"backend": "cairosvg", "target": "png", "return_code": 0})
            if args.pdf:
                cairosvg.svg2pdf(url=str(svg), write_to=str(pdf_path), dpi=300)
                attempts.append({"backend": "cairosvg", "target": "pdf", "return_code": 0})
        except Exception as exc:
            attempts.append({"backend": "cairosvg", "return_code": None, "error": f"{type(exc).__name__}: {exc}"})
            warnings.append(issue("cairosvg_failed", f"{type(exc).__name__}: {exc}"))
    else:
        warnings.append(issue("cairosvg_unavailable", "Trying LibreOffice and Poppler fallback"))
    def stale_or_missing(path: Path) -> bool:
        return not path.is_file() or path.stat().st_mtime < svg.stat().st_mtime
    # Re-export an edited SVG instead of silently accepting stale same-named artifacts.
    need_pdf_fallback = args.pdf and stale_or_missing(pdf_path)
    need_png_fallback = args.png and stale_or_missing(png_path)
    if need_pdf_fallback or need_png_fallback:
        libreoffice = shutil.which("libreoffice")
        pdftoppm = shutil.which("pdftoppm")
        if not libreoffice or (need_png_fallback and not pdftoppm):
            warnings.append(issue("fallback_tools_unavailable", f"libreoffice={libreoffice}, pdftoppm={pdftoppm}"))
        else:
            with tempfile.TemporaryDirectory(prefix="evidence-schematic-export-") as tmp_raw:
                tmp = Path(tmp_raw)
                if need_pdf_fallback or need_png_fallback:
                    record = run_command([libreoffice, "--headless", "--convert-to", "pdf", "--outdir", str(tmp), str(svg)])
                    record.update(backend="libreoffice", target="pdf")
                    attempts.append(record)
                    generated = tmp / f"{svg.stem}.pdf"
                    if generated.is_file():
                        if args.pdf:
                            shutil.copy2(generated, pdf_path)
                        if args.png and not png_path.is_file():
                            base = tmp / "figure_300dpi"
                            record = run_command([pdftoppm, "-png", "-r", "300", "-singlefile", str(generated), str(base)])
                            record.update(backend="pdftoppm", target="png")
                            attempts.append(record)
                            raster = base.with_suffix(".png")
                            if raster.is_file():
                                shutil.copy2(raster, png_path)
                                set_png_dpi(png_path, 300)
                    else:
                        warnings.append(issue("libreoffice_pdf_missing", "LibreOffice did not produce the expected PDF"))
    if args.png:
        if png_path.is_file():
            row = artifact(png_path, "png", "cairosvg" if cairo_available and any(a.get("target") == "png" and a.get("return_code") == 0 and a.get("backend") == "cairosvg" for a in attempts) else "libreoffice+pdftoppm")
            row["requested_dpi"] = 300
            row["source_css_dimensions_px"] = [width_px, height_px]
            if not row["checks"].get("valid_signature") or not row["checks"].get("dpi"):
                row["compliant"] = False
                warnings.append(issue("png_compliance_failed", "PNG signature or 300-dpi metadata is invalid"))
            else:
                row["compliant"] = True
            artifacts.append(row)
        else:
            warnings.append(issue("png_not_produced", str(png_path)))
    if args.pdf:
        if pdf_path.is_file():
            row = artifact(pdf_path, "pdf", "cairosvg" if cairo_available and any(a.get("target") == "pdf" and a.get("return_code") == 0 and a.get("backend") == "cairosvg" for a in attempts) else "libreoffice")
            row["compliant"] = bool(row["checks"].get("valid_signature"))
            artifacts.append(row)
        else:
            warnings.append(issue("pdf_not_produced", str(pdf_path)))
    expected = int(args.png) + int(args.pdf)
    ok = len(artifacts) == expected and all(row.get("compliant") for row in artifacts)
    font_match = shutil.which("fc-match")
    font_report = run_command([font_match, "Arial"], timeout=30) if font_match else {"status": "fc-match unavailable"}
    report = {
        "schema_version": "evidence-schematic-export/v1", "created_at_utc": utc_now(),
        "input_svg": str(svg), "output_directory": str(out), "ok": ok,
        "requested": {"png_300dpi": args.png, "pdf": args.pdf},
        "editable_sources_and_companions": copied, "artifacts": artifacts,
        "backend_attempts": attempts, "font_substitution_check": font_report,
        "warnings": warnings,
        "limits": ["PDF font status is reported only when pdffonts is available", "Automated checks do not replace scientific and visual review"],
    }
    dump_json(out / "export_report.json", report)
    print(json.dumps({"ok": ok, "artifacts": artifacts, "warnings": warnings, "report": str((out / 'export_report.json').resolve())}, ensure_ascii=False, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
