#!/usr/bin/env python3
"""Read the runtime work order and original output contract, without guessing filenames."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from common import ContractError, file_hash, read_json, write_json
from source_index import SUPPORTED, source_documents


def flatten(value, prefix=""):
    if isinstance(value, dict):
        for key, child in value.items():
            yield from flatten(child, f"{prefix}.{key}" if prefix else key)
    elif isinstance(value, list):
        for number, child in enumerate(value):
            yield from flatten(child, f"{prefix}[{number}]")
    else:
        yield prefix, value


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True)
    parser.add_argument("--materials", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        case = read_json(args.case)
        if not isinstance(case, dict) or not isinstance(case.get("output_contract"), (dict, list)):
            raise ContractError("case.json must be an object containing its original output_contract")
        case_id = case.get("case_id")
        if not isinstance(case_id, str) or not case_id:
            raise ContractError("A nonempty original case_id is required")
        materials = Path(args.materials).expanduser().resolve()
        files = [{"path": p.relative_to(materials).as_posix(), "sha256": file_hash(p), "bytes": p.stat().st_size}
                 for p in source_documents(materials)]
        scroll = list(flatten(case))
        numeric_limits = [{"key": key, "value": value} for key, value in scroll
                          if isinstance(value, (int, float)) and not isinstance(value, bool)
                          and any(token in key.lower() for token in ("slide", "duration", "minute"))]
        paths = [(key, value) for key, value in scroll if isinstance(value, str)
                 and any(value.lower().endswith(extension) for extension in SUPPORTED)]
        available = {entry["path"] for entry in files}
        output = {"case_hash": file_hash(args.case), "case_id": case_id, "original_output_contract": case["output_contract"],
                  "provided_materials": files, "candidate_slide_limits": numeric_limits,
                  "declared_material_paths": [{"key": key, "path": value, "found": value in available} for key, value in paths],
                  "instruction": "Resolve work-order priority from the actual case/task: explicit edit requests precede general audience/style preferences. Do not treat a generic paper schema as an edit command, and do not change source scientific content. Preserve master/layout/footer IDs when using an existing deck."}
        write_json(args.out, output)
        print(json.dumps({"case_id": case_id, "material_files": len(files), "output_contract_fields": len(case["output_contract"]), "audit": str(Path(args.out).resolve())}, ensure_ascii=False))
    except ContractError as error:
        parser.exit(2, f"error: {error}")

if __name__ == "__main__":
    main()
