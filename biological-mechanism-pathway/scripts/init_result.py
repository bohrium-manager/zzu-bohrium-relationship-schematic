#!/usr/bin/env python3
"""Create an honest, contract-complete running result before expensive work."""
from __future__ import annotations

import argparse
from pathlib import Path

from common import collect_output_fields, default_fields, dump_json, load_json, utc_now


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    case = load_json(args.case)
    if not isinstance(case, dict):
        raise ValueError("case.json must contain a JSON object")
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    contract = case.get("output_contract")
    fields = collect_output_fields(contract)
    if not fields:
        fields = default_fields()
    required = ["case_id", "status", "sources", "uncertainty", "change_records", "null_reasons"]
    for field in required:
        if field not in fields:
            fields.append(field)
    result = {field: None for field in fields}
    result.update({
        "case_id": case.get("case_id", case.get("id")),
        "status": "running",
        "sources": [],
        "uncertainty": [],
        "change_records": [{
            "timestamp_utc": utc_now(),
            "operation": "initialize_result",
            "inputs": [str(Path(args.case).resolve())],
            "outputs": [str((output / "result.json").resolve())],
            "status": "success",
            "details": "Created running scaffold with all original output_contract fields",
        }],
        "null_reasons": {},
    })
    for field in fields:
        if result[field] is None:
            result["null_reasons"][field] = "Pending actual source analysis, rendering, export, or verification"
    result["null_reasons"].pop("case_id", None)
    result["null_reasons"].pop("status", None)
    dump_json(output / "result.json", result)
    print(str((output / "result.json").resolve()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
