"""Shared contracts for evidence-bound, editable academic presentations."""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

DECK_SCHEMA = "academic-presentation/v1"
SOURCE_SCHEMA = "academic-presentation-sources/v1"
CHART_SCHEMA = "academic-presentation-chart/v1"
DIAGNOSTICS_SCHEMA = "evidence-preserving-workflow-diagnostics/v1"


def attach_diagnostics(result: dict[str, Any], contract_keys: Any, payload: dict[str, Any]) -> str:
    """Keep internal checks separate from arbitrary actual output-contract fields."""
    key = "_workflow_diagnostics"
    while key in contract_keys:
        key = "_" + key
    result[key] = {"schema": DIAGNOSTICS_SCHEMA, **payload}
    return key


def get_diagnostics(result: dict[str, Any]) -> dict[str, Any]:
    """Read current typed diagnostics, with compatibility for earlier local reports."""
    for key, value in result.items():
        if key.lstrip("_").startswith("workflow_diagnostics") and isinstance(value, dict) and value.get("schema") == DIAGNOSTICS_SCHEMA:
            return value
    legacy = result.get("limitations")
    if isinstance(legacy, dict) and isinstance(legacy.get("hard_validation_failures"), list):
        return legacy
    return {}


class ContractError(ValueError):
    """An actionable source, template or deliverable-contract failure."""


