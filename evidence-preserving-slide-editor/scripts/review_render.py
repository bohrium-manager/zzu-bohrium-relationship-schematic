#!/usr/bin/env python3
"""Attach real agent visual observations to existing render bytes; never re-render or claim semantic correctness."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from common import ContractError, file_hash, read_json, write_json
from render_deck import visual_review_status


def finalize_review(report_path: str, review_path: str, output: str, input_root: str = "/input") -> dict:
    report_file = Path(report_path).expanduser().resolve()
    out = Path(output).expanduser().resolve()
    if out == report_file:
        raise ContractError("Write a separate reviewed render report; preserve the original unreviewed report")
    if out == Path(input_root).expanduser().resolve() or out.is_relative_to(Path(input_root).expanduser().resolve()):
        raise ContractError("The reviewed report must not be written under the protected input root")
    report = read_json(report_file)
    if not isinstance(report, dict) or report.get("schema") != "academic-presentation-render/v1":
        raise ContractError("An actual academic-presentation-render/v1 report is required")
    deck = Path(report["presentation_path"])
    if file_hash(deck) != report.get("presentation_sha256"):
        raise ContractError("The PPTX changed after rendering and cannot inherit old visual observations")
    pdf = Path(report["pdf_path"])
    if file_hash(pdf) != report.get("pdf_sha256") or not pdf.read_bytes().startswith(b"%PDF-"):
        raise ContractError("The actual PDF is missing or differs from the render report")
    previews = report.get("previews")
    if not isinstance(previews, list) or not previews:
        raise ContractError("No actual page-by-page PNG inventory was rendered")
    for record in previews:
        image = Path(record["path"])
        if file_hash(image) != record.get("sha256") or not image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
            raise ContractError("A current PNG is missing or differs from its recorded bytes; inspect it again")
    confirmed = visual_review_status(review_path, report["presentation_sha256"], previews)
    updated = dict(report)
    updated.update({"visual_review_record": str(Path(review_path).resolve()),
                    "unconfirmed_visual_review": not confirmed,
                    "manual_visual_review_confirmed": confirmed,
                    "visual_review_scope": (
                        "Observations cover layout, readable text, obvious clipping/overlap and graphic placement of these exact PNGs. "
                        "They are not proof of scientific entailment, template-free omissions or platform evaluation quality."
                    ),
                    "existing_render_bytes_reused_not_rerendered": True})
    write_json(out, updated)
    return {"out": str(out), "all_current_previews_reviewed": confirmed,
            "presentation_sha256": report["presentation_sha256"],
            "preview_count": len(previews), "rerendered": False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--render-report", required=True)
    parser.add_argument("--visual-review", required=True)
    parser.add_argument("--input-root", default="/input")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(finalize_review(args.render_report, args.visual_review, args.out, args.input_root), ensure_ascii=False))
    except (ContractError, OSError, ValueError, TypeError, KeyError) as error:
        parser.exit(2, f"error: {type(error).__name__}: {error}")


if __name__ == "__main__":
    main()
