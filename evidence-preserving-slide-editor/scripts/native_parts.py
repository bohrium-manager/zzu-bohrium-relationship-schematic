#!/usr/bin/env python3
"""Read-only native PPTX/OPC inventory and identity-based snapshot comparison.

No function in this module writes to the presentation package.  In particular,
notes are read from existing notesSlide XML only; python-pptx is not used to
materialize absent notes slides.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import posixpath
import re
import stat
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, Mapping
from urllib.parse import unquote, urlsplit

from lxml import etree

try:
    from common import ContractError, read_json, write_json
except ImportError:  # Support package-style importing without changing scripts/.
    from .common import ContractError, read_json, write_json

PML = "http://schemas.openxmlformats.org/presentationml/2006/main"
DML = "http://schemas.openxmlformats.org/drawingml/2006/main"
ODREL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKGREL = "http://schemas.openxmlformats.org/package/2006/relationships"
MATH = "http://schemas.openxmlformats.org/officeDocument/2006/math"
NS = {"p": PML, "a": DML, "r": ODREL, "pr": PKGREL}
SNAPSHOT_SCHEMA = "evidence-preserving-native-snapshot/v1"
DIFF_SCHEMA = "evidence-preserving-native-diff/v1"
DEPLOYMENT_PURPOSE = (
    "Evidence inventory and candidate-version comparison only. This module does "
    "not promote a candidate to a delivered presentation; a user or agent must "
    "make that deployment decision after validation."
)
REJECT_FULL_TEXT = "full text editing shall be rejected"
DEFER_FULL_TEXT = "plain-text candidate only; editing is deferred to the editing module"


class NativePartError(ContractError):
    """A corrupt, unsafe, ambiguous, or unsupported native package contract."""


def _regular_file(path: str | Path, label: str = "PPTX input") -> Path:
    file = Path(path).expanduser()
    try:
        mode = file.lstat().st_mode
    except OSError as error:
        raise NativePartError(f"{label} is not accessible: {file}: {error}") from error
    if file.is_symlink() or not stat.S_ISREG(mode):
        raise NativePartError(f"{label} must be a regular file and not a symlink: {file}")
    return file


def file_sha256(path: str | Path) -> str:
    """Hash an actual regular file, rejecting symlink inputs."""
    return hashlib.sha256(_regular_file(path).read_bytes()).hexdigest()


def _safe_member_name(name: str) -> str:
    if not name or "\x00" in name or "\\" in name or name.startswith("/"):
        raise NativePartError(f"Unsafe OPC member path: {name!r}")
    if re.match(r"^[A-Za-z]:", name):
        raise NativePartError(f"Unsafe OPC member path: {name!r}")
    parts = PurePosixPath(name).parts
    if any(part in ("", ".", "..") for part in parts):
        raise NativePartError(f"Unsafe OPC member path: {name!r}")
    return name


def _source_for_rels(rels_name: str) -> str:
    if rels_name == "_rels/.rels":
        return ""
    marker = "/_rels/"
    if marker not in rels_name or not rels_name.endswith(".rels"):
        raise NativePartError(f"Unrecognized relationship part location: {rels_name}")
    prefix, leaf = rels_name.rsplit(marker, 1)
    return f"{prefix}/{leaf[:-5]}"


def _rels_name_for_source(source: str) -> str:
    if not source:
        return "_rels/.rels"
    directory, leaf = posixpath.split(source)
    return f"{directory}/_rels/{leaf}.rels" if directory else f"_rels/{leaf}.rels"


def _resolve_target(source_part: str, target: str) -> str:
    """Resolve an internal OPC URI target to a validated ZIP member name."""
    if not target or "\x00" in target or "\\" in target:
        raise NativePartError(f"Unsafe relationship target from {source_part or '/'}: {target!r}")
    split = urlsplit(target)
    if split.scheme or split.netloc:
        raise NativePartError(f"Internal relationship target is not a part URI: {target!r}")
    target_path = unquote(split.path)
    if not target_path:
        raise NativePartError(f"Internal relationship has no target part: {target!r}")
    if target_path.startswith("/"):
        resolved = posixpath.normpath(target_path.lstrip("/"))
    else:
        resolved = posixpath.normpath(posixpath.join(posixpath.dirname(source_part), target_path))
    if resolved in ("", ".") or resolved == ".." or resolved.startswith("../"):
        raise NativePartError(f"Relationship target escapes package root: {target!r}")
    return _safe_member_name(resolved)


def _xml_parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False,
                           huge_tree=False, remove_blank_text=False)


def _parse_xml(data: bytes, name: str) -> etree._Element:
    try:
        parser = _xml_parser()
        root = etree.fromstring(data, parser=parser)
        if root.getroottree().docinfo.doctype:
            raise NativePartError(f"DTD is not accepted in OPC XML: {name}")
        return root
    except (etree.XMLSyntaxError, ValueError) as error:
        raise NativePartError(f"Malformed XML part {name}: {error}") from error


def _canonical_xml(root: etree._Element, name: str) -> bytes:
    try:
        return etree.tostring(root, method="c14n", exclusive=False, with_comments=True)
    except (etree.LxmlError, ValueError) as error:
        raise NativePartError(f"Cannot canonicalize XML part {name}: {error}") from error


def _text_from_body(body: etree._Element | None) -> str:
    if body is None:
        return ""
    paragraphs = []
    for paragraph in body.findall("a:p", NS):
        tokens: list[str] = []
        for element in paragraph.iter():
            if element.tag == f"{{{DML}}}t":
                tokens.append(element.text or "")
            elif element.tag == f"{{{DML}}}br":
                tokens.append("\n")
            elif element.tag == f"{{{DML}}}tab":
                tokens.append("\t")
        paragraphs.append("".join(tokens))
    return "\n".join(paragraphs)


def _all_text(element: etree._Element) -> str:
    return "".join(node.text or "" for node in element.iter(f"{{{DML}}}t"))


def _geometry(transform: etree._Element | None, group: bool = False) -> dict[str, Any] | None:
    if transform is None:
        return None
    result: dict[str, Any] = {
        "x": None, "y": None, "width": None, "height": None,
        "rotation": transform.get("rot"), "flip_horizontal": transform.get("flipH"),
        "flip_vertical": transform.get("flipV"), "units": "EMU",
    }
    off = transform.find("a:off", NS)
    ext = transform.find("a:ext", NS)
    if off is not None:
        result["x"] = int(off.get("x", "0"))
        result["y"] = int(off.get("y", "0"))
    if ext is not None:
        result["width"] = int(ext.get("cx", "0"))
        result["height"] = int(ext.get("cy", "0"))
    if group:
        child_off = transform.find("a:chOff", NS)
        child_ext = transform.find("a:chExt", NS)
        result["child_offset"] = (
            {"x": int(child_off.get("x", "0")), "y": int(child_off.get("y", "0"))}
            if child_off is not None else None
        )
        result["child_extent"] = (
            {"width": int(child_ext.get("cx", "0")), "height": int(child_ext.get("cy", "0"))}
            if child_ext is not None else None
        )
    return result


def _shape_inventory(shape: etree._Element, position: int) -> dict[str, Any]:
    shape_type = etree.QName(shape).localname
    c_nv_pr = shape.find(".//p:cNvPr", NS)
    if c_nv_pr is None:
        raise NativePartError(f"Shape at position {position} has no p:cNvPr identity")
    raw_id = c_nv_pr.get("id")
    if raw_id is None:
        raise NativePartError(f"Shape at position {position} has no persistent shape id")
    try:
        shape_id: int | str = int(raw_id)
    except ValueError:
        shape_id = raw_id
    body = shape.find("p:txBody", NS)
    ph = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
    placeholder = None if ph is None else {"index": ph.get("idx"), "type": ph.get("type", "body"),
                                            "orientation": ph.get("orient"), "size": ph.get("sz")}
    transform_paths = {
        "sp": "p:spPr/a:xfrm", "pic": "p:spPr/a:xfrm",
        "cxnSp": "p:spPr/a:xfrm", "graphicFrame": "p:xfrm",
        "grpSp": "p:grpSpPr/a:xfrm",
    }
    transform = shape.find(transform_paths.get(shape_type, ""), NS) if shape_type in transform_paths else None
    reasons: list[str] = []
    if shape.find(".//m:oMath", {"m": MATH}) is not None or shape.find(".//m:oMathPara", {"m": MATH}) is not None:
        reasons.append("formula")
    for graphic_data in shape.findall(".//a:graphicData", NS):
        reasons.append(f"graphicData:{graphic_data.get('uri', 'unknown')}")
    complex_content = shape.xpath(
        ".//p:oleObj | .//p:video | .//p:audio | .//p:control | "
        ".//*[local-name()='AlternateContent'] | .//*[local-name()='contentPart']",
        namespaces={"p": PML},
    )
    if complex_content:
        reasons.append("embedded or alternate content")
    if shape_type != "sp" or body is None:
        reasons.append(f"non-plain-text shape type: {shape_type}")
    unique_reasons = list(dict.fromkeys(reasons))
    return {
        "position": position,
        "shape_id": shape_id,
        "name": c_nv_pr.get("name", ""),
        "type": shape_type,
        "placeholder": placeholder,
        "text": _text_from_body(body) if body is not None else _all_text(shape),
        "geometry": _geometry(transform, group=shape_type == "grpSp"),
        "geometry_source": "shape XML transform; no layout inheritance inferred",
        "full_text_editing_allowed": not unique_reasons,
        "full_text_editing_policy": DEFER_FULL_TEXT if not unique_reasons else REJECT_FULL_TEXT,
        "complex_content_reasons": unique_reasons,
    }


def _shapes(slide_root: etree._Element) -> list[dict[str, Any]]:
    tree = slide_root.find("p:cSld/p:spTree", NS)
    if tree is None:
        raise NativePartError("Slide has no p:cSld/p:spTree")
    kinds = {f"{{{PML}}}{name}" for name in ("sp", "pic", "graphicFrame", "cxnSp", "grpSp")}
    records = [_shape_inventory(child, index) for index, child in enumerate(
        (node for node in tree if node.tag in kinds), 1)]
    ids = [str(record["shape_id"]) for record in records]
    if len(ids) != len(set(ids)):
        raise NativePartError("Duplicate shape ids make text comparison ambiguous")
    return records


def _relation_records(
    archive: zipfile.ZipFile, members: set[str], roots: dict[str, etree._Element]
) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    for name in sorted(members):
        if not name.endswith(".rels"):
            continue
        source = _source_for_rels(name)
        if source and source not in members:
            raise NativePartError(f"Relationship part has no source part: {name} -> {source}")
        root = roots[name]
        if etree.QName(root).localname != "Relationships" or etree.QName(root).namespace != PKGREL:
            raise NativePartError(f"Relationship part has wrong root element: {name}")
        records = []
        seen_ids: set[str] = set()
        for relation in root.findall(f"{{{PKGREL}}}Relationship"):
            rel_id = relation.get("Id")
            target = relation.get("Target")
            rel_type = relation.get("Type")
            if not rel_id or rel_id in seen_ids or not target or not rel_type:
                raise NativePartError(f"Invalid or duplicate relationship in {name}")
            seen_ids.add(rel_id)
            target_mode = relation.get("TargetMode", "Internal")
            if target_mode not in ("Internal", "External"):
                raise NativePartError(f"Unknown TargetMode {target_mode!r} in {name}")
            resolved = _resolve_target(source, target) if target_mode == "Internal" else None
            if resolved is not None and resolved not in members:
                raise NativePartError(f"Missing relationship target: {name} {rel_id} -> {resolved}")
            records.append({
                "rId": rel_id, "type": rel_type,
                "type_name": rel_type.rstrip("/").rsplit("/", 1)[-1],
                "target": target, "target_mode": target_mode,
                "target_partname": resolved, "rels_partname": name,
                "source_partname": source or None,
            })
        result[source] = records
    return result


def _part_hashes(archive: zipfile.ZipFile, members: list[str], roots: dict[str, etree._Element]) -> dict[str, dict[str, Any]]:
    hashes: dict[str, dict[str, Any]] = {}
    for name in sorted(members):
        data = archive.read(name)
        raw_sha = hashlib.sha256(data).hexdigest()
        if name in roots:
            logical_sha = hashlib.sha256(_canonical_xml(roots[name], name)).hexdigest()
            method = "xml-c14n-with-comments"
        else:
            logical_sha = raw_sha
            method = "binary-or-nonxml-raw-sha256"
        hashes[name] = {"raw_sha256": raw_sha, "logical_sha256": logical_sha,
                        "canonicalization": method, "size": len(data)}
    return hashes


def _relations_by_type(relations: list[dict[str, Any]], type_name: str) -> list[dict[str, Any]]:
    return [relation for relation in relations if relation["type_name"] == type_name]


def _notes_inventory(
    notes_part: str,
    slide_part: str,
    roots: dict[str, etree._Element],
    relationships: dict[str, list[dict[str, Any]]],
    part_hashes: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    root = roots.get(notes_part)
    if root is None or root.tag != f"{{{PML}}}notes":
        raise NativePartError(f"Notes target is not a real p:notes part: {notes_part}")
    relations = relationships.get(notes_part, [])
    back_links = _relations_by_type(relations, "slide")
    if len(back_links) != 1 or back_links[0]["target_partname"] != slide_part:
        raise NativePartError(f"Notes slide does not link back to its owning slide: {notes_part}")
    body_placeholders = []
    for shape in root.findall("p:cSld/p:spTree/p:sp", NS):
        placeholder = shape.find("p:nvSpPr/p:nvPr/p:ph", NS)
        if placeholder is not None and placeholder.get("type", "body") == "body":
            body_placeholders.append({
                "shape_id": shape.find("p:nvSpPr/p:cNvPr", NS).get("id"),
                "placeholder_index": placeholder.get("idx"),
                "text": _text_from_body(shape.find("p:txBody", NS)),
            })
    return {
        "present": True,
        "partname": notes_part,
        "rels_partname": _rels_name_for_source(notes_part),
        "xml_raw_sha256": part_hashes[notes_part]["raw_sha256"],
        "xml_logical_sha256": part_hashes[notes_part]["logical_sha256"],
        "rels_raw_sha256": part_hashes.get(_rels_name_for_source(notes_part), {}).get("raw_sha256"),
        "rels_logical_sha256": part_hashes.get(_rels_name_for_source(notes_part), {}).get("logical_sha256"),
        "body_text": "\n".join(record["text"] for record in body_placeholders),
        "body_placeholders": body_placeholders,
        "relations": relations,
        "notes_master_targets": [r["target_partname"] for r in _relations_by_type(relations, "notesMaster")],
        "semantics": "Only body placeholders on this notesSlide contribute to body_text; notesMaster text is excluded.",
    }


def snapshot_presentation(path: str | Path, lineage_map: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Return a deterministic, read-only OPC snapshot keyed by persistent slide ids.

    ``lineage_map`` keys may be ``native:<slide_id>`` or the decimal slide id;
    values are explicit stable UIDs.  Without an entry the UID is ``native:<id>``.
    The map is metadata input only and is never injected into presentation XML.
    """
    source = _regular_file(path)
    if source.suffix.lower() != ".pptx":
        raise NativePartError(f"Expected a .pptx file: {source}")
    resolved_source = source.resolve(strict=True)
    data = source.read_bytes()
    source_sha = hashlib.sha256(data).hexdigest()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            names = [info.filename for info in infos if not info.is_dir()]
            if len(names) != len(set(names)):
                raise NativePartError("Duplicate OPC member names are not accepted")
            for info in infos:
                _safe_member_name(info.filename.rstrip("/") if info.is_dir() else info.filename)
            if archive.testzip() is not None:
                raise NativePartError("PPTX ZIP CRC/integrity check failed")
            members = set(names)
            required = {"[Content_Types].xml", "_rels/.rels", "ppt/presentation.xml",
                        "ppt/_rels/presentation.xml.rels"}
            missing = required - members
            if missing:
                raise NativePartError(f"Incomplete PPTX package; missing: {sorted(missing)}")
            roots: dict[str, etree._Element] = {}
            for name in sorted(members):
                archive.getinfo(name)  # Also rejects an inconsistent central directory.
                if name.endswith(".xml") or name.endswith(".rels") or name == "[Content_Types].xml":
                    roots[name] = _parse_xml(archive.read(name), name)
            relationships = _relation_records(archive, members, roots)
            part_hashes = _part_hashes(archive, sorted(members), roots)
            presentation_part = "ppt/presentation.xml"
            presentation = roots[presentation_part]
            if presentation.tag != f"{{{PML}}}presentation":
                raise NativePartError("ppt/presentation.xml does not have a p:presentation root")
            presentation_relations = relationships.get(presentation_part, [])
            by_rid = {record["rId"]: record for record in presentation_relations}
            slide_id_list = presentation.find("p:sldIdLst", NS)
            slide_id_nodes = slide_id_list.findall("p:sldId", NS) if slide_id_list is not None else []
            slides: list[dict[str, Any]] = []
            used_native_ids: set[str] = set()
            used_uids: set[str] = set()
            used_parts: set[str] = set()
            for ordinal, slide_id_node in enumerate(slide_id_nodes, 1):
                native_id = slide_id_node.get("id")
                rid = slide_id_node.get(f"{{{ODREL}}}id")
                if not native_id or native_id in used_native_ids or not rid:
                    raise NativePartError("Missing or duplicate persistent p:sldId identity")
                relation = by_rid.get(rid)
                if relation is None or relation["target_mode"] != "Internal" or relation["type_name"] != "slide":
                    raise NativePartError(f"Slide id {native_id} has no valid internal slide relationship {rid}")
                slide_part = relation["target_partname"]
                if slide_part in used_parts or slide_part not in roots or roots[slide_part].tag != f"{{{PML}}}sld":
                    raise NativePartError(f"Slide id {native_id} has duplicate or non-p:sld target: {slide_part}")
                used_native_ids.add(native_id)
                used_parts.add(slide_part)
                native_uid = f"native:{native_id}"
                explicit_uid = None
                if lineage_map is not None:
                    explicit_uid = lineage_map.get(native_uid, lineage_map.get(native_id))
                uid = explicit_uid if explicit_uid is not None else native_uid
                if not isinstance(uid, str) or not uid.strip() or uid in used_uids:
                    raise NativePartError(f"Invalid or duplicate lineage UID for slide id {native_id}: {uid!r}")
                used_uids.add(uid)
                slide_relations = relationships.get(slide_part, [])
                layout_targets = [r["target_partname"] for r in _relations_by_type(slide_relations, "slideLayout")]
                notes_relations = [r for r in _relations_by_type(slide_relations, "notesSlide")
                                   if r["target_mode"] == "Internal"]
                if len(notes_relations) > 1:
                    raise NativePartError(f"Slide has multiple notesSlide relationships: {slide_part}")
                notes_part = notes_relations[0]["target_partname"] if notes_relations else None
                notes = (_notes_inventory(notes_part, slide_part, roots, relationships, part_hashes)
                         if notes_part else {
                             "present": False, "partname": None, "rels_partname": None,
                             "body_text": "", "body_placeholders": [], "relations": [],
                             "notes_master_targets": [],
                             "semantics": "No existing notesSlide relationship; no notes part was created.",
                         })
                rels_part = _rels_name_for_source(slide_part)
                slides.append({
                    "ordinal": ordinal,
                    "uid": uid,
                    "native_uid": native_uid,
                    "slide_id": int(native_id) if native_id.isdecimal() else native_id,
                    "rId": rid,
                    "partname": slide_part,
                    "rels_partname": rels_part,
                    "xml_raw_sha256": part_hashes[slide_part]["raw_sha256"],
                    "xml_logical_sha256": part_hashes[slide_part]["logical_sha256"],
                    "rels_raw_sha256": part_hashes.get(rels_part, {}).get("raw_sha256"),
                    "rels_logical_sha256": part_hashes.get(rels_part, {}).get("logical_sha256"),
                    "layout_partnames": layout_targets,
                    "layout_partname": layout_targets[0] if len(layout_targets) == 1 else None,
                    "relations": slide_relations,
                    "shapes": _shapes(roots[slide_part]),
                    "notes": notes,
                    "mapping_semantics": "Order comes from p:sldIdLst/r:id resolution, never from slideN.xml numbering.",
                })
            size = presentation.find("p:sldSz", NS)
            dimensions = ({"width": int(size.get("cx")), "height": int(size.get("cy")), "units": "EMU"}
                          if size is not None and size.get("cx") and size.get("cy") else None)
            return {
                "schema": SNAPSHOT_SCHEMA,
                "source": str(resolved_source),
                "source_sha256": source_sha,
                "deployment": {"purpose": DEPLOYMENT_PURPOSE, "promotes_to_delivery": False},
                "presentation": {
                    "partname": presentation_part,
                    "rels_partname": "ppt/_rels/presentation.xml.rels",
                    "dimensions": dimensions,
                    "relations": presentation_relations,
                    "order_semantics": "p:presentation/p:sldIdLst sequence plus r:id targets",
                },
                "slide_uid_order": [slide["uid"] for slide in slides],
                "slides": slides,
                "package_parts": part_hashes,
                "relationships": relationships,
                "limits": [
                    "Canonical XML hashes distinguish logical XML changes from raw serialization changes; they do not render slides.",
                    "Formula, chart, diagram, OLE, media, table, group and other complex content is inventoried, not flattened for full-text editing.",
                    "Absent notes remain absent; this audit never calls python-pptx notes_slide creation APIs.",
                ],
            }
    except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, OSError, KeyError) as error:
        raise NativePartError(f"Invalid or unreadable PPTX package {source}: {error}") from error


