#!/usr/bin/env python3
"""Version native PPTX bytes with verified snapshots and explicit restore reports."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from common import ContractError, file_hash, read_json, write_json
    from native_parts import (
        DIFF_SCHEMA,
        SNAPSHOT_SCHEMA,
        NativePartError,
        compare_snapshots,
        snapshot_presentation,
    )
except ImportError:  # Support package-style importing without changing scripts/.
    from .common import ContractError, file_hash, read_json, write_json
    from .native_parts import (
        DIFF_SCHEMA,
        SNAPSHOT_SCHEMA,
        NativePartError,
        compare_snapshots,
        snapshot_presentation,
    )

REGISTRY_SCHEMA = "evidence-preserving-native-versions/v1"
RECORD_SCHEMA = "evidence-preserving-native-version-record/v1"
RESTORE_SCHEMA = "evidence-preserving-native-restore/v1"
VERSION_ID = re.compile(r"^v[0-9]+-(?:source|change)$")
DEPLOYMENT_PURPOSE = (
    "Versioned candidate custody and exact-snapshot recovery only. A checkpoint "
    "or rollback never overwrites the original source and never promotes bytes "
    "to the final deliverable; the user or agent decides when to deploy them."
)


class VersionError(ContractError):
    """A version registry, source-custody, or restore validation failure."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _resolved(path: str | Path) -> Path:
    return Path(path).expanduser().resolve(strict=False)


def _same_path(left: str | Path, right: str | Path) -> bool:
    return _resolved(left) == _resolved(right)


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def ensure_output_not_source(output: str | Path, sources: list[str | Path]) -> Path:
    """Reject equality with, or placement below, any protected input path."""
    out = _resolved(output)
    for value in sources:
        source = _resolved(value)
        if out == source or _is_within(out, source):
            raise VersionError(f"Output would overwrite or be placed below an input: {out} vs {source}")
    return out


def _ordinary_file(path: str | Path, label: str) -> Path:
    file = Path(path).expanduser()
    try:
        mode = file.lstat().st_mode
    except OSError as error:
        raise VersionError(f"{label} is not accessible: {file}: {error}") from error
    if file.is_symlink() or not stat.S_ISREG(mode):
        raise VersionError(f"{label} must be a regular non-symlink file: {file}")
    return file


def _ordinary_json(path: str | Path, label: str) -> Any:
    _ordinary_file(path, label)
    return read_json(path)


def _safe_write_json(path: str | Path, data: Any, protected: list[str | Path] | None = None) -> Path:
    out = ensure_output_not_source(path, protected or [])
    if out.is_symlink():
        raise VersionError(f"JSON output cannot be a symlink: {out}")
    write_json(out, data)
    return out


def _new_work_root(path: str | Path) -> Path:
    root = Path(path).expanduser()
    if root.is_symlink() or os.path.lexists(root):
        raise VersionError(f"baseline requires a new work directory: {root}")
    try:
        root.mkdir(parents=True, exist_ok=False)
    except OSError as error:
        raise VersionError(f"Cannot create new work directory {root}: {error}") from error
    return root.resolve(strict=True)


def _existing_work_root(path: str | Path) -> Path:
    root = Path(path).expanduser()
    if root.is_symlink() or not root.is_dir():
        raise VersionError(f"versions-root must be an existing non-symlink directory: {root}")
    return root.resolve(strict=True)


def _version_paths(root: Path, version_id: str) -> dict[str, Path]:
    if not VERSION_ID.fullmatch(version_id):
        raise VersionError(f"Unsafe or invalid generated version id: {version_id!r}")
    directory = root / version_id
    return {
        "directory": directory,
        "deck": directory / "presentation.pptx",
        "snapshot": directory / "snapshot.json",
        "diff": directory / "diff.json",
        "record": directory / "record.json",
    }


def _immutable_copy(source: Path, target: Path, protected: list[str | Path]) -> Path:
    target = ensure_output_not_source(target, protected + [source])
    if target.suffix.lower() != ".pptx":
        raise VersionError(f"Version copy must have .pptx suffix: {target}")
    target.parent.mkdir(parents=False, exist_ok=True)
    if os.path.lexists(target):
        raise VersionError(f"Refusing to overwrite version deck: {target}")
    try:
        with source.open("rb") as input_stream, target.open("xb") as output_stream:
            shutil.copyfileobj(input_stream, output_stream)
            output_stream.flush()
            os.fsync(output_stream.fileno())
        if file_hash(source) != file_hash(target):
            raise VersionError(f"Copy hash mismatch: {source} -> {target}")
        target.chmod(0o444)
    except Exception:
        # Do not silently leave a writable partial presentation at the target.
        if target.exists() and target.is_file() and not target.is_symlink():
            target.chmod(0o600)
            target.unlink()
        raise
    return target