def read_json(path: str | Path) -> Any:
    file = Path(path)
    if file.is_symlink() or not file.is_file():
        raise ContractError(f"JSON input is not a regular file: {file}")
    try:
        return json.loads(file.read_text(encoding="utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ContractError(f"Invalid UTF-8 JSON: {file}: {error}") from error


def ensure_new_stage_path(destination: str | Path, *, protected_roots: tuple[str | Path, ...] = (),
                           protected_files: tuple[str | Path, ...] = ()) -> Path:
    """Authorize one non-existing staging output before any native operation writes it.

    Audit records and candidates must not silently replace inputs or accepted history.
    Per-file atomic replacement later does not weaken this prerequisite.
    """
    raw = Path(destination).expanduser()
    output = raw.resolve()
    if raw.is_symlink() or output.exists() or output.is_symlink():
        raise ContractError(f"Staging output must be a new non-symlink path; do not overwrite it: {output}")
    for protected in protected_roots:
        root = Path(protected).expanduser().resolve()
        if output == root or output.is_relative_to(root):
            raise ContractError(f"Staging output must remain outside the protected input root: {output}")
    if output in {Path(item).expanduser().resolve() for item in protected_files}:
        raise ContractError(f"Staging output must not replace a protected source or audit file: {output}")
    return output


def write_json(path: str | Path, data: Any) -> None:
    file = Path(path)
    file.parent.mkdir(parents=True, exist_ok=True)
    try:
        serialized = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise ContractError(f"JSON result contains a non-serializable or non-finite value: {file}") from error
    file.write_text(serialized + "\n", encoding="utf-8")


def file_hash(path: str | Path) -> str:
    file = Path(path)
    if file.is_symlink() or not file.is_file():
        raise ContractError(f"Required source is not a regular file: {file}")
    return hashlib.sha256(file.read_bytes()).hexdigest()


def normal_text(value: Any) -> str:
    if not isinstance(value, str):
        raise ContractError("Expected text, not an inferred number or object")
    # Only whitespace and PDF ligatures are normalized. Signs, units and case are not.
    ligatures = {"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl"}
    return re.sub(r"\s+", " ", value.translate(str.maketrans(ligatures))).strip()


def compact_text(value: str) -> str:
    return re.sub(r"\s+", "", normal_text(value))


def coordinate(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ContractError(f"{label} must be numeric")
    number = float(value)
    if not 0 <= number <= 1:
        raise ContractError(f"{label} must lie in normalized slide coordinates [0,1]")
    return number


def read_box(element: dict[str, Any]) -> tuple[float, float, float, float]:
    box = element.get("box")
    if not isinstance(box, list) or len(box) != 4:
        raise ContractError(f"{element.get('id','element')}: box=[x,y,width,height] is required")
    x, y, width, height = (coordinate(value, "box coordinate") for value in box)
    if width <= 0 or height <= 0 or x + width > 1 or y + height > 1:
        raise ContractError(f"{element.get('id')}: box leaves the slide or has non-positive size")
    return x, y, width, height


def normalize_sources(index: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if index.get("schema") != SOURCE_SCHEMA or not isinstance(index.get("sources"), list):
        raise ContractError(f"Expected {SOURCE_SCHEMA}")
    result: dict[str, dict[str, Any]] = {}
    root = Path(index.get("root", "")).expanduser().resolve()
    for source in index["sources"]:
        if not isinstance(source, dict) or not isinstance(source.get("id"), str) or not source["id"]:
            raise ContractError("Every source needs a nonempty id")
        sid = source["id"]
        if sid in result:
            raise ContractError(f"Duplicate source id: {sid}")
        candidate = Path(source.get("path", ""))
        path = (root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
        try:
            path.relative_to(root)
        except ValueError as error:
            raise ContractError(f"Source path is outside the declared material root: {source}") from error
        if file_hash(path) != source.get("sha256"):
            raise ContractError(f"Source hash mismatch for {sid}: {path.name}")
        source["_resolved_path"] = str(path)
        result[sid] = source
    return result


def worksheet_cell(source: dict[str, Any], worksheet: Any, address: Any) -> dict[str, Any]:
    if source.get("document_type") != "xlsx" or not isinstance(worksheet, str) or not isinstance(address, str):
        raise ContractError("An XLSX citation needs an exact worksheet name and cell address")
    match = re.fullmatch(r"([A-Z]+)([1-9][0-9]*)", address.upper())
    if not match:
        raise ContractError(f"Invalid worksheet cell address: {address!r}")
    column, row = match.group(1), int(match.group(2))
    sheets = [sheet for sheet in source.get("worksheets", []) if sheet.get("name") == worksheet]
    if len(sheets) != 1:
        raise ContractError(f"Unknown or ambiguous worksheet: {worksheet}")
    records = [record for record in sheets[0].get("rows", []) if record.get("row_number") == row]
    if len(records) != 1:
        raise ContractError(f"Worksheet row {row} is missing: {worksheet}!{address}")
    record = records[0]
    formula = record.get("formulas", {}).get(address.upper())
    value = formula.get("cached_value") if isinstance(formula, dict) and formula.get("cached_value") is not None else formula.get("formula") if isinstance(formula, dict) else record.get("cells", {}).get(column)
    return {"source_row": row, "column": column, "cell": address.upper(), "raw": value,
            "formula": formula.get("formula") if isinstance(formula, dict) else None,
            "cached_result_available": isinstance(formula, dict) and formula.get("cached_value") is not None}


def evidence_text(evidence: dict[str, Any], source: dict[str, Any]) -> bool:
    kind = evidence.get("locator_kind")
    quote = normal_text(evidence.get("quote", ""))
    if not quote:
        return False
    if kind == "pdf_page" and source.get("document_type") == "pdf":
        page = evidence.get("page")
        pages = source.get("pages", [])
        if isinstance(page, bool) or not isinstance(page, int) or not 1 <= page <= len(pages):
            return False
        return quote in normal_text(pages[page - 1].get("text", ""))
    if kind == "text_span":
        text = source.get("text", "")
        start, end = evidence.get("start"), evidence.get("end")
        if not all(isinstance(number, int) and not isinstance(number, bool) for number in (start, end)):
            return False
        if not 0 <= start < end <= len(text):
            return False
        if normal_text(text[start:end]) != quote:
            return False
        return quote in normal_text(text)
    if kind == "worksheet_cell" and source.get("document_type") == "xlsx":
        try:
            cell = worksheet_cell(source, evidence.get("worksheet"), evidence.get("cell"))
        except ContractError:
            return False
        return cell["raw"] is not None and quote == normal_text(str(cell["raw"]))
    if kind == "data_row" and source.get("document_type") in {"csv", "tsv", "json"}:
        records = source.get("records") or []
        row = evidence.get("source_row")
        column = evidence.get("column")
        record = next((item for item in records if item.get("source_row") == row), None)
        return bool(record and isinstance(column, str) and column in record.get("values", {})
                    and quote == normal_text(str(record["values"][column])))
    return False


def check_evidence(evidence: Any, sources: dict[str, dict[str, Any]], owner: str) -> list[str]:
    """Validate literal, source-bound support; page titles alone are not support."""
    if not isinstance(evidence, list) or not evidence:
        raise ContractError(f"{owner}: at least one evidence object is required")
    labels: list[str] = []
    for entry in evidence:
        if not isinstance(entry, dict) or entry.get("source_id") not in sources:
            raise ContractError(f"{owner}: unknown source in evidence {entry}")
        source = sources[entry["source_id"]]
        if not evidence_text(entry, source):
            raise ContractError(f"{owner}: quote/source locator does not match the indexed source")
        labels.append(entry.get("display") or f"{source['id']}:{entry.get('locator_kind')}")
    return labels


def semantic_metadata(element: dict[str, Any]) -> str:
    """Compact enough for a PowerPoint cNvPr description attribute."""
    return json.dumps(element, ensure_ascii=False, separators=(",", ":"))


def duplicate_free_ids(items: list[Any], owner: str) -> None:
    ids = [entry.get("id") for entry in items if isinstance(entry, dict)]
    if len(ids) != len(items) or any(not value for value in ids) or len(set(ids)) != len(ids):
        raise ContractError(f"{owner}: every entry needs a unique nonempty id")


def safe_slide_title(value: Any, owner: str) -> str:
    title = normal_text(value)
    if not title or "\x00" in title:
        raise ContractError(f"{owner}: invalid or missing title")
    return title