def snapshot_pptx(path: str | Path, lineage_map: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Alias for callers that name the input format explicitly."""
    return snapshot_presentation(path, lineage_map)


def _by_uid(snapshot: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if snapshot.get("schema") != SNAPSHOT_SCHEMA or not isinstance(snapshot.get("slides"), list):
        raise NativePartError("Not a supported native snapshot")
    result = {}
    for slide in snapshot["slides"]:
        uid = slide.get("uid")
        if not isinstance(uid, str) or uid in result:
            raise NativePartError("Snapshot has a missing or duplicate slide UID")
        result[uid] = slide
    return result


def _raw_archive_different(before: dict[str, Any], after: dict[str, Any]) -> bool:
    before_sha = before.get("source_sha256")
    after_sha = after.get("source_sha256")
    if isinstance(before_sha, str) and isinstance(after_sha, str):
        return before_sha != after_sha
    before_parts = before.get("package_parts", {})
    after_parts = after.get("package_parts", {})
    return {name: value.get("raw_sha256") for name, value in before_parts.items()} != {
        name: value.get("raw_sha256") for name, value in after_parts.items()
    }


def compare_snapshots(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Compare native identities and logical parts, not slide filenames or ZIP times."""
    left, right = _by_uid(before), _by_uid(after)
    before_order = [uid for uid in before.get("slide_uid_order", []) if uid in left]
    after_order = [uid for uid in after.get("slide_uid_order", []) if uid in right]
    if len(before_order) != len(left) or len(after_order) != len(right):
        before_order = [slide["uid"] for slide in before["slides"]]
        after_order = [slide["uid"] for slide in after["slides"]]
    added = [uid for uid in after_order if uid not in left]
    removed = [uid for uid in before_order if uid not in right]
    common_before = [uid for uid in before_order if uid in right]
    common_after = [uid for uid in after_order if uid in left]
    reordered = [] if common_before == common_after else [
        {"uid": uid, "before_ordinal": left[uid]["ordinal"], "after_ordinal": right[uid]["ordinal"]}
        for uid in common_after
    ]
    text_changes: list[dict[str, Any]] = []
    notes_changes: list[dict[str, Any]] = []
    layout_changes: list[dict[str, Any]] = []
    native_part_changes: list[dict[str, Any]] = []

    for uid in common_after:
        old, new = left[uid], right[uid]
        old_shapes = {str(shape["shape_id"]): shape for shape in old.get("shapes", [])}
        new_shapes = {str(shape["shape_id"]): shape for shape in new.get("shapes", [])}
        for shape_id in sorted(set(old_shapes) | set(new_shapes)):
            old_shape, new_shape = old_shapes.get(shape_id), new_shapes.get(shape_id)
            if old_shape is None:
                text_changes.append({"uid": uid, "native_uid": new["native_uid"], "shape_id": shape_id,
                                     "shape_name": new_shape["name"], "change": "shape_added",
                                     "before_text": None, "after_text": new_shape["text"]})
            elif new_shape is None:
                text_changes.append({"uid": uid, "native_uid": old["native_uid"], "shape_id": shape_id,
                                     "shape_name": old_shape["name"], "change": "shape_removed",
                                     "before_text": old_shape["text"], "after_text": None})
            elif old_shape["text"] != new_shape["text"]:
                text_changes.append({"uid": uid, "native_uid": old["native_uid"], "shape_id": shape_id,
                                     "shape_name": new_shape["name"], "change": "text_changed",
                                     "before_text": old_shape["text"], "after_text": new_shape["text"]})
        old_notes, new_notes = old.get("notes", {}), new.get("notes", {})
        if old_notes.get("body_text", "") != new_notes.get("body_text", "") or old_notes.get("present") != new_notes.get("present"):
            notes_changes.append({"uid": uid, "native_uid": old["native_uid"],
                                  "before_partname": old_notes.get("partname"),
                                  "after_partname": new_notes.get("partname"),
                                  "before_present": old_notes.get("present", False),
                                  "after_present": new_notes.get("present", False),
                                  "before_text": old_notes.get("body_text", ""),
                                  "after_text": new_notes.get("body_text", "")})
        if old.get("layout_partnames", []) != new.get("layout_partnames", []):
            layout_changes.append({"uid": uid, "native_uid": old["native_uid"],
                                   "before": old.get("layout_partnames", []),
                                   "after": new.get("layout_partnames", [])})
        part_pairs = [("slide_xml", old.get("xml_logical_sha256"), new.get("xml_logical_sha256"),
                       old.get("partname"), new.get("partname")),
                      ("slide_rels", old.get("rels_logical_sha256"), new.get("rels_logical_sha256"),
                       old.get("rels_partname"), new.get("rels_partname")),
                      ("notes_xml", old_notes.get("xml_logical_sha256"), new_notes.get("xml_logical_sha256"),
                       old_notes.get("partname"), new_notes.get("partname")),
                      ("notes_rels", old_notes.get("rels_logical_sha256"), new_notes.get("rels_logical_sha256"),
                       old_notes.get("rels_partname"), new_notes.get("rels_partname"))]
        for semantic, old_hash, new_hash, old_part, new_part in part_pairs:
            if old_hash != new_hash or old_part != new_part:
                native_part_changes.append({"uid": uid, "native_uid": old["native_uid"],
                                            "semantic_part": semantic, "before_partname": old_part,
                                            "after_partname": new_part, "before_logical_sha256": old_hash,
                                            "after_logical_sha256": new_hash})

    before_parts = before.get("package_parts")
    after_parts = after.get("package_parts")
    if not isinstance(before_parts, dict) or not isinstance(after_parts, dict):
        raise NativePartError("Snapshots need complete package_parts hashes")
    package_part_changes = []
    serialization_changes = []
    for name in sorted(set(before_parts) | set(after_parts)):
        old, new = before_parts.get(name), after_parts.get(name)
        if old is None:
            package_part_changes.append({"partname": name, "change": "added",
                                         "after_logical_sha256": new["logical_sha256"]})
        elif new is None:
            package_part_changes.append({"partname": name, "change": "removed",
                                         "before_logical_sha256": old["logical_sha256"]})
        else:
            if old["logical_sha256"] != new["logical_sha256"]:
                package_part_changes.append({"partname": name, "change": "logical_changed",
                                             "before_logical_sha256": old["logical_sha256"],
                                             "after_logical_sha256": new["logical_sha256"]})
            if old.get("raw_sha256") != new.get("raw_sha256"):
                serialization_changes.append({"partname": name,
                                              "before_raw_sha256": old.get("raw_sha256"),
                                              "after_raw_sha256": new.get("raw_sha256"),
                                              "logical_changed": old["logical_sha256"] != new["logical_sha256"]})
    semantic_change = any((added, removed, reordered, text_changes, notes_changes,
                           layout_changes, native_part_changes, package_part_changes))
    raw_different = _raw_archive_different(before, after)
    serialization_only = raw_different and not semantic_change
    return {
        "schema": DIFF_SCHEMA,
        "deployment": {"purpose": DEPLOYMENT_PURPOSE, "promotes_to_delivery": False},
        "identity_basis": "explicit lineage UID, otherwise native:<persistent p:sldId id>; part filenames are not identities",
        "before_source_sha256": before.get("source_sha256"),
        "after_source_sha256": after.get("source_sha256"),
        "added": added,
        "removed": removed,
        "reordered": reordered,
        "text_changed": text_changes,
        "shape_text_changes": text_changes,
        "notes_changed": notes_changes,
        "layout_changed": layout_changes,
        "xml_or_rels_changed": native_part_changes,
        "package_parts_changed": package_part_changes,
        "serialization_changes": serialization_changes,
        "serialization_only": serialization_only,
        "zip_timestamps_compared": False,
        "dictionary_serialization_compared": False,
        "has_semantic_change": semantic_change,
        "summary": {
            "added": len(added), "removed": len(removed), "reordered": len(reordered),
            "text_changed": len(text_changes), "notes_changed": len(notes_changes),
            "layout_changed": len(layout_changes), "xml_or_rels_changed": len(native_part_changes),
            "package_parts_changed": len(package_part_changes),
            "serialization_only": serialization_only,
        },
    }


def _load_snapshot(path: str | Path) -> dict[str, Any]:
    value = read_json(path)
    if not isinstance(value, dict):
        raise NativePartError("Snapshot JSON must be an object")
    _by_uid(value)
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    snap = subparsers.add_parser("snapshot")
    snap.add_argument("--source", required=True)
    snap.add_argument("--out", required=True)
    snap.add_argument("--lineage-map", help="Optional JSON object keyed by native:<id> or decimal id")
    diff = subparsers.add_parser("diff")
    diff.add_argument("--before", required=True)
    diff.add_argument("--after", required=True)
    diff.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        if args.command == "snapshot":
            lineage = read_json(args.lineage_map) if args.lineage_map else None
            if lineage is not None and not isinstance(lineage, dict):
                raise NativePartError("Lineage map JSON must be an object")
            if Path(args.out).resolve() == Path(args.source).resolve():
                raise NativePartError("Snapshot output cannot overwrite the PPTX source")
            result = snapshot_presentation(args.source, lineage)
            write_json(args.out, result)
        else:
            result = compare_snapshots(_load_snapshot(args.before), _load_snapshot(args.after))
            write_json(args.out, result)
        print(json.dumps({"schema": result["schema"], "out": str(Path(args.out).resolve())}, ensure_ascii=False))
    except (ContractError, OSError) as error:
        parser.exit(2, f"error: {error}")


if __name__ == "__main__":
    main()