def _lineage_from_origins(origins: Any) -> dict[str, str] | None:
    if origins is None:
        return None
    if not isinstance(origins, dict) or "lineage_map" not in origins:
        return None
    lineage = origins["lineage_map"]
    if not isinstance(lineage, dict) or any(not isinstance(key, str) or not isinstance(value, str)
                                           for key, value in lineage.items()):
        raise VersionError("origins lineage_map must be a string-to-string JSON object")
    return lineage


def _registry_path(root: Path) -> Path:
    return root / "versions.json"


def _load_registry(registry_path: str | Path) -> tuple[Path, dict[str, Any]]:
    path = _ordinary_file(registry_path, "Version registry")
    registry = read_json(path)
    if not isinstance(registry, dict) or registry.get("schema") != REGISTRY_SCHEMA:
        raise VersionError("Unsupported or malformed native version registry")
    if not isinstance(registry.get("versions"), list) or not registry["versions"]:
        raise VersionError("Registry has no baseline versions")
    root = path.resolve(strict=True).parent
    recorded_root = registry.get("versions_root")
    if not isinstance(recorded_root, str) or _resolved(recorded_root) != root:
        raise VersionError("Registry versions_root does not match its actual location")
    for entry in registry["versions"]:
        if not isinstance(entry, dict) or not VERSION_ID.fullmatch(str(entry.get("id", ""))):
            raise VersionError("Registry contains an unsafe version id")
        if len(registry["versions"]) != len({entry["id"] for entry in registry["versions"]}):
            raise VersionError("Registry contains duplicate version ids")
    if registry.get("head") not in {entry["id"] for entry in registry["versions"]}:
        raise VersionError("Registry head does not identify a recorded version")
    return root, registry


def _registry_entry(registry: dict[str, Any], version_id: str) -> dict[str, Any]:
    matches = [entry for entry in registry["versions"] if entry["id"] == version_id]
    if len(matches) != 1:
        raise VersionError(f"Unknown or ambiguous version: {version_id}")
    return matches[0]


def _verify_version(root: Path, entry: dict[str, Any]) -> dict[str, Any]:
    version_id = entry["id"]
    paths = _version_paths(root, version_id)
    deck = _ordinary_file(paths["deck"], f"{version_id} presentation")
    if deck.suffix.lower() != ".pptx":
        raise VersionError(f"Version deck is not PPTX: {deck}")
    actual_sha = file_hash(deck)
    if actual_sha != entry.get("deck_sha256"):
        raise VersionError(f"Version deck SHA-256 mismatch for {version_id}")
    stored_snapshot = _ordinary_json(paths["snapshot"], f"{version_id} snapshot")
    if not isinstance(stored_snapshot, dict) or stored_snapshot.get("schema") != SNAPSHOT_SCHEMA:
        raise VersionError(f"Invalid stored native snapshot for {version_id}")
    if stored_snapshot.get("source_sha256") != actual_sha:
        raise VersionError(f"Stored snapshot SHA-256 mismatch for {version_id}")
    lineage = entry.get("lineage_map")
    if lineage is not None and not isinstance(lineage, dict):
        raise VersionError(f"Invalid lineage map for {version_id}")
    fresh = snapshot_presentation(deck, lineage)
    if fresh != stored_snapshot:
        raise VersionError(f"Fresh native snapshot differs from stored snapshot for {version_id}")
    return {"paths": paths, "deck": deck, "snapshot": fresh, "sha256": actual_sha}


def _next_version_id(root: Path, registry: dict[str, Any], kind: str) -> str:
    used = {entry["id"] for entry in registry["versions"]}
    used.update(path.name for path in root.iterdir() if VERSION_ID.fullmatch(path.name))
    numbers = [int(match.group(1)) for version_id in used
               if (match := re.match(r"^v([0-9]+)-", version_id))]
    number = max(numbers, default=-1) + 1
    while f"v{number:03d}-{kind}" in used or os.path.lexists(root / f"v{number:03d}-{kind}"):
        number += 1
    return f"v{number:03d}-{kind}"


def _public_record(record: dict[str, Any]) -> dict[str, Any]:
    result = {key: value for key, value in record.items() if key not in ("origins", "version_id")}
    result["id"] = record["version_id"]
    return result


