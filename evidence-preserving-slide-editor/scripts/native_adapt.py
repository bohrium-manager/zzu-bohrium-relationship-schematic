#!/usr/bin/env python3
"""Adapt real PPTX slides by copying their complete related OPC part graph.

This is deliberately not a shape-tree deepcopy.  Slide, notes, chart, workbook,
image, media and other reachable parts are copied, renamed and re-related.  The
only inheritance substitution is the explicitly selected target slide layout and
the target notes master.  Existing text runs and chart/workbook payloads are not
restyled or rewritten.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import posixpath
import re
import tempfile
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

from lxml import etree

from common import ContractError, ensure_new_stage_path, file_hash, write_json
from native_parts import snapshot_presentation

R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
LEGACY_OFFICE_NS = "urn:schemas-microsoft-com:office:office"
P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
RT_BASE = R_NS + "/"
RT_SLIDE = RT_BASE + "slide"
RT_SLIDE_LAYOUT = RT_BASE + "slideLayout"
RT_SLIDE_MASTER = RT_BASE + "slideMaster"
RT_NOTES_SLIDE = RT_BASE + "notesSlide"
RT_NOTES_MASTER = RT_BASE + "notesMaster"
RT_HANDOUT_MASTER = RT_BASE + "handoutMaster"
RT_PACKAGE = RT_BASE + "package"
RT_THEME = RT_BASE + "theme"
CT_NOTES_SLIDE = "application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"
CT_CHART = "application/vnd.openxmlformats-officedocument.drawingml.chart+xml"

# These are copied and relationship-checked, not claimed to be application-level
# validated.  A genuinely unseen type gets an explicit warning in the report.
KNOWN_RELATIONSHIP_TYPES = {
    RT_SLIDE, RT_SLIDE_LAYOUT, RT_SLIDE_MASTER, RT_NOTES_SLIDE,
    RT_NOTES_MASTER, RT_HANDOUT_MASTER, RT_PACKAGE, RT_THEME,
    *(RT_BASE + name for name in (
        "image", "chart", "externalData", "hyperlink", "audio", "video",
        "media", "oleObject", "comments", "commentAuthors", "tags",
        "customXml", "printerSettings", "control", "chartColorStyle",
        "chartStyle", "diagramData", "diagramLayout", "diagramQuickStyle",
        "diagramColors", "worksheet", "table", "vmlDrawing", "webVideo",
        "slideUpdateInfo", "presProps", "viewProps", "tableStyles",
    )),
}


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _partname(value: Any) -> str:
    return str(value).removeprefix("/")


def _rels_name(partname: str) -> str:
    directory, filename = posixpath.split(partname)
    return posixpath.join(directory, "_rels", filename + ".rels")


def _owner_for_rels(name: str) -> str:
    if name == "_rels/.rels":
        return ""
    return posixpath.join(posixpath.dirname(posixpath.dirname(name)), posixpath.basename(name)[:-5])


def _resolve_target(owner: str, target: str) -> str:
    if not target or "\x00" in target or "\\" in target or "#" in target or "?" in target:
        raise ContractError(f"Unsupported internal OPC target on {owner}: {target!r}")
    resolved = target.lstrip("/") if target.startswith("/") else posixpath.normpath(
        posixpath.join(posixpath.dirname(owner), target)
    )
    if not resolved or resolved == "." or resolved.startswith("../") or resolved == ".." or resolved.startswith("/"):
        raise ContractError(f"Internal OPC target escapes the package on {owner}: {target!r}")
    return resolved


def _relative_target(owner: str, target: str) -> str:
    return posixpath.relpath(target, posixpath.dirname(owner) or ".")


def _xml_parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True, recover=False, huge_tree=False)


def _parse_xml(data: bytes, owner: str) -> etree._Element:
    try:
        root = etree.fromstring(data, parser=_xml_parser())
    except (etree.XMLSyntaxError, ValueError) as error:
        raise ContractError(f"Invalid XML part {owner}: {error}") from error
    if root.getroottree().docinfo.doctype:
        raise ContractError(f"DTD-bearing XML is not accepted in OPC part {owner}")
    return root


def _serialize_xml(root: etree._Element, original: bytes = b"") -> bytes:
    declaration = not original or original.lstrip().startswith(b"<?xml")
    standalone = root.getroottree().docinfo.standalone
    return etree.tostring(
        root, encoding="UTF-8", xml_declaration=declaration,
        standalone=standalone if declaration and standalone is not None else None,
    )


def _is_xml_payload(partname: str, content_type: str | None) -> bool:
    extension = posixpath.splitext(partname)[1].lower()
    if extension in {".xml", ".vml"}:
        return True
    value = (content_type or "").casefold()
    # "openxmlformats" in an XLSX/OLE MIME type does not make its payload XML.
    return value in {"application/xml", "text/xml"} or value.endswith("+xml") or value.endswith("/xml")


def _is_relationship_attribute(attribute: str) -> bool:
    namespace, separator, local = attribute.partition("}")
    if not separator:
        return False
    uri = namespace[1:]
    return uri == R_NS or (uri == LEGACY_OFFICE_NS and local == "relid")


class OpcInput:
    """A validated, in-memory immutable view of one PPTX zip package."""

    def __init__(self, path: Path, data: bytes | None = None):
        self.path = path
        try:
            with ZipFile(io.BytesIO(data) if data is not None else path) as archive:
                bad = archive.testzip()
                if bad:
                    raise ContractError(f"Corrupt ZIP member in {path}: {bad}")
                names = archive.namelist()
                if len(names) != len(set(names)):
                    raise ContractError(f"Duplicate ZIP member names are not accepted: {path}")
                for name in names:
                    if name.startswith(("/", "\\")) or "\\" in name or ".." in Path(name).parts:
                        raise ContractError(f"Unsafe OPC member path in {path}: {name}")
                self.members = {name: archive.read(name) for name in names if not name.endswith("/")}
        except (BadZipFile, OSError) as error:
            raise ContractError(f"Cannot read PPTX package {path}: {error}") from error
        if "[Content_Types].xml" not in self.members:
            raise ContractError(f"PPTX has no [Content_Types].xml: {path}")
        self.content_types = ContentTypes(self.members["[Content_Types].xml"])

    def content_type(self, partname: str) -> str:
        value = self.content_types.for_part(partname)
        if value is None:
            raise ContractError(f"No OPC content type for source part {partname}")
        return value

    def relationships(self, owner: str) -> tuple[etree._Element | None, list[etree._Element]]:
        name = _rels_name(owner)
        if name not in self.members:
            return None, []
        root = _parse_xml(self.members[name], name)
        if root.tag != f"{{{REL_NS}}}Relationships":
            raise ContractError(f"Invalid relationships root: {name}")
        relationships = list(root.findall(f"{{{REL_NS}}}Relationship"))
        identifiers = [rel.get("Id") for rel in relationships]
        if any(not value for value in identifiers) or len(set(identifiers)) != len(identifiers):
            raise ContractError(f"Missing or duplicate relationship Id in {name}")
        return root, relationships


class ContentTypes:
    def __init__(self, data: bytes):
        self.root = _parse_xml(data, "[Content_Types].xml")
        if self.root.tag != f"{{{CT_NS}}}Types":
            raise ContractError("Invalid [Content_Types].xml root")
        self.defaults: dict[str, str] = {}
        self.overrides: dict[str, str] = {}
        for node in self.root:
            if node.tag == f"{{{CT_NS}}}Default":
                extension, value = node.get("Extension", "").casefold(), node.get("ContentType")
                if not extension or not value or extension in self.defaults:
                    raise ContractError("Invalid or repeated OPC Default content type")
                self.defaults[extension] = value
            elif node.tag == f"{{{CT_NS}}}Override":
                name, value = node.get("PartName", "").removeprefix("/"), node.get("ContentType")
                if not name or not value or name in self.overrides:
                    raise ContractError("Invalid or repeated OPC Override content type")
                self.overrides[name] = value

    def for_part(self, partname: str) -> str | None:
        if partname in self.overrides:
            return self.overrides[partname]
        return self.defaults.get(posixpath.splitext(partname)[1].removeprefix(".").casefold())

    def add_override(self, partname: str, content_type: str) -> None:
        previous = self.overrides.get(partname)
        if previous == content_type:
            return
        if previous is not None:
            raise ContractError(f"Conflicting target content type for {partname}")
        node = etree.SubElement(self.root, f"{{{CT_NS}}}Override")
        node.set("PartName", "/" + partname)
        node.set("ContentType", content_type)
        self.overrides[partname] = content_type


class GraphCopier:
    """Copy reachable source parts while handling cycles and OPC collisions."""

    def __init__(
        self, source: OpcInput, target: OpcInput, source_slides: list[str],
        target_layout: str, target_notes_master: str | None,
    ):
        self.source, self.target = source, target
        self.source_slides = source_slides
        self.source_slide_set = set(source_slides)
        self.target_layout, self.target_notes_master = target_layout, target_notes_master
        self.used = set(target.members)
        for name in target.members:
            if not name.endswith(".rels"):
                self.used.add(_rels_name(name))
        self.part_map: dict[str, str] = {}
        self.new_members: dict[str, bytes] = {}
        self.rid_maps: dict[str, dict[str, str]] = {}
        self.redirects: list[dict[str, str]] = []
        self.external_links: list[dict[str, str]] = []
        self.warnings: list[str] = []
        self._state: dict[str, str] = {}
        self._unknown_types: set[str] = set()
        self._layout_relations: dict[str, int] = {name: 0 for name in source_slides}
        self._preassign(source_slides)

    def _unused_name(self, source_name: str) -> str:
        directory, filename = posixpath.split(source_name)
        stem, extension = posixpath.splitext(filename)
        match = re.fullmatch(r"(.*?)(\d+)", stem)
        base = match.group(1) if match else stem + "_adapt"
        number = int(match.group(2)) if match else 1
        while True:
            candidate = posixpath.join(directory, f"{base}{number}{extension}")
            rels_candidate = _rels_name(candidate)
            if candidate not in self.used and rels_candidate not in self.used:
                self.used.update((candidate, rels_candidate))
                return candidate
            number += 1

    def _preassign(self, source_names: list[str]) -> None:
        for source_name in source_names:
            if source_name in self.part_map:
                continue
            self.part_map[source_name] = self._unused_name(source_name)

    def _target_for_special_relation(self, owner: str, reltype: str) -> str | None:
        if reltype == RT_SLIDE_LAYOUT:
            if owner not in self.source_slide_set:
                raise ContractError(f"Non-root slideLayout dependency is not safely adaptable: {owner}")
            self._layout_relations[owner] += 1
            return self.target_layout
        if reltype == RT_NOTES_MASTER:
            if self.source.content_type(owner) != CT_NOTES_SLIDE:
                raise ContractError(f"Non-notesSlide notes-master dependency is unsupported: {owner}")
            if not self.target_notes_master:
                raise ContractError("A notesSlide was found but the real target notes master was not created")
            return self.target_notes_master
        if reltype in {RT_SLIDE_MASTER, RT_HANDOUT_MASTER}:
            raise ContractError(
                f"Unexpected non-root master dependency {reltype} on {owner}; "
                "refusing global layout/master substitution"
            )
        return None

    def clone(self, source_name: str) -> str:
        if source_name in self._state and self._state[source_name] == "done":
            return self.part_map[source_name]
        if source_name not in self.part_map:
            self.part_map[source_name] = self._unused_name(source_name)
        target_name = self.part_map[source_name]
        # A visiting node is a valid graph cycle (notably notesSlide -> slide).
        if self._state.get(source_name) == "visiting":
            return target_name
        self._state[source_name] = "visiting"
        content_type = self.source.content_type(source_name)
        source_xml = self.source.members[source_name]
        rels_root, relationships = self.source.relationships(source_name)
        rid_map: dict[str, str] = {}
        for position, rel in enumerate(relationships, 1):
            old_rid, new_rid = rel.get("Id", ""), f"rId{position}"
            rid_map[old_rid] = new_rid
            reltype = rel.get("Type", "")
            if not reltype:
                raise ContractError(f"Relationship without Type on {source_name}")
            if reltype not in KNOWN_RELATIONSHIP_TYPES:
                self._unknown_types.add(reltype)
            mode = rel.get("TargetMode", "Internal")
            if mode not in {"Internal", "External"}:
                raise ContractError(f"Unsupported TargetMode {mode!r} on {source_name}")
            target_ref = rel.get("Target", "")
            if mode == "External":
                if target_ref is None:
                    raise ContractError(f"External relationship without target on {source_name}")
                # Deliberately retain only the literal target.  No URL is fetched.
                self.external_links.append({
                    "source_owner": source_name, "target_owner": target_name,
                    "source_rid": old_rid, "target_rid": new_rid,
                    "type": reltype, "target": target_ref,
                })
            else:
                special = self._target_for_special_relation(source_name, reltype)
                if special is not None:
                    resolved = special
                    self.redirects.append({
                        "source_owner": source_name, "target_owner": target_name,
                        "source_rid": old_rid, "target_rid": new_rid,
                        "type": reltype, "target_part": special,
                    })
                else:
                    resolved = _resolve_target(source_name, target_ref)
                    if resolved not in self.source.members:
                        raise ContractError(f"Unresolved source relationship {source_name} {old_rid}: {target_ref}")
                    resolved = self.clone(resolved)
                rel.set("Target", _relative_target(target_name, resolved))
            rel.set("Id", new_rid)
        if rels_root is not None:
            self.new_members[_rels_name(target_name)] = _serialize_xml(rels_root)
        self.rid_maps[source_name] = rid_map
        if _is_xml_payload(source_name, content_type):
            root = _parse_xml(source_xml, source_name)
            for node in root.iter():
                for attribute in list(node.attrib):
                    if _is_relationship_attribute(attribute):
                        old_rid = node.attrib[attribute]
                        if old_rid not in rid_map:
                            raise ContractError(
                                f"XML relationship reference {old_rid!r} on {source_name} has no matching relationship"
                            )
                        node.attrib[attribute] = rid_map[old_rid]
            self.new_members[target_name] = _serialize_xml(root, source_xml)
        else:
            # Images, media, embedded XLSX and OLE payloads stay byte-identical.
            if rid_map:
                # Relationships can belong to a binary part; their targets have
                # still been recursively copied, but no binary byte is modified.
                pass
            self.new_members[target_name] = source_xml
        self._state[source_name] = "done"
        return target_name

    def clone_all_slides(self) -> None:
        for name in self.source_slides:
            self.clone(name)
        for name, count in self._layout_relations.items():
            if count != 1:
                raise ContractError(f"Source slide {name} has {count} slideLayout relationships; exactly one is required")
        for reltype in sorted(self._unknown_types):
            self.warnings.append(
                "Copied and OPC-verified an application-specific relationship whose semantics were not independently validated: "
                + reltype
            )

    def add_content_types(self, target_types: ContentTypes) -> None:
        for source_name, target_name in self.part_map.items():
            if target_name in self.new_members:
                target_types.add_override(target_name, self.source.content_type(source_name))

    def binary_preservation(self) -> list[dict[str, Any]]:
        records = []
        for source_name, target_name in self.part_map.items():
            content_type = self.source.content_type(source_name)
            if _is_xml_payload(source_name, content_type):
                continue
            original, copied = self.source.members[source_name], self.new_members[target_name]
            records.append({
                "source_part": source_name, "target_part": target_name,
                "source_sha256": _sha_bytes(original), "target_sha256": _sha_bytes(copied),
                "byte_identical": original == copied, "bytes": len(original),
            })
        return records


def _validate_sha(value: str, label: str) -> str:
    if not re.fullmatch(r"[0-9a-fA-F]{64}", value or ""):
        raise ContractError(f"{label} must be an exact 64-character SHA-256")
    return value.lower()


def _check_paths(starting: Path, template: Path, out: Path, origins: Path, report: Path, input_root: Path) -> None:
    for path, label in ((starting, "--starting"), (template, "--template")):
        if path.suffix.casefold() != ".pptx":
            raise ContractError(f"{label} must name a real .pptx package")
        file_hash(path)  # also rejects symlinks and non-regular inputs
    protected = (starting, template)
    for path in (out, origins, report):
        ensure_new_stage_path(path, protected_roots=(input_root,), protected_files=protected)
    if out.suffix.casefold() != ".pptx":
        raise ContractError("--out must be a new .pptx path")
    if origins.suffix.casefold() != ".json" or report.suffix.casefold() != ".json":
        raise ContractError("--origins and --report must be .json paths")
    if len({out, origins, report}) != 3:
        raise ContractError("--out, --origins and --report must be three distinct paths")


def _select_layout(prs: Any, target: "OpcInput", presentation: str, requested: str) -> tuple[int, str, str]:
    """Resolve a python-pptx layout to its actual OPC part, not its renumbered in-memory partname."""
    master = _one_related_part(target, presentation, RT_SLIDE_MASTER)
    master_root = _parse_xml(target.members[master], master)
    _master_rels, master_rels = target.relationships(master)
    relation_by_rid = {rel.get("Id"): rel for rel in master_rels}
    records = []
    for node in master_root.findall(f"{{{P_NS}}}sldLayoutIdLst/{{{P_NS}}}sldLayoutId"):
        relation = relation_by_rid.get(node.get(f"{{{R_NS}}}id"))
        if relation is None or relation.get("Type") != RT_SLIDE_LAYOUT:
            raise ContractError("Template slideLayoutId has no unique internal slideLayout relationship")
        part = _resolve_target(master, relation.get("Target", ""))
        root = _parse_xml(target.members[part], part)
        container = root.find(f"{{{P_NS}}}cSld")
        records.append({"name": container.get("name") if container is not None else None, "part": part})
    layouts = prs.slide_layouts
    if re.fullmatch(r"[0-9]+", requested):
        index = int(requested)
        if index >= len(layouts):
            raise ContractError(f"Target layout index {index} is outside 0..{len(layouts) - 1}")
        matches = [(index, layouts[index])]
    else:
        matches = [(number, layout) for number, layout in enumerate(layouts) if layout.name == requested]
        if len(matches) != 1:
            raise ContractError(
                f"Target layout name {requested!r} resolved to {len(matches)} real layouts; "
                "use the exact audited numeric index"
            )
    index, layout = matches[0]
    if index >= len(records) or not records[index]["name"] or records[index]["name"] != layout.name:
        raise ContractError(
            "Raw template layout order/name cannot be mapped unambiguously to the python-pptx layout; "
            "this adapter currently requires one ordinary target slide master with audited layout names"
        )
    return index, layout.name, records[index]["part"]


def _one_related_part(package: OpcInput, owner: str, reltype: str) -> str:
    _root, relationships = package.relationships(owner)
    targets = [
        _resolve_target(owner, rel.get("Target", ""))
        for rel in relationships
        if rel.get("Type") == reltype and rel.get("TargetMode", "Internal") == "Internal"
    ]
    if len(targets) != 1:
        raise ContractError(f"Expected one {reltype} relationship on {owner}, found {len(targets)}")
    return targets[0]


def _theme_identity(package: OpcInput, layout: str) -> dict[str, Any]:
    master = _one_related_part(package, layout, RT_SLIDE_MASTER)
    theme = _one_related_part(package, master, RT_THEME)
    return {
        "layout_part": layout, "master_part": master, "theme_part": theme,
        "layout_sha256": _sha_bytes(package.members[layout]),
        "master_sha256": _sha_bytes(package.members[master]),
        "theme_sha256": _sha_bytes(package.members[theme]),
    }


def _text_runs(slide_or_notes: Any) -> list[str]:
    # Include Office Math m:t as well as DrawingML a:t.  Formula structures are
    # preserved by the graph copy; this additionally checks their visible glyphs.
    nodes = slide_or_notes._element.xpath(
        ".//*[local-name()='t' and ("
        "namespace-uri()='http://schemas.openxmlformats.org/drawingml/2006/main' or "
        "namespace-uri()='http://schemas.openxmlformats.org/officeDocument/2006/math')]"
    )
    return [(node.text or "") for node in nodes]


def _xml_equal_ignoring_relationship_ids(source_xml: bytes, target_xml: bytes, owner: str) -> bool:
    """Canonical XML equality after masking only officeDocument relationship values."""
    source_root = _parse_xml(source_xml, owner)
    target_root = _parse_xml(target_xml, owner + " (candidate)")
    for root in (source_root, target_root):
        for node in root.iter():
            for attribute in node.attrib:
                if _is_relationship_attribute(attribute):
                    node.attrib[attribute] = ""
    return etree.tostring(source_root, method="c14n") == etree.tostring(target_root, method="c14n")


def _notes_text(slide: Any) -> str:
    return slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""


def _shape_inventory(shapes: Any) -> list[dict[str, Any]]:
    result = []
    for shape in shapes:
        record = {
            "shape_id": shape.shape_id, "name": shape.name, "type": str(shape.shape_type),
            "has_text_frame": bool(getattr(shape, "has_text_frame", False)),
            "has_chart": bool(getattr(shape, "has_chart", False)),
            "has_table": bool(getattr(shape, "has_table", False)),
        }
        try:
            image = shape.image
        except (AttributeError, KeyError, ValueError):
            image = None  # linked pictures intentionally have no embedded image blob
        if image is not None:
            record["image_sha256"] = _sha_bytes(image.blob)
        if getattr(shape, "has_chart", False):
            # Accessing the native chart verifies that its translated relationship
            # resolves through ordinary python-pptx; part-name mapping is checked separately.
            record["native_chart_available"] = shape.chart is not None
        result.append(record)
        if hasattr(shape, "shapes"):
            result.extend(_shape_inventory(shape.shapes))
    return result


def _next_rid(relationships: list[etree._Element]) -> str:
    used = {rel.get("Id") for rel in relationships}
    number = 1
    while f"rId{number}" in used:
        number += 1
    return f"rId{number}"


def _append_slide_references(
    target: OpcInput, presentation_part: str, source_slides: list[str], copier: GraphCopier,
) -> list[dict[str, Any]]:
    presentation_name = presentation_part
    presentation = _parse_xml(target.members[presentation_name], presentation_name)
    slide_list = presentation.find(f"{{{P_NS}}}sldIdLst")
    if slide_list is None:
        # Empty PresentationML templates commonly omit the optional empty list.
        # Insert it at its schema-defined position, immediately before p:sldSz or
        # p:notesSz.  If neither known successor exists, do not guess globally.
        anchor = presentation.find(f"{{{P_NS}}}sldSz")
        if anchor is None:
            anchor = presentation.find(f"{{{P_NS}}}notesSz")
        if anchor is None:
            raise ContractError("Target presentation has no p:sldIdLst or known schema insertion successor")
        slide_list = etree.Element(f"{{{P_NS}}}sldIdLst")
        presentation.insert(presentation.index(anchor), slide_list)
    rels_root, relationships = target.relationships(presentation_name)
    if rels_root is None:
        raise ContractError("Target presentation has no relationship part")
    existing_ids = []
    for node in slide_list.findall(f"{{{P_NS}}}sldId"):
        try:
            existing_ids.append(int(node.get("id", "")))
        except ValueError as error:
            raise ContractError("Target presentation contains a non-integer p:sldId") from error
    next_native_id = max(existing_ids + [255]) + 1
    additions = []
    for source_part in source_slides:
        if next_native_id > 2147483647:
            raise ContractError("Target p:sldId identifier space is exhausted")
        rid = _next_rid(relationships)
        target_part = copier.part_map[source_part]
        relationship = etree.SubElement(rels_root, f"{{{REL_NS}}}Relationship")
        relationship.set("Id", rid)
        relationship.set("Type", RT_SLIDE)
        relationship.set("Target", _relative_target(presentation_part, target_part))
        relationships.append(relationship)
        node = etree.SubElement(slide_list, f"{{{P_NS}}}sldId")
        node.set("id", str(next_native_id))
        node.set(f"{{{R_NS}}}id", rid)
        additions.append({
            "source_slide_part": source_part, "target_slide_part": target_part,
            "target_native_id": next_native_id, "presentation_rid": rid,
        })
        next_native_id += 1
    # Mutate the package views only after all additions have succeeded.
    target.members[presentation_name] = _serialize_xml(presentation, target.members[presentation_name])
    target.members[_rels_name(presentation_name)] = _serialize_xml(rels_root)
    return additions


def _all_relationship_failures(package: OpcInput) -> list[str]:
    failures: list[str] = []
    rel_ids: dict[str, set[str]] = {}
    for name in package.members:
        if not name.endswith(".rels"):
            continue
        owner = _owner_for_rels(name)
        try:
            _root, relationships = package.relationships(owner) if owner else package.relationships("")
        except ContractError as error:
            failures.append(str(error))
            continue
        rel_ids[owner] = set()
        for rel in relationships:
            rid = rel.get("Id", "")
            rel_ids[owner].add(rid)
            if rel.get("TargetMode", "Internal") == "External":
                continue
            try:
                target = _resolve_target(owner, rel.get("Target", ""))
            except ContractError as error:
                failures.append(str(error))
                continue
            if target not in package.members:
                failures.append(f"{name} {rid}: unresolved internal target {target}")
    # Root .rels has a pseudo-owner and is handled directly here.
    if "_rels/.rels" in package.members:
        root = _parse_xml(package.members["_rels/.rels"], "_rels/.rels")
        ids = set()
        for rel in root.findall(f"{{{REL_NS}}}Relationship"):
            ids.add(rel.get("Id", ""))
            if rel.get("TargetMode", "Internal") != "External":
                try:
                    target = _resolve_target("", rel.get("Target", ""))
                    if target not in package.members:
                        failures.append(f"_rels/.rels: unresolved target {target}")
                except ContractError as error:
                    failures.append(str(error))
        rel_ids[""] = ids
    for name, data in package.members.items():
        if name.endswith(".rels") or name == "[Content_Types].xml" or not _is_xml_payload(name, package.content_types.for_part(name)):
            continue
        try:
            root = _parse_xml(data, name)
        except ContractError as error:
            failures.append(str(error))
            continue
        available = rel_ids.get(name, set())
        for node in root.iter():
            for attribute, value in node.attrib.items():
                if _is_relationship_attribute(attribute) and value not in available:
                    failures.append(f"{name}: {attribute}={value!r} lacks an owning relationship")
    return failures


def _workbooks_for_chart(package: OpcInput, chart: str) -> list[str]:
    _root, relationships = package.relationships(chart)
    return [
        _resolve_target(chart, rel.get("Target", ""))
        for rel in relationships
        if rel.get("Type") == RT_PACKAGE and rel.get("TargetMode", "Internal") == "Internal"
    ]


def _verify_candidate(
    candidate: Path, source: OpcInput, target: OpcInput, copier: GraphCopier,
    presentation_part: str, target_layout: str, target_notes_master: str | None,
    original_target_slide_count: int, additions: list[dict[str, Any]],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from pptx import Presentation

    try:
        result_prs = Presentation(str(candidate))
        source_prs = Presentation(str(source.path))
        target_prs = Presentation(str(target.path))
    except Exception as error:
        raise ContractError(f"Candidate cannot be loaded by ordinary python-pptx: {error}") from error
    failures: list[str] = []
    try:
        candidate_package = OpcInput(candidate)
    except ContractError as error:
        raise ContractError(f"Candidate package cannot be reopened: {error}") from error
    failures.extend(_all_relationship_failures(candidate_package))
    raw_source = snapshot_presentation(source.path)
    raw_candidate = snapshot_presentation(candidate)
    raw_source_by_id = {item["slide_id"]: item for item in raw_source["slides"]}
    raw_candidate_by_id = {item["slide_id"]: item for item in raw_candidate["slides"]}
    expected_count = original_target_slide_count + len(copier.source_slides)
    if len(result_prs.slides) != expected_count:
        failures.append(f"Slide count {len(result_prs.slides)} differs from expected {expected_count}")
    if (result_prs.slide_width, result_prs.slide_height) != (target_prs.slide_width, target_prs.slide_height):
        failures.append("Candidate slide size differs from the real target template")
    identity = _theme_identity(target, target_layout)
    for part, digest_key in ((target_layout, "layout_sha256"), (identity["master_part"], "master_sha256"), (identity["theme_part"], "theme_sha256")):
        if part not in candidate_package.members or _sha_bytes(candidate_package.members[part]) != identity[digest_key]:
            failures.append(f"Target layout/master/theme identity changed: {part}")
    modified_target_parts = {
        "[Content_Types].xml", presentation_part, _rels_name(presentation_part),
    }
    untouched_target_parts = all(
        name in candidate_package.members and candidate_package.members[name] == data
        for name, data in target.members.items() if name not in modified_target_parts
    )
    if not untouched_target_parts:
        failures.append("An unrelated pre-existing target part changed during adaptation")

    ordered: list[dict[str, Any]] = []
    for index, source_slide in enumerate(source_prs.slides):
        target_ordinal = original_target_slide_count + index + 1
        if target_ordinal > len(result_prs.slides):
            failures.append(f"Missing appended slide ordinal {target_ordinal}")
            continue
        target_slide = result_prs.slides[target_ordinal - 1]
        addition = additions[index]
        source_slide_part = raw_source_by_id[source_slide.slide_id]["partname"]
        candidate_record = raw_candidate_by_id[target_slide.slide_id]
        target_slide_part = candidate_record["partname"]
        if source_slide_part != addition["source_slide_part"] or target_slide_part != addition["target_slide_part"]:
            failures.append(f"Slide order or native part differs at source ordinal {index + 1}")
        if candidate_record["layout_partname"] != target_layout:
            failures.append(f"Slide {target_ordinal} does not inherit the selected real target layout")
        if target_slide.slide_id != addition["target_native_id"]:
            failures.append(f"Native slide id differs at target ordinal {target_ordinal}")
        source_visible, target_visible = _text_runs(source_slide), _text_runs(target_slide)
        source_notes, target_notes = _notes_text(source_slide), _notes_text(target_slide)
        source_note_runs = _text_runs(source_slide.notes_slide) if source_slide.has_notes_slide else []
        target_note_runs = _text_runs(target_slide.notes_slide) if target_slide.has_notes_slide else []
        source_shapes, target_shapes = _shape_inventory(source_slide.shapes), _shape_inventory(target_slide.shapes)
        text_match = source_visible == target_visible
        notes_match = source_notes == target_notes and source_note_runs == target_note_runs
        shapes_match = source_shapes == target_shapes
        if not text_match:
            failures.append(f"Visible text readback differs at source ordinal {index + 1}")
        if not notes_match:
            failures.append(f"Speaker notes readback differs at source ordinal {index + 1}")
        if not shapes_match:
            failures.append(f"Native shape inventory differs at source ordinal {index + 1}")
        ordered.append({
            "origin_index": index, "source_ordinal": index + 1,
            "target_ordinal": target_ordinal, "source_native_id": source_slide.slide_id,
            "target_native_id": target_slide.slide_id,
            "source_slide_part": source_slide_part, "target_slide_part": target_slide_part,
            "target_presentation_rid": addition["presentation_rid"],
            "target_layout_part": target_layout,
            "visible_text_runs": target_visible, "speaker_notes": target_notes,
            "visible_text_match": text_match, "speaker_notes_match": notes_match,
            "native_shape_inventory_match": shapes_match,
            "shape_inventory": target_shapes,
        })

    # Notes master inheritance and cyclic notes -> slide backlinks are checked at
    # the actual package graph, rather than inferred from successful text access.
    source_notes_parts = [name for name in copier.part_map if source.content_type(name) == CT_NOTES_SLIDE]
    notes_relationships_verified = True
    for source_notes in source_notes_parts:
        target_notes = copier.part_map[source_notes]
        _root, source_rels = source.relationships(source_notes)
        back_sources = [
            _resolve_target(source_notes, rel.get("Target", "")) for rel in source_rels
            if rel.get("Type") == RT_SLIDE and rel.get("TargetMode", "Internal") == "Internal"
        ]
        if len(back_sources) != 1 or back_sources[0] not in copier.part_map:
            failures.append(f"Source notesSlide lacks one mapped slide backlink: {source_notes}")
            notes_relationships_verified = False
            continue
        try:
            back_target = _one_related_part(candidate_package, target_notes, RT_SLIDE)
            master_target = _one_related_part(candidate_package, target_notes, RT_NOTES_MASTER)
        except ContractError as error:
            failures.append(str(error))
            notes_relationships_verified = False
            continue
        if back_target != copier.part_map[back_sources[0]] or master_target != target_notes_master:
            failures.append(f"Notes backlink/master inheritance differs on {target_notes}")
            notes_relationships_verified = False

    xml_content_preserved = True
    for source_part, target_part in copier.part_map.items():
        content_type = source.content_type(source_part)
        if not _is_xml_payload(source_part, content_type):
            continue
        if target_part not in candidate_package.members or not _xml_equal_ignoring_relationship_ids(
            source.members[source_part], candidate_package.members[target_part], source_part
        ):
            failures.append(f"Copied XML content differs beyond intended relationship ids: {target_part}")
            xml_content_preserved = False

    copied_binary = copier.binary_preservation()
    for record in copied_binary:
        final_bytes = candidate_package.members.get(record["target_part"])
        record["final_candidate_sha256"] = _sha_bytes(final_bytes) if final_bytes is not None else None
        record["byte_identical"] = final_bytes == source.members[record["source_part"]]
    if any(not record["byte_identical"] for record in copied_binary):
        failures.append("A copied image/media/workbook/binary payload lost its original bytes")
    chart_checks = []
    for source_chart, target_chart in copier.part_map.items():
        if source.content_type(source_chart) != CT_CHART:
            continue
        if target_chart not in candidate_package.members:
            failures.append(f"Native chart part is missing: {target_chart}")
            continue
        source_books, target_books = _workbooks_for_chart(source, source_chart), _workbooks_for_chart(candidate_package, target_chart)
        expected_books = [copier.part_map.get(name) for name in source_books]
        if target_books != expected_books:
            failures.append(f"Embedded workbook relationship differs for native chart {target_chart}")
        workbook_pairs_are_safe = target_books == expected_books and all(
            isinstance(name, str) and name in candidate_package.members for name in target_books
        )
        workbook_bytes_match = workbook_pairs_are_safe and all(
            source.members[source_book] == candidate_package.members[target_book]
            for source_book, target_book in zip(source_books, target_books)
        )
        if not workbook_bytes_match:
            failures.append(f"Embedded workbook bytes or targets differ for native chart {target_chart}")
        chart_checks.append({
            "source_chart_part": source_chart, "target_chart_part": target_chart,
            "source_workbook_parts": source_books, "target_workbook_parts": target_books,
            "workbook_bytes_preserved": workbook_bytes_match,
        })

    if failures:
        raise ContractError("Candidate native verification failed; no final deck was accepted: " + " | ".join(failures[:20]))
    native_id_map = {str(entry["source_native_id"]): entry["target_native_id"] for entry in ordered}
    verification = {
        "ordinary_python_pptx_reload": True,
        "opc_internal_relationship_targets_resolve": True,
        "all_officeDocument_relationship_attributes_resolve": True,
        "legacy_o_relid_references_resolve": True,
        "visible_text_and_notes_match_every_slide": True,
        "native_shape_inventory_matches_every_slide": True,
        "copied_xml_content_preserved_except_relationship_ids": xml_content_preserved,
        "selected_layout_on_every_appended_slide": target_layout,
        "notes_master_and_cyclic_backlinks_verified": notes_relationships_verified,
        "target_slide_size": [result_prs.slide_width, result_prs.slide_height],
        "target_master_theme_identity": identity,
        "unrelated_preexisting_target_parts_byte_preserved": untouched_target_parts,
        "copied_binary_parts": copied_binary,
        "native_charts_and_embedded_workbooks": chart_checks,
        "final_slide_count": len(result_prs.slides),
        "source_to_target_native_id": native_id_map,
    }
    return verification, ordered


def adapt(args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any]]:
    starting = Path(args.starting).expanduser().resolve()
    template = Path(args.template).expanduser().resolve()
    out = Path(args.out).expanduser().resolve()
    origins_path = Path(args.origins).expanduser().resolve()
    report_path = Path(args.report).expanduser().resolve()
    input_root = Path(getattr(args, "input_root", "/input")).expanduser().resolve()
    _check_paths(starting, template, out, origins_path, report_path, input_root)
    starting_sha = _validate_sha(args.starting_sha256, "--starting-sha256")
    template_sha = _validate_sha(args.template_sha256, "--template-sha256")
    if file_hash(starting) != starting_sha:
        raise ContractError("Starting deck does not match mandatory --starting-sha256")
    if file_hash(template) != template_sha:
        raise ContractError("Target template does not match mandatory --template-sha256")

    try:
        from pptx import Presentation
        source_prs = Presentation(str(starting))
        target_prs = Presentation(str(template))
    except Exception as error:
        raise ContractError(f"Cannot load real source/template with python-pptx: {error}") from error
    if not source_prs.slides:
        raise ContractError("Full-deck adapt requires at least one real source slide")
    if len(target_prs.slides) and not args.allow_template_slides:
        raise ContractError(
            "Explicit target template already contains slides. They will never be deleted; "
            "use a slide-free audited template or explicitly authorize preservation with --allow-template-slides"
        )
    # python-pptx may renumber non-contiguous slide parts when loading .slides.
    # The package graph and lineage must instead use the persisted OPC identities.
    source_snapshot = snapshot_presentation(starting)
    target_snapshot = snapshot_presentation(template)
    source_slides = [slide["partname"] for slide in source_snapshot["slides"]]
    presentation_part = target_snapshot["presentation"]["partname"]
    original_target_count = len(target_snapshot["slides"])
    source = OpcInput(starting)
    original_target = OpcInput(template)
    layout_index, layout_name, selected_layout = _select_layout(
        target_prs, original_target, presentation_part, args.layout
    )
    target_presentation_xml = _parse_xml(original_target.members[presentation_part], presentation_part)
    if (
        target_presentation_xml.find(f"{{{P_NS}}}sldIdLst") is None
        and target_presentation_xml.find(f"{{{P_NS}}}sldSz") is None
        and target_presentation_xml.find(f"{{{P_NS}}}notesSz") is None
    ):
        raise ContractError("Target p:sldIdLst is absent and no known schema insertion successor exists")

    source_has_notes = any(slide.has_notes_slide for slide in source_prs.slides)
    target_notes_master = None
    notes_master_created = False
    target_bytes: bytes | None = None
    _presentation_rels, presentation_rels = original_target.relationships(presentation_part)
    existing_notes_masters = [
        _resolve_target(presentation_part, rel.get("Target", ""))
        for rel in presentation_rels
        if rel.get("Type") == RT_NOTES_MASTER and rel.get("TargetMode", "Internal") == "Internal"
    ]
    if len(existing_notes_masters) > 1:
        raise ContractError("Ambiguous target notes masters; select and audit the real target master first")
    if source_has_notes:
        if existing_notes_masters:
            target_notes_master = existing_notes_masters[0]
        else:
            # This real package API creates the template's notes-master parts.
            try:
                target_prs.part.notes_master_part
            except (AttributeError, KeyError) as error:
                raise ContractError(f"Cannot resolve/create the real target notes master: {error}") from error
            notes_master_created = True
            stream = io.BytesIO()
            target_prs.save(stream)
            target_bytes = stream.getvalue()
    target = OpcInput(template, target_bytes)
    if notes_master_created:
        _created_rels, created_rels = target.relationships(presentation_part)
        created_masters = [
            _resolve_target(presentation_part, rel.get("Target", ""))
            for rel in created_rels
            if rel.get("Type") == RT_NOTES_MASTER and rel.get("TargetMode", "Internal") == "Internal"
        ]
        if len(created_masters) != 1:
            raise ContractError("The real target notes master was not persisted exactly once")
        target_notes_master = created_masters[0]
    if selected_layout not in target.members:
        raise ContractError("The selected raw target layout is not preserved after creating a missing notes master")
    if target_notes_master is not None and target_notes_master not in target.members:
        raise ContractError("Real target notes master was not persisted")
    identity = _theme_identity(target, selected_layout)

    copier = GraphCopier(source, target, source_slides, selected_layout, target_notes_master)
    copier.clone_all_slides()
    if any(source.content_type(name).find("slideLayout") >= 0 for name in copier.part_map):
        raise ContractError("A source slideLayout was copied instead of redirected to the selected target layout")
    additions = _append_slide_references(target, presentation_part, source_slides, copier)
    copier.add_content_types(target.content_types)
    target.members["[Content_Types].xml"] = _serialize_xml(target.content_types.root)
    for name in copier.new_members:
        if name in target.members:
            raise ContractError(f"Refusing OPC part collision: {name}")
    target.members.update(copier.new_members)

    out.parent.mkdir(parents=True, exist_ok=True)
    origins_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    candidate_handle = tempfile.NamedTemporaryFile(prefix=".native-adapt-", suffix=".pptx", dir=out.parent, delete=False)
    candidate = Path(candidate_handle.name)
    candidate_handle.close()
    origin_temp = report_temp = None
    try:
        with ZipFile(candidate, "w", compression=ZIP_DEFLATED) as archive:
            for name, data in target.members.items():
                archive.writestr(name, data)
        verification, ordered = _verify_candidate(
            candidate, source, target, copier, presentation_part, selected_layout,
            target_notes_master, original_target_count, additions,
        )
        candidate_hash = file_hash(candidate)
        dimensions_differ = (source_prs.slide_width, source_prs.slide_height) != (target_prs.slide_width, target_prs.slide_height)
        warnings = list(copier.warnings)
        if dimensions_differ:
            warnings.append("Source and target slide dimensions differ; native geometry was preserved, not silently rescaled or reflowed")
        lineage = {f"native:{entry['target_native_id']}": f"starting_deck:{entry['source_native_id']}"
                   for entry in ordered}
        for entry in snapshot_presentation(template)["slides"]:
            lineage[f"native:{entry['slide_id']}"] = f"template:{entry['slide_id']}"
        origins = {
            "schema": "academic-presentation-native-adapt-origins/v1",
            "lineage_map": lineage,
            "mode": "adapt",
            "starting_deck": {"path": str(starting), "sha256": starting_sha},
            "target_template": {"path": str(template), "sha256": template_sha},
            "candidate": {"path": str(out), "sha256": candidate_hash},
            "selected_target_layout": {"index": layout_index, "name": layout_name, "part": selected_layout},
            "source_to_target_native_id": verification["source_to_target_native_id"],
            "source_to_target_part": {entry["source_slide_part"]: entry["target_slide_part"] for entry in ordered},
            "ordered_origins": ordered,
            "copied_opc_part_map": dict(sorted(copier.part_map.items())),
            "relationship_id_maps": copier.rid_maps,
            "layout_and_notes_master_redirects": copier.redirects,
            "external_links_literal_targets_not_fetched": copier.external_links,
        }
        report = {
            "schema": "academic-presentation-native-adapt-report/v1",
            "status": "native_opc_graph_adapt_verified",
            "starting_deck_sha256": starting_sha, "target_template_sha256": template_sha,
            "output_sha256": candidate_hash,
            "source_slide_count": len(source_slides), "preexisting_target_slide_count": original_target_count,
            "appended_in_source_order": True,
            "selected_target_layout": origins["selected_target_layout"],
            "notes_master_creation": {
                "required": source_has_notes, "created_real_opc_parts": notes_master_created,
                "target_notes_master_part": target_notes_master,
                "api": "PresentationPart.notes_master_part (lazy property; reused or created by python-pptx)",
            },
            "style_scope": (
                "No existing source text run, formula, chart cache or workbook was globally restyled or replaced. "
                "Only inheritance through the selected target layout/master/theme and target notes master changes; "
                "part names, relationship ids and layout/notes-master relationships are intended differences."
            ),
            "unknown_relationship_warning": copier.warnings,
            "warnings": warnings,
            "verification": verification,
            "ordered_origins": ordered,
        }
        # Serialize both sidecars before accepting the candidate.  Temporary files
        # are removed on every failure; an input deck is never modified.
        with tempfile.NamedTemporaryFile(prefix=".native-adapt-origins-", suffix=".json", dir=origins_path.parent, delete=False) as handle:
            origin_temp = Path(handle.name)
        with tempfile.NamedTemporaryFile(prefix=".native-adapt-report-", suffix=".json", dir=report_path.parent, delete=False) as handle:
            report_temp = Path(handle.name)
        write_json(origin_temp, origins)
        write_json(report_temp, report)
        os.replace(candidate, out)
        os.replace(origin_temp, origins_path)
        os.replace(report_temp, report_path)
        candidate = None  # type: ignore[assignment]
        origin_temp = report_temp = None
        return origins, report
    finally:
        for temporary in (candidate, origin_temp, report_temp):
            if temporary is not None and Path(temporary).exists():
                Path(temporary).unlink()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Append every real source slide using a complete related OPC graph and an explicit target layout."
    )
    parser.add_argument("--starting", required=True)
    parser.add_argument("--starting-sha256", required=True)
    parser.add_argument("--template", required=True)
    parser.add_argument("--template-sha256", required=True)
    parser.add_argument("--input-root", default="/input", help="Actual protected input directory; all three outputs must remain outside it")
    parser.add_argument("--layout", required=True, help="Audited zero-based nonnegative integer index, or an exact unique audited layout name")
    parser.add_argument("--out", required=True)
    parser.add_argument("--origins", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument(
        "--allow-template-slides", action="store_true",
        help="Explicitly authorize preserving and appending after existing template slides (never delete them)",
    )
    args = parser.parse_args()
    try:
        origins, report = adapt(args)
        print(json.dumps({
            "presentation": str(Path(args.out).expanduser().resolve()),
            "origins": str(Path(args.origins).expanduser().resolve()),
            "report": str(Path(args.report).expanduser().resolve()),
            "slides_appended": len(origins["ordered_origins"]),
            "verification": report["status"],
            "warnings": len(report["warnings"]),
        }, ensure_ascii=False))
    except (ContractError, ImportError, ValueError, OSError) as error:
        parser.exit(2, f"error: {error}")


if __name__ == "__main__":
    main()
