#!/usr/bin/env python3
"""Resolve exact source quotations supplied by the agent, never synthesize evidence text."""
from __future__ import annotations

import argparse
import json
import re

from common import ContractError, normal_text, normalize_sources, read_json, worksheet_cell, write_json


def matching_spans(text: str, quote: str):
    # Preserve every non-whitespace character; only PDF wrapping whitespace may vary.
    tokens = quote.split()
    if not tokens:
        raise ContractError("An evidence quote cannot be empty")
    pattern = re.compile(r"\s+".join(re.escape(token) for token in tokens))
    return [(match.start(), match.end()) for match in pattern.finditer(text)]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", required=True)
    parser.add_argument("--model", required=True, help="Model whose evidence lists contain reference ids")
    parser.add_argument("--requests", required=True, help="JSON object of reference-id -> literal quote/source locator")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        sources = normalize_sources(read_json(args.sources))
        requests = read_json(args.requests)
        if not isinstance(requests, dict) or not requests:
            raise ContractError("Evidence requests must be a nonempty object of reference ids")
        resolved = {}
        for ref_id, request in requests.items():
            if not isinstance(ref_id, str) or not isinstance(request, dict) or request.get("source_id") not in sources:
                raise ContractError(f"Unknown evidence reference/source: {ref_id}")
            source = sources[request["source_id"]]
            quote = request.get("quote")
            if not isinstance(quote, str) or not normal_text(quote):
                raise ContractError(f"{ref_id}: provide the actual source quote, not an inferred summary")
            if source.get("document_type") == "xlsx":
                cell = worksheet_cell(source, request.get("worksheet"), request.get("cell"))
                if cell["raw"] is None or normal_text(str(cell["raw"])) != normal_text(quote):
                    raise ContractError(f"{ref_id}: worksheet cell content differs from the actual source value/formula")
                result = {"source_id": source["id"], "locator_kind": "worksheet_cell", "worksheet": request["worksheet"],
                          "cell": cell["cell"], "source_row": cell["source_row"], "column": cell["column"], "quote": quote,
                          "formula": cell["formula"], "cached_result_available": cell["cached_result_available"]}
            elif source.get("document_type") in {"csv", "tsv", "json"} and request.get("source_row") is not None:
                rows = [row for row in source.get("records", []) if row["source_row"] == request["source_row"]]
                if len(rows) != 1 or not isinstance(request.get("column"), str):
                    raise ContractError(f"{ref_id}: unknown physical data row/column")
                raw = rows[0]["values"].get(request["column"])
                if raw is None or normal_text(str(raw)) != normal_text(quote):
                    raise ContractError(f"{ref_id}: data cell text differs from the quote")
                result = {"source_id": source["id"], "source_row": request["source_row"], "column": request["column"], "locator_kind": "data_row", "quote": quote}
            elif source.get("document_type") == "pdf":
                page = request.get("page")
                if isinstance(page, int) and not isinstance(page, bool):
                    pages = [(page, content["text"]) for content in source["pages"] if content["page"] == page]
                elif page is None:
                    pages = [(content["page"], content["text"]) for content in source["pages"]]
                else:
                    raise ContractError(f"{ref_id}: PDF page must be an integer")
                matches = [(number, start, end) for number, text in pages for start, end in matching_spans(text, quote)]
                if len(matches) != 1:
                    raise ContractError(f"{ref_id}: quote matches {len(matches)} PDF locations; supply page/unique source text, not the first occurrence")
                number, start, end = matches[0]
                result = {"source_id": source["id"], "locator_kind": "pdf_page", "page": number, "quote": quote, "start_in_page": start, "end_in_page": end}
            else:
                raw = source.get("text")
                if not isinstance(raw, str):
                    raise ContractError(f"{ref_id}: source is not a text layer. Use an actual OCR-derived index or a known data locator")
                matches = matching_spans(raw, quote)
                if len(matches) != 1:
                    raise ContractError(f"{ref_id}: text quote matches {len(matches)} positions; choose a unique quoted sentence")
                start, end = matches[0]
                result = {"source_id": source["id"], "locator_kind": "text_span", "start": start, "end": end, "quote": quote}
            result["original_requested_quote"] = quote
            if isinstance(request.get("display"), str) and normal_text(request["display"]):
                result["display"] = request["display"]
            else:
                result["display"] = f"{source['id']}:{result['locator_kind']}" + (":p." + str(number) if result["locator_kind"] == "pdf_page" else "")
            resolved[ref_id] = result
        def substitute(value, key=None):
            if key == "evidence" and isinstance(value, list):
                if not value or any(not isinstance(ref, str) or ref not in resolved for ref in value):
                    raise ContractError(f"Unknown evidence reference ids in {value}")
                return [resolved[ref] for ref in value]
            if isinstance(value, dict):
                return {key_: substitute(child, key_) for key_, child in value.items()}
            if isinstance(value, list):
                return [substitute(child, key) for child in value]
            return value
        model = read_json(args.model)
        write_json(args.out, substitute(model))
        print(json.dumps({"resolved_evidence": len(resolved), "model": str(args.out)}, ensure_ascii=False))
    except ContractError as error:
        parser.exit(2, f"error: {error}")

if __name__ == "__main__":
    main()