def baseline(source: str | Path, kind: str, versions_root: str | Path, out: str | Path) -> dict[str, Any]:
    """Create v000-source in a newly created work root without changing source."""
    if kind not in ("starting_deck", "template"):
        raise VersionError("kind must be starting_deck or template")
    source_file = _ordinary_file(source, "Baseline source")
    if source_file.suffix.lower() != ".pptx":
        raise VersionError("Baseline source must be a .pptx file")
    source_path = source_file.resolve(strict=True)
    source_sha_before = file_hash(source_path)
    report_path = ensure_output_not_source(out, [source_path])
    root = _new_work_root(versions_root)
    paths = _version_paths(root, "v000-source")
    if _same_path(paths["deck"], source_path):
        raise VersionError("v000-source presentation target cannot equal source")
    deck = _immutable_copy(source_path, paths["deck"], [source_path])
    # Origin labels are external records only; the source and copied PPTX bytes are identical.
    initial = snapshot_presentation(deck)
    lineage = {slide["native_uid"]: f"{kind}:{slide['slide_id']}" for slide in initial["slides"]}
    snapshot = snapshot_presentation(deck, lineage)
    write_json(paths["snapshot"], snapshot)
    created = _utc_now()
    record = {
        "schema": RECORD_SCHEMA,
        "version_id": "v000-source",
        "parent_version_id": None,
        "kind": kind,
        "reason": "baseline",
        "created_at": created,
        "source_path": str(source_path),
        "source_sha256": source_sha_before,
        "deck_path": str(deck.resolve()),
        "deck_sha256": file_hash(deck),
        "deck_read_only_mode": "0444",
        "snapshot_path": str(paths["snapshot"].resolve()),
        "diff_path": None,
        "lineage_map": lineage,
        "origins": None,
        "deployment": {"purpose": DEPLOYMENT_PURPOSE, "promotes_to_delivery": False},
    }
    write_json(paths["record"], record)
    registry = {
        "schema": REGISTRY_SCHEMA,
        "versions_root": str(root),
        "created_at": created,
        "updated_at": created,
        "head": "v000-source",
        "versions": [_public_record(record)],
    }
    registry_path = _registry_path(root)
    write_json(registry_path, registry)
    if file_hash(source_path) != source_sha_before:
        raise VersionError("Source changed while baseline was being created; do not use this baseline")
    report = {
        "operation": "baseline",
        "record_path": str(paths["record"].resolve()),
        "registry_path": str(registry_path.resolve()),
        "head": registry["head"],
        "source_path": str(source_path),
        "source_sha256": source_sha_before,
        "deck_path": str(deck.resolve()),
        "snapshot_path": str(paths["snapshot"].resolve()),
        "source_overwritten": False,
        "deployment": record["deployment"],
    }
    _safe_write_json(report_path, report, [source_path, deck])
    return report


