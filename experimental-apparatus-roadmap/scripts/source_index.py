#!/usr/bin/env python3
"""Index actual source files with hashes, lines, and PDF page boundaries."""
from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from common import dump_json, sha256_file, utc_now

TEXT_SUFFIXES = {
    ".txt", ".md", ".csv", ".tsv", ".json", ".xml", ".svg", ".yaml",
    ".yml", ".toml", ".html", ".htm", ".tex", ".r", ".py",
}


def check_env() -> int:
    commands = ["pdftotext", "pdftoppm", "pdfinfo", "libreoffice", "fc-match"]
    report: dict[str, Any] = {
        "schema_version": "experimental-apparatus-environment/v1",
        "checked_at_utc": utc_now(),
        "python": sys.version.split()[0],
        "commands": {name: shutil.which(name) for name in commands},
        "python_modules": {
            "cairosvg": importlib.util.find_spec("cairosvg") is not None,
        },
        "notes": [
            "Core indexing and SVG generation require only Python standard library.",
            "PDF input requires pdftotext or an Agent-provided actual PDF extraction/OCR step.",
            "PNG/PDF export requires CairoSVG or LibreOffice plus pdftoppm.",
        ],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def iter_files(inputs: list[str]) -> list[tuple[Path, str]]:
    rows: list[tuple[Path, str]] = []
    single_file = len(inputs) == 1 and Path(inputs[0]).is_file()
    for raw in inputs:
        source = Path(raw).resolve()
        if source.is_file():
            rows.append((source, source.name))
        elif source.is_dir():
            prefix = "" if len(inputs) == 1 else source.name
            for path in sorted(source.rglob("*")):
                if path.is_file() and not path.is_symlink():
                    rel = path.relative_to(source).as_posix()
                    rows.append((path, f"{prefix}/{rel}" if prefix else rel))
        else:
            rows.append((source, source.name))
    if single_file:
        return rows
    seen: set[str] = set()
    unique: list[tuple[Path, str]] = []
    for path, rel in rows:
        key = f"{path.resolve()}|{rel}"
        if key not in seen:
            seen.add(key)
            unique.append((path, rel))
    return unique


def line_rows(text: str) -> list[dict[str, Any]]:
    return [{"line": index, "text": line} for index, line in enumerate(text.splitlines(), 1)]


def extract_pdf(path: Path) -> tuple[list[dict[str, Any]], str | None, str | None]:
    executable = shutil.which("pdftotext")
    if not executable:
        return [], "unavailable", "pdftotext not found; use actual PDF extraction or OCR and record the gap"
    proc = subprocess.run(
        [executable, "-layout", str(path), "-"], capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120, check=False,
    )
    if proc.returncode != 0:
        return [], "error", f"pdftotext exit {proc.returncode}: {proc.stderr.strip()[:1000]}"
    pages = [
        {"page": number, "lines": line_rows(text)}
        for number, text in enumerate(proc.stdout.split("\f"), 1)
        if text.strip()
    ]
    if not pages:
        return [], "empty_text", "No PDF text layer extracted; OCR is required for scanned pages"
    return pages, "pdftotext", None


def index_one(path: Path, rel: str) -> dict[str, Any]:
    record: dict[str, Any] = {
        "path": rel,
        "input_path": str(path),
        "status": "pending",
        "suffix": path.suffix.lower(),
        "pages": [],
        "lines": [],
        "warnings": [],
    }
    if not path.is_file():
        record.update(status="error", error="Input file does not exist")
        return record
    try:
        record["sha256"] = sha256_file(path)
        record["size_bytes"] = path.stat().st_size
        if path.suffix.lower() == ".pdf":
            pages, extractor, error = extract_pdf(path)
            record["pages"] = pages
            record["extractor"] = extractor
            if error:
                record["status"] = "partial" if pages else "error"
                record["error"] = error
            else:
                record["status"] = "ok"
        elif path.suffix.lower() in TEXT_SUFFIXES:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
            record["lines"] = line_rows(text)
            record["extractor"] = "utf-8-text"
            record["status"] = "ok"
            if "\ufffd" in text:
                record["warnings"].append("Replacement characters occurred during UTF-8 decoding")
        else:
            record["status"] = "binary_unparsed"
            record["extractor"] = None
            record["warnings"].append("Binary format indexed by hash only; use an actual format-specific parser when needed")
    except Exception as exc:
        record["status"] = "error"
        record["error"] = f"{type(exc).__name__}: {exc}"
    return record


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", action="append", default=[], help="Actual file or directory; repeatable")
    parser.add_argument("--out", help="Output source_index.json")
    parser.add_argument("--check-env", action="store_true")
    args = parser.parse_args()
    if args.check_env:
        return check_env()
    if not args.input or not args.out:
        parser.error("--input and --out are required unless --check-env is used")
    records = [index_one(path, rel) for path, rel in iter_files(args.input)]
    report = {
        "schema_version": "experimental-apparatus-source-index/v1",
        "created_at_utc": utc_now(),
        "inputs": args.input,
        "files": records,
        "summary": {
            "files": len(records),
            "ok": sum(row["status"] == "ok" for row in records),
            "partial": sum(row["status"] == "partial" for row in records),
            "errors": sum(row["status"] == "error" for row in records),
            "binary_unparsed": sum(row["status"] == "binary_unparsed" for row in records),
        },
    }
    dump_json(args.out, report)
    print(json.dumps({"out": str(Path(args.out).resolve()), "summary": report["summary"]}, ensure_ascii=False))
    return 1 if report["summary"]["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
