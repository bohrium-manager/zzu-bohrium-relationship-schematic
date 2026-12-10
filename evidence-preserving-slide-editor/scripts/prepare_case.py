#!/usr/bin/env python3
"""Inventory actual case inputs without guessing research facts or work-order fields."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

from common import ContractError, file_hash, read_json, write_json


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _regular(path: Path, root: Path, label: str) -> Path:
    candidate = path.expanduser().resolve(strict=True)
    if not _inside(candidate, root):
        raise ContractError(f"{label} must stay inside the actual input directory: {candidate}")
    if path.is_symlink() or not candidate.is_file():
        raise ContractError(f"{label} must be a readable regular file: {candidate}")
    candidate.open("rb").close()
    return candidate


def _one_named(root: Path, filename: str) -> tuple[Path | None, dict[str, Any]]:
    matches = sorted(
        (file for file in root.rglob("*") if file.is_file() and not file.is_symlink()
         and file.name.casefold() == filename.casefold()), key=lambda p: p.as_posix())
    if len(matches) > 1:
        return None, {"requested_name": filename, "status": "ambiguous",
                      "candidates": [file.relative_to(root).as_posix() for file in matches]}
    if not matches:
        return None, {"requested_name": filename, "status": "not_found", "candidates": []}
    path = matches[0].resolve()
    return path, {"requested_name": filename, "status": "unique_name_candidate",
                  "path": str(path), "relative_path": path.relative_to(root).as_posix(),
                  "sha256": file_hash(path), "bytes": path.stat().st_size}


def _tool_versions() -> dict[str, Any]:
    versions: dict[str, Any] = {}
    for label, name in (("python-pptx", "python-pptx"), ("openpyxl", "openpyxl"),
                        ("Pillow", "Pillow"), ("lxml", "lxml"), ("XlsxWriter", "XlsxWriter")):
        try:
            versions[label] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            versions[label] = None
    tools = ("libreoffice", "pdftotext", "pdftoppm", "pdfinfo", "pdffonts", "fc-match")
    return {"python_packages": versions,
            "executable_paths": {name: shutil.which(name) for name in tools},
            "missing": [name for name in tools if shutil.which(name) is None] +
                       [name for name, value in versions.items() if value is None]}


def discover(args: argparse.Namespace) -> dict[str, Any]:
    input_root = Path(args.input_dir).expanduser().resolve(strict=True)
    if not input_root.is_dir():
        raise ContractError(f"Input root is not a directory: {input_root}")
    work = Path(args.work).expanduser().resolve(strict=False)
    if work == input_root or _inside(work, input_root):
        raise ContractError("Derived data must not be written under /input")
    if work.exists() and any(work.iterdir()):
        raise ContractError("Use a fresh or empty case work directory; do not mix versions from different source hashes")
    work.mkdir(parents=True, exist_ok=True)
    outputs = {"case": "case.json", "task": "task.md", "material": "material.json",
               "workorder": "slide-workorder.json"}
    supplied = {"case": args.case, "task": args.task, "material": args.material,
                "workorder": args.workorder}
    documents: dict[str, Any] = {}
    for role, filename in outputs.items():
        given = supplied[role]
        if given:
            file = _regular(Path(given), input_root, role)
        else:
            file = _regular(input_root / filename, input_root, role)
        raw: Any = file.read_text(encoding="utf-8-sig")
        if role != "task":
            raw = read_json(file)
        documents[role] = {"path": str(file), "relative_path": file.relative_to(input_root).as_posix(),
                           "sha256": file_hash(file), "bytes": file.stat().st_size, "value": raw}
    case = documents["case"]["value"]
    if not isinstance(case, dict) or "case_id" not in case or "output_contract" not in case:
        raise ContractError("Actual case.json must retain case_id and output_contract at its root")
    files = []
    for file in sorted(input_root.rglob("*")):
        relative = file.relative_to(input_root).as_posix()
        if file.is_symlink():
            files.append({"path": relative, "status": "symlink_not_followed"})
        elif file.is_file():
            files.append({"path": relative, "absolute_path": str(file.resolve()),
                          "bytes": file.stat().st_size, "suffix": file.suffix.lower(),
                          "status": "regular_file"})
    roles: dict[str, Any] = {}
    for role, filename, supplied_path in (
        ("target_template", "target-template.pptx", args.target_template),
        ("starting_deck", "starting-deck.pptx", args.starting_deck),
    ):
        if supplied_path:
            path = _regular(Path(supplied_path), input_root, role)
            roles[role] = {"status": "agent_explicit_path_after_reading_workorder", "path": str(path),
                           "relative_path": path.relative_to(input_root).as_posix(),
                           "sha256": file_hash(path), "bytes": path.stat().st_size}
        else:
            path, record = _one_named(input_root, filename)
            if path is not None:
                record.update({"relative_path": path.relative_to(input_root).as_posix()})
            roles[role] = record
        if roles[role].get("path"):
            source = Path(roles[role]["path"])
            if source.suffix.lower() != ".pptx":
                raise ContractError(f"{role} must be a real PPTX, not a guessed non-PPTX file")
    scientific = [{"relative_path": record["path"], "role_hypothesis": "candidate_only_agent_must_review"}
                  for record in files if record.get("status") == "regular_file"
                  and record["path"] not in {document["relative_path"] for document in documents.values()}
                  and record["path"] not in {role.get("relative_path") for role in roles.values()}
                  and record["suffix"] in {".pdf", ".txt", ".md", ".csv", ".tsv", ".json", ".xlsx",
                                           ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".pptx"}]
    result = {
        "schema": "evidence-preserving-case-discovery/v1",
        "input_root": str(input_root), "work_root": str(work),
        "started_at_unix": time.time(),
        "case_id": case["case_id"],
        "original_output_contract": case["output_contract"],
        "documents": documents, "files": files, "presentation_roles": roles,
        "scientific_file_candidates": scientific,
        "open_questions": [
            "The public interface does not define the formal work-order's internal JSON keys.",
            "Read the full case/material/work-order values and task text before normalizing mode, exact slide count, audience, duration, language, preservation scope, and requested changes.",
            "Starting-deck existence does not select edit/adapt mode; use the actual instructions.",
            "Root JSON documents and both PPTX roles are excluded from scientific-file candidates unless the agent explicitly reclassifies a real scientific document."
        ],
        "runtime_capabilities_observed": _tool_versions(),
        "no_credentials_or_environment_dump": True,
        "no_formal_answers": True,
    }
    out = Path(args.out).expanduser().resolve(strict=False)
    if not _inside(out, work):
        raise ContractError("Discovery JSON must be inside the dedicated work directory")
    write_json(out, result)
    return {"out": str(out), "case_id": case["case_id"], "output_contract_preserved": True,
            "file_count": len([item for item in files if item["status"] == "regular_file"]),
            "presentation_role_status": {role: value["status"] for role, value in roles.items()},
            "missing_runtime_dependencies": result["runtime_capabilities_observed"]["missing"]}


def document_list(index_path: str | Path, paths: list[str], out: str | Path) -> None:
    index = read_json(index_path)
    root = Path(index["input_root"]).resolve()
    records = []
    for value in paths:
        source = _regular(Path(value), root, "Scientific file")
        records.append({"path": source.relative_to(root).as_posix(), "sha256": file_hash(source),
                        "role": "scientific_source_reviewed_by_agent"})
    write_json(out, {"schema": "evidence-preserving-scientific-file-list/v1", "root": str(root),
                     "documents": records})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    prepare = subs.add_parser("discover")
    prepare.add_argument("--input-dir", default="/input")
    prepare.add_argument("--work", default="/app/work")
    prepare.add_argument("--case"); prepare.add_argument("--task"); prepare.add_argument("--material")
    prepare.add_argument("--workorder"); prepare.add_argument("--target-template"); prepare.add_argument("--starting-deck")
    prepare.add_argument("--out", required=True)
    files = subs.add_parser("source-list")
    files.add_argument("--context", required=True)
    files.add_argument("--path", action="append", required=True,
                       help="Actual scientific material path after inspecting material.json/files; repeatable; can be absolute")
    files.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        if args.command == "discover":
            result = discover(args)
        else:
            document_list(args.context, args.path, args.out)
            result = {"out": str(Path(args.out).resolve()), "documents_reviewed": len(args.path)}
        print(json.dumps(result, ensure_ascii=False))
    except (ContractError, OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        parser.exit(2, f"error: {error}")


if __name__ == "__main__":
    main()