def checkpoint(
    versions_root: str | Path,
    candidate: str | Path,
    reason: str,
    origins_json: str | Path | None = None,
    report: str | Path | None = None,
) -> dict[str, Any]:
    """Append a candidate copy only when bytes advance or reason is no_change."""
    if not isinstance(reason, str) or not reason.strip():
        raise VersionError("checkpoint reason must be non-empty")
    root = _existing_work_root(versions_root)
    registry_path = _registry_path(root)
    loaded_root, registry = _load_registry(registry_path)
    if loaded_root != root:
        raise VersionError("Registry does not belong to versions-root")
    head_entry = _registry_entry(registry, registry["head"])
    verified_head = _verify_version(root, head_entry)
    candidate_file = _ordinary_file(candidate, "Checkpoint candidate")
    if candidate_file.suffix.lower() != ".pptx":
        raise VersionError("Checkpoint candidate must be a .pptx file")
    candidate_path = candidate_file.resolve(strict=True)
    if not _is_within(candidate_path, root) or candidate_path == root:
        raise VersionError(f"Checkpoint candidate must be inside work root: {candidate_path}")
    candidate_sha = file_hash(candidate_path)
    if candidate_sha == verified_head["sha256"] and reason.strip().casefold() != "no_change":
        raise VersionError("Candidate hash equals head; use the explicit reason 'no_change' to record it")
    origins = _ordinary_json(origins_json, "Origins JSON") if origins_json else None
    lineage = _lineage_from_origins(origins) if origins is not None else head_entry.get("lineage_map")
    # Parse before allocating a version directory, so an invalid candidate does not advance custody.
    candidate_snapshot = snapshot_presentation(candidate_path, lineage)
    diff = compare_snapshots(verified_head["snapshot"], candidate_snapshot)
    version_id = _next_version_id(root, registry, "change")
    paths = _version_paths(root, version_id)
    paths["directory"].mkdir(parents=False, exist_ok=False)
    deck = _immutable_copy(candidate_path, paths["deck"], [candidate_path])
    snapshot = snapshot_presentation(deck, lineage)
    if snapshot["source_sha256"] != candidate_sha or file_hash(candidate_path) != candidate_sha:
        raise VersionError("Candidate changed while checkpoint was being created")
    write_json(paths["snapshot"], snapshot)
    write_json(paths["diff"], diff)
    created = _utc_now()
    record = {
        "schema": RECORD_SCHEMA,
        "version_id": version_id,
        "parent_version_id": registry["head"],
        "kind": "change",
        "reason": reason,
        "created_at": created,
        "source_path": str(candidate_path),
        "source_sha256": candidate_sha,
        "deck_path": str(deck.resolve()),
        "deck_sha256": file_hash(deck),
        "deck_read_only_mode": "0444",
        "snapshot_path": str(paths["snapshot"].resolve()),
        "diff_path": str(paths["diff"].resolve()),
        "lineage_map": lineage,
        "origins": origins,
        "no_change_acknowledged": candidate_sha == verified_head["sha256"],
        "deployment": {"purpose": DEPLOYMENT_PURPOSE, "promotes_to_delivery": False},
    }
    write_json(paths["record"], record)
    registry["versions"].append(_public_record(record))
    registry["head"] = version_id
    registry["updated_at"] = created
    write_json(registry_path, registry)
    result = {
        "operation": "checkpoint",
        "record_path": str(paths["record"].resolve()),
        "registry_path": str(registry_path.resolve()),
        "previous_head": record["parent_version_id"],
        "head": version_id,
        "deck_path": str(deck.resolve()),
        "deck_sha256": record["deck_sha256"],
        "snapshot_path": str(paths["snapshot"].resolve()),
        "diff_path": str(paths["diff"].resolve()),
        "diff_schema": DIFF_SCHEMA,
        "no_change_acknowledged": record["no_change_acknowledged"],
        "candidate_overwritten": False,
        "deployment": record["deployment"],
    }
    if report is not None:
        result["report_path"] = str(_resolved(report))
        _safe_write_json(report, result, [candidate_path, deck, verified_head["deck"]])
    return result


