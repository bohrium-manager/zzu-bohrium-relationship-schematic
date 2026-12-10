#!/usr/bin/env python3
"""Bind the plaintext synthetic model to actual generated artifact paths and hashes.

Required example runtime: Python standard library only. No module imports or paths
are resolved relative to the caller's current working directory.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


def load_json(value: str) -> Any:
    path = regular(value, "JSON input")
    return json.loads(path.read_text(encoding="utf-8"))


def regular(value: str, label: str) -> Path:
    path = Path(value).expanduser().resolve(strict=True)
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{label} must be a regular non-symlink file: {path}")
    return path


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def exactly_one(model: dict, kind: str) -> dict:
    matches = [element for slide in model["slides"] for element in slide.get("elements", [])
               if element.get("kind") == kind]
    if len(matches) != 1:
        raise ValueError(f"Synthetic model must contain exactly one {kind} element")
    return matches[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--model-template", required=True)
    parser.add_argument("--template", required=True)
    parser.add_argument("--crop-provenance", required=True)
    parser.add_argument("--chart-data", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    case, model = load_json(args.case), load_json(args.model_template)
    if case.get("case_id") != "SYN-COMPOSE-001" or model.get("case_id") != case["case_id"]:
        raise ValueError("The synthetic case and model case_id must match exactly")
    if model.get("operation") != "compose":
        raise ValueError("This example creates a compose model, not an edit/adapt model")

    template = regular(args.template, "Target template")
    model["presentation"]["source_deck"] = str(template)
    model["presentation"]["source_deck_sha256"] = digest(template)

    provenance = load_json(args.crop_provenance)
    crop = regular(str(Path(provenance["artifact"])), "Actual crop artifact")
    if provenance.get("schema") != "academic-presentation-visual-provenance/v1":
        raise ValueError("Unexpected crop provenance schema")
    if provenance.get("artifact_sha256") != digest(crop) or Path(provenance["artifact"]).resolve() != crop:
        raise ValueError("Crop provenance does not match actual crop bytes/path")
    figure = exactly_one(model, "figure")
    figure["file"] = str(crop)
    figure["artifact_sha256"] = provenance["artifact_sha256"]
    figure["artifact_provenance"] = provenance

    chart_path = regular(args.chart_data, "Parsed chart data")
    chart = exactly_one(model, "chart")
    chart["chart_data"] = str(chart_path)
    chart["chart_data_hash"] = digest(chart_path)

    # Every artifact-bearing field is now an observed absolute path/hash, not a CWD guess.
    if "@" in json.dumps(model["presentation"]) or "@" in json.dumps([figure, chart]):
        raise ValueError("An artifact placeholder remains unresolved")
    out = Path(args.out).expanduser().resolve(strict=False)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(model, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"model": str(out), "case_id": model["case_id"],
                      "template_sha256": model["presentation"]["source_deck_sha256"],
                      "crop_sha256": figure["artifact_sha256"],
                      "chart_data_sha256": chart["chart_data_hash"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
