#!/usr/bin/env python3
"""Apply only authorized native-presentation patches; never discard the untouched source deck."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from common import ContractError, read_json, write_json
from make_deck import DeckBuilder


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--sources", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--content-map", required=True)
    args = parser.parse_args()
    try:
        model = read_json(args.model)
        if model.get("operation") != "patch" or not isinstance(model.get("slides"), list):
            raise ContractError("edit_deck accepts only an operation=patch model with explicit source_ordinal targets")
        presentation = model.get("presentation") or {}
        if not presentation.get("source_deck") or not presentation.get("source_deck_sha256"):
            raise ContractError("The starting deck and its audited SHA-256 are required")
        for slide in model["slides"]:
            if slide.get("mode") != "edit" or not isinstance(slide.get("source_ordinal"), int):
                raise ContractError("Editor requires mode=edit and an actual source_ordinal for every patch")
            for element in slide.get("elements", []):
                if element.get("target_shape_id") is None:
                    raise ContractError("Do not guess where to edit an existing page: every patch element needs the audited target_shape_id")
        source = Path(presentation["source_deck"]).expanduser().resolve()
        out = Path(args.out).expanduser().resolve()
        if source == out:
            raise ContractError("The original starting deck is read-only; choose a different output file")
        builder = DeckBuilder(model, read_json(args.sources), out.parent)
        mapping = builder.build(out)
        write_json(args.content_map, mapping)
        print(json.dumps({"patched_deck": str(out), "content_map": str(Path(args.content_map).resolve()), "authorized_target_pages": [item["source_ordinal"] for item in model["slides"]], "change_records": len(mapping["change_records"])}, ensure_ascii=False))
    except (ContractError, ImportError, ValueError) as error:
        parser.exit(2, f"error: {error}")

if __name__ == "__main__":
    main()