def rollback(registry: str | Path, to_version: str, out: str | Path, report: str | Path) -> dict[str, Any]:
    """Restore exact bytes from a specified verified version, never reverse-edit XML."""
    root, registry_data = _load_registry(registry)
    entry = _registry_entry(registry_data, to_version)
    verified = _verify_version(root, entry)
    all_inputs = [verified["deck"]]
    all_inputs.append(entry.get("source_path", verified["deck"]))
    for version_entry in registry_data["versions"]:
        paths = _version_paths(root, version_entry["id"])
        all_inputs.extend([paths["deck"], version_entry.get("source_path", paths["deck"])])
    output = ensure_output_not_source(out, all_inputs)
    report_path = ensure_output_not_source(report, all_inputs + [output])
    if output.suffix.lower() != ".pptx":
        raise VersionError("Rollback --out must be a .pptx candidate path")
    if os.path.lexists(output):
        raise VersionError(f"Rollback refuses to overwrite an existing path: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        with verified["deck"].open("rb") as input_stream, output.open("xb") as output_stream:
            shutil.copyfileobj(input_stream, output_stream)
            output_stream.flush()
            os.fsync(output_stream.fileno())
    except OSError as error:
        raise VersionError(f"Cannot write rollback candidate {output}: {error}") from error
    restored_sha = file_hash(output)
    if restored_sha != verified["sha256"]:
        raise VersionError("Rollback output SHA-256 does not match requested version")
    restored_snapshot = snapshot_presentation(output, entry.get("lineage_map"))
    if restored_snapshot["slides"] != verified["snapshot"]["slides"] or restored_snapshot["package_parts"] != verified["snapshot"]["package_parts"]:
        raise VersionError("Rollback output native snapshot does not match requested version")
    result = {
        "schema": RESTORE_SCHEMA,
        "operation": "rollback",
        "method": "exact copy from the requested verified version snapshot; not reverse editing",
        "registry_path": str(_resolved(registry)),
        "requested_version": to_version,
        "source_version_deck": str(verified["deck"].resolve()),
        "source_version_sha256": verified["sha256"],
        "candidate_path": str(output.resolve()),
        "candidate_sha256": restored_sha,
        "snapshot_verified_before_restore": True,
        "restored_native_snapshot_verified": True,
        "slide_uid_order": restored_snapshot["slide_uid_order"],
        "registry_head_changed": False,
        "promoted_to_delivery": False,
        "deployment": {"purpose": DEPLOYMENT_PURPOSE, "promotes_to_delivery": False},
    }
    result["report_path"] = str(report_path)
    _safe_write_json(report_path, result, all_inputs + [output])
    return result


def selection_view(registry: str | Path, version_id: str, out: str | Path, input_root: str | Path = "/input") -> dict[str, Any]:
    """Bind an existing verified version and its ancestry without changing the real registry or promoting a file."""
    root, data = _load_registry(registry)
    selected = _registry_entry(data, version_id)
    by_id = {entry["id"]: entry for entry in data["versions"]}
    ancestry, visited = [], set()
    current = selected
    while True:
        if current["id"] in visited:
            raise VersionError("Version ancestry contains a cycle")
        visited.add(current["id"])
        ancestry.append(current)
        parent = current.get("parent_version_id")
        if parent is None:
            if current["id"] != data["versions"][0]["id"]:
                raise VersionError("Non-baseline version has no recorded parent")
            break
        if parent not in by_id:
            raise VersionError(f"Version parent is missing: {parent}")
        current = by_id[parent]
    ancestry.reverse()
    protected = [registry]
    for entry in ancestry:
        _verify_version(root, entry)
        for path in _version_paths(root, entry["id"]).values():
            protected.append(path)
        if entry.get("source_path"):
            protected.append(entry["source_path"])
    output = ensure_output_not_source(out, protected)
    if output.suffix.lower() != ".json":
        raise VersionError("Selection view must be a .json file")
    protected_root = _resolved(input_root)
    if output == protected_root or output.is_relative_to(protected_root):
        raise VersionError("Selection view must not be written under the actual input root")
    view = {key: value for key, value in data.items() if key not in {"versions", "head", "schema"}}
    view.update({"schema": "evidence-preserving-delivery-version-view/v1", "versions": ancestry, "head": version_id,
                 "selection": {"original_registry": str(_resolved(registry)), "original_registry_sha256": file_hash(registry),
                               "original_head": data["head"], "selected_version": version_id,
                               "all_selected_ancestry_verified": True, "promoted_to_delivery": False}})
    if os.path.lexists(output):
        raise VersionError("Selection view must be a new file; do not overwrite the registry or an accepted view")
    _safe_write_json(output, view, protected)
    return {"view_path": str(output), "selected_version": version_id,
            "selected_deck_sha256": selected["deck_sha256"], "parent_registry_changed": False,
            "promoted_to_delivery": False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    base = subparsers.add_parser("baseline")
    base.add_argument("--source", required=True)
    base.add_argument("--kind", required=True, choices=("starting_deck", "template"))
    base.add_argument("--versions-root", required=True)
    base.add_argument("--out", required=True)
    check = subparsers.add_parser("checkpoint")
    check.add_argument("--versions-root", required=True)
    check.add_argument("--candidate", required=True)
    check.add_argument("--reason", required=True)
    check.add_argument("--origins-json")
    check.add_argument("--report", required=True)
    restore = subparsers.add_parser("rollback")
    restore.add_argument("--registry", required=True)
    restore.add_argument("--to-version", required=True)
    restore.add_argument("--out", required=True)
    restore.add_argument("--report", required=True)
    view = subparsers.add_parser("view", help="Create a read-only delivery view for an already validated version")
    view.add_argument("--registry", required=True)
    view.add_argument("--version-id", required=True)
    view.add_argument("--out", required=True)
    view.add_argument("--input-root", default="/input")
    args = parser.parse_args()
    try:
        if args.command == "baseline":
            result = baseline(args.source, args.kind, args.versions_root, args.out)
        elif args.command == "checkpoint":
            result = checkpoint(args.versions_root, args.candidate, args.reason,
                                args.origins_json, args.report)
        elif args.command == "rollback":
            result = rollback(args.registry, args.to_version, args.out, args.report)
        else:
            result = selection_view(args.registry, args.version_id, args.out, args.input_root)
        # record_path is intentionally explicit for machine-readable custody chains.
        print(json.dumps(result, ensure_ascii=False))
    except (ContractError, OSError) as error:
        parser.exit(2, f"error: {error}")


if __name__ == "__main__":
    main()
