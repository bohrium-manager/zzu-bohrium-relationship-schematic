#!/usr/bin/env python3
"""Compose or patch native PPTX objects, preserving the real template and evidence links."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import subprocess
from pathlib import Path
from zipfile import ZipFile

from common import CHART_SCHEMA, DECK_SCHEMA, ContractError, check_evidence, duplicate_free_ids, file_hash, normal_text, normalize_sources, read_box, read_json, safe_slide_title, write_json
from layout import assert_fits, inherited_title_font_size, note_similarity, plain_notes, set_semantics


def geom(prs, box):
    from pptx.util import Emu
    x, y, width, height = box
    return Emu(round(prs.slide_width * x)), Emu(round(prs.slide_height * y)), Emu(round(prs.slide_width * width)), Emu(round(prs.slide_height * height))


def box_of(shape, prs):
    return {"left": shape.left, "top": shape.top, "width": shape.width, "height": shape.height,
            "x": shape.left / prs.slide_width, "y": shape.top / prs.slide_height,
            "w": shape.width / prs.slide_width, "h": shape.height / prs.slide_height}


def normalized_metadata(id: str, kind: str, evidence: list, text: str | None = None, **extra) -> dict:
    result = {"schema": "academic-presentation-element/v1", "element_id": id, "kind": kind, "evidence": evidence}
    if text is not None:
        result["text"] = text
    result.update(extra)
    return result


class DeckBuilder:
    def __init__(self, model: dict, source_index: dict, output_root: Path):
        from pptx import Presentation
        self.model, self.sources = model, normalize_sources(source_index)
        if model.get("schema") != DECK_SCHEMA or not isinstance(model.get("slides"), list) or not model.get("slides"):
            raise ContractError(f"A {DECK_SCHEMA} with at least one slide is required")
        duplicate_free_ids(model["slides"], "deck slides")
        if not isinstance(model.get("case_id"), str) or not model["case_id"]:
            raise ContractError("Preserve the actual nonempty case_id in the presentation model")
        self.output_root = output_root
        self.configuration = model.get("presentation") or {}
        original = self.configuration.get("source_deck")
        self.original_path = Path(original).expanduser().resolve() if isinstance(original, str) else None
        self.original_hash = file_hash(self.original_path) if self.original_path else None
        if self.original_path and self.configuration.get("source_deck_sha256") not in (None, self.original_hash):
            raise ContractError("Starting deck is different from the audited template/source_deck_sha256")
        # Check the actual --out supplied to build(), not a different guessed
        # default filename for a source called presentation.pptx.
        self.prs = Presentation(str(self.original_path)) if self.original_path else Presentation()
        if self.original_path is None:
            from pptx.util import Inches
            size = self.configuration.get("size_inches", [13.333333333, 7.5])
            if not isinstance(size, list) or len(size) != 2 or any(not isinstance(x, (int, float)) or isinstance(x, bool) or x <= 1 for x in size):
                raise ContractError("New presentations require size_inches=[width,height], e.g. 16:9 or 4:3")
            self.prs.slide_width, self.prs.slide_height = Inches(size[0]), Inches(size[1])
        self.slide_count_at_start = len(self.prs.slides)
        self.mode = model.get("operation", "compose")
        if self.mode == "patch" and not self.original_path:
            raise ContractError("patch mode requires an existing actual starting deck")
        if self.mode not in {"compose", "patch"}:
            raise ContractError("operation must be compose or patch")
        if self.mode == "patch":
            for slide in model["slides"]:
                ordinal = slide.get("source_ordinal")
                if slide.get("mode") != "edit" or not isinstance(ordinal, int) or isinstance(ordinal, bool) or not 1 <= ordinal <= self.slide_count_at_start:
                    raise ContractError("Every existing-deck patch needs one actual 1-based source_ordinal and mode=edit")
        self.theme_name = self.configuration.get("font_name")
        self.accent_rgb = self.configuration.get("accent_rgb", "#3667A7")
        if not isinstance(self.accent_rgb, str) or len(self.accent_rgb) != 7 or not self.accent_rgb.startswith("#") or any(char not in "0123456789abcdefABCDEF" for char in self.accent_rgb[1:]):
            raise ContractError("accent_rgb must be a literal #RRGGBB value explicitly selected for the template")
        self.fit_reports, self.records, self.notes_expected = [], [], {}
        self.slide_entries = []
        for identifier in ("expected_slide_count", "max_slide_count"):
            value = self.configuration.get(identifier)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value < 1):
                raise ContractError(f"{identifier} must be a positive integer")
        expected = self.configuration.get("expected_slide_count")
        if expected is not None and self.mode == "patch" and expected != self.slide_count_at_start:
            raise ContractError("A patch that preserves all source slides must meet the expected_slide_count without silently deleting any")
        self.original_parts = self._parts(self.original_path) if self.original_path else {}

    def _parts(self, source):
        if not source:
            return {}
        with ZipFile(source) as archive:
            return {name: hashlib.sha256(archive.read(name)).hexdigest() for name in archive.namelist()
                    if name.startswith(("ppt/slideMasters/", "ppt/slideLayouts/", "ppt/theme/", "ppt/notesMasters/", "ppt/media/"))}

    def layout(self, slide_model):
        requested = slide_model.get("layout")
        if requested is not None:
            if isinstance(requested, int) and not isinstance(requested, bool) and 0 <= requested < len(self.prs.slide_layouts):
                return self.prs.slide_layouts[requested]
            if isinstance(requested, str):
                matching = [layout for layout in self.prs.slide_layouts if layout.name == requested]
                if len(matching) == 1:
                    return matching[0]
                if not matching:
                    raise ContractError(f"Template layout not found: {requested}; use audit_template.py rather than a guessed layout name")
                raise ContractError(f"Duplicate template layout name: {requested}; choose a numeric index")
        for layout in self.prs.slide_layouts:
            if layout.name.casefold() == "title only":
                return layout
        for layout in self.prs.slide_layouts:
            if any("TITLE" in str(ph.placeholder_format.type) and ph.placeholder_format.idx == 0 for ph in layout.placeholders):
                return layout
        raise ContractError("Actual template has no layout with a title placeholder. Do not claim a compliant title without changing the layout strategy.")

    def title_shape(self, slide):
        shape = slide.shapes.title
        if shape is None or not getattr(shape, "has_text_frame", False):
            raise ContractError("Actual chosen layout has no editable title placeholder")
        return shape

    def body_placeholder(self, slide):
        candidates = [shape for shape in slide.placeholders if shape != slide.shapes.title and getattr(shape, "has_text_frame", False)
                      and any(token in str(shape.placeholder_format.type) for token in ("BODY", "OBJECT", "SUBTITLE"))]
        return max(candidates, key=lambda shape: (shape.width or 0) * (shape.height or 0), default=None)

    def font_and_size(self, element, shape, slide, title=False):
        size = element.get("font_size_pt")
        if size is None:
            for paragraph in shape.text_frame.paragraphs:
                if paragraph.font.size is not None:
                    size = paragraph.font.size.pt
                    break
            if size is None:
                size = inherited_title_font_size(shape, slide) if title else 20
                if size is None:
                    size = 28 if title else 20
        if isinstance(size, bool) or not isinstance(size, (int, float)) or not 5 <= size <= 120:
            raise ContractError(f"{element.get('id')}: font_size_pt must be explicit and physical")
        name = element.get("font_name") or self.configuration.get("font_name") or self.theme_name
        minimum = self.configuration.get("min_body_font_pt")
        if not title and isinstance(minimum, (int, float)) and not isinstance(minimum, bool) and element.get("kind") not in {"reference"} and size < minimum:
            raise ContractError(f"{element.get('id')}: requested font {size} pt violates the work-order minimum {minimum} pt")
        return name, float(size)

    def set_text(self, slide, element, shape):
        paragraphs = element.get("paragraphs") if "paragraphs" in element else [element]
        if not isinstance(paragraphs, list) or not paragraphs:
            raise ContractError(f"{element['id']}: no text provided")
        for row in paragraphs:
            if not isinstance(row, dict) or not isinstance(row.get("text"), str) or not normal_text(row["text"]):
                raise ContractError(f"{element['id']}: each scientific paragraph needs nonempty text")
            row["evidence_labels"] = [] if element.get("kind") == "reference" else check_evidence(row.get("evidence"), self.sources, f"{element['id']} text")
        font, size = self.font_and_size(element, shape, slide, title=element.get("kind") == "title")
        fit = assert_fits("\n".join(row["text"] for row in paragraphs), box_of(shape, self.prs), size, font,
                          any(row.get("bold", False) for row in paragraphs), owner=element["id"],
                          max_lines=element.get("max_lines"))
        self.fit_reports.append({"element_id": element["id"], **fit})
        old_styles = [copy.deepcopy(run._r.rPr) for paragraph in shape.text_frame.paragraphs for run in paragraph.runs if run._r.rPr is not None]
        frame = shape.text_frame
        frame.clear()
        frame.word_wrap = True
        # Auto-fit shrinking was a failure mode in the real task; do not enable it.
        from pptx.enum.text import MSO_AUTO_SIZE
        frame.auto_size = MSO_AUTO_SIZE.NONE
        for number, row in enumerate(paragraphs):
            paragraph = frame.paragraphs[0] if number == 0 else frame.add_paragraph()
            paragraph.text = row["text"]
            if old_styles:
                for run in paragraph.runs:
                    if run._r.rPr is not None:
                        run._r.remove(run._r.rPr)
                    run._r.insert(0, copy.deepcopy(old_styles[0]))
            if element.get("nested_levels"):
                paragraph.level = number
            if element.get("font_name"):
                paragraph.font.name = font
            if element.get("font_size_pt") is not None:
                from pptx.util import Pt
                paragraph.font.size = Pt(size)
            if element.get("color"):
                from pptx.dml.color import RGBColor
                foreground = element["color"].replace("#", "")
                if len(foreground) != 6:
                    raise ContractError(f"{element['id']}: text color must be #RRGGBB")
                paragraph.font.color.rgb = RGBColor.from_string(foreground)
        metadata = normalized_metadata(element["id"], "reference" if element.get("kind") == "reference" else "text", [{"paragraph": number, "text": row["text"], "evidence": row.get("evidence", []), "labels": row["evidence_labels"]} for number, row in enumerate(paragraphs)], paragraphs=paragraphs)
        set_semantics(shape, metadata)
        return {"shape_id": shape.shape_id, "box": box_of(shape, self.prs), "metadata": metadata, "text": [row["text"] for row in paragraphs]}

    def _new_text(self, slide, element):
        from pptx.enum.shapes import MSO_SHAPE
        from pptx.dml.color import RGBColor
        coordinates = read_box(element)
        if element.get("shape_style", "box") == "flow_node":
            shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, *geom(self.prs, coordinates))
            shape.fill.background()
            shape.shadow.inherit = False
            element.setdefault("color", "#183655")
            shape.line.color.rgb = RGBColor.from_string(self.accent_rgb[1:])
            shape.line.width = 12000
        else:
            shape = slide.shapes.add_textbox(*geom(self.prs, coordinates))
        return self.set_text(slide, element, shape)

    def _edit_shape(self, slide, element, prs_slide):
        target = element.get("target_shape_id")
        if not isinstance(target, int) or isinstance(target, bool):
            raise ContractError(f"{element['id']}: editing an existing object requires its audited target_shape_id")
        matches = [shape for shape in slide.shapes if shape.shape_id == target]
        if len(matches) != 1:
            raise ContractError(f"{element['id']}: target_shape_id {target} not found or repeated")
        shape = matches[0]
        if not getattr(shape, "has_text_frame", False):
            raise ContractError(f"{element['id']}: target is not an editable text shape; no picture/chart will be relabeled to pretend it was edited")
        old = shape.text
        populated = [paragraph for paragraph in shape.text_frame.paragraphs if normal_text(paragraph.text)]
        mixed_runs = any(len([run for run in paragraph.runs if run.text]) > 1 for paragraph in populated)
        if len(populated) > 1 or mixed_runs or "<m:oMath" in shape._element.xml:
            raise ContractError(f"{element['id']}: this target has multiple styled paragraphs, mixed runs or equations. Preserve it and report this unsupported rich-text patch as partial; do not flatten it. Supported direct replacement is one sourced plain paragraph.")
        result = self.set_text(slide, element, shape)
        self.records.append({"slide": prs_slide, "element_id": element["id"], "existing_shape_id": target,
                             "old_text": old, "new_text": shape.text, "recorded_change": "plain text replacement with evidence; geometry and rich legacy objects preserved"})
        return result

    def figure(self, slide, element):
        path = Path(element.get("file", "")).expanduser().resolve()
        if file_hash(path) != element.get("artifact_sha256"):
            raise ContractError(f"{element['id']}: rendered figure artifact hash mismatch")
        provenance = element.get("artifact_provenance")
        if isinstance(provenance, dict):
            if provenance.get("source_id") not in self.sources or self.sources[provenance["source_id"]]["sha256"] != provenance.get("source_sha256"):
                raise ContractError(f"{element['id']}: figure artifact is not tied to the same source")
            if file_hash(path) != provenance.get("artifact_sha256"):
                raise ContractError(f"{element['id']}: figure crop manifest is stale")
        elif element.get("source_id") in self.sources and Path(self.sources[element["source_id"]]["_resolved_path"]).resolve() != path:
            raise ContractError(f"{element['id']}: image path does not match the source inventory")
        elif not isinstance(provenance, dict):
            raise ContractError(f"{element['id']}: provide artifact_provenance from figure_crop.py for a PDF crop, or cite an original indexed image")
        labels = check_evidence(element.get("evidence"), self.sources, element["id"] + " figure caption")
        metadata = normalized_metadata(element["id"], "figure", element["evidence"], artifact_sha256=file_hash(path), provenance=provenance, labels=labels)
        x, y, width, height = read_box(element)
        left, top, target_width, target_height = geom(self.prs, (x, y, width, height))
        shape = slide.shapes.add_picture(str(path), left, top, width=target_width)
        # Keep the actual aspect ratio; fit both axes and center the untouched original crop.
        if shape.height > target_height:
            slide.shapes._spTree.remove(shape._element)
            shape = slide.shapes.add_picture(str(path), left, top, height=target_height)
        shape.left = left + round((target_width - shape.width) / 2)
        shape.top = top + round((target_height - shape.height) / 2)
        set_semantics(shape, metadata)
        return {"shape_id": shape.shape_id, "box": box_of(shape, self.prs), "metadata": metadata, "text": []}

    def chart(self, slide, element):
        from pptx.chart.data import CategoryChartData, XyChartData
        from pptx.dml.color import RGBColor
        from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
        from pptx.oxml.xmlchemy import OxmlElement
        from pptx.util import Pt
        data = read_json(element["chart_data"])
        if data.get("schema") != CHART_SCHEMA:
            raise ContractError(f"{element['id']}: chart data must first be validated by source_data.py")
        if self.sources.get(data.get("source_id"), {}).get("sha256") != data.get("source_sha256"):
            raise ContractError(f"{element['id']}: chart original dataset hash no longer matches")
        labels = check_evidence(element.get("evidence"), self.sources, element["id"] + " chart")
        if element.get("chart_data_hash") not in (None, file_hash(element["chart_data"])):
            raise ContractError("Validated chart definition changed after review")
        chart_type = data["type"]
        if chart_type == "scatter":
            data_spec = XyChartData()
            for series in data["series"]:
                line = data_spec.add_series(series["name"])
                for coords, value in zip(data["x_values"], [row["value"] for row in series["values"]]):
                    line.add_data_point(coords, value)
            enum = XL_CHART_TYPE.XY_SCATTER_LINES_NO_MARKERS
        else:
            data_spec = CategoryChartData()
            data_spec.categories = data["categories"]
            for series in data["series"]:
                data_spec.add_series(series["name"], [row["value"] for row in series["values"]])
            enum = {"bar": XL_CHART_TYPE.COLUMN_CLUSTERED, "grouped_bar": XL_CHART_TYPE.COLUMN_CLUSTERED, "line": XL_CHART_TYPE.LINE_MARKERS}[chart_type]
        x, y, width, height = read_box(element)
        frame = slide.shapes.add_chart(enum, *geom(self.prs, (x, y, width, height)), data_spec)
        chart = frame.chart
        chart.has_title = False
        chart.has_legend = len(data["series"]) > 1
        if chart.has_legend:
            chart.legend.position = XL_LEGEND_POSITION.BOTTOM
            chart.legend.include_in_layout = False
            chart.legend.font.size = Pt(11)
        for axis in (chart.category_axis, chart.value_axis):
            axis.tick_labels.font.size = Pt(11)
        chart.value_axis.has_title = True
        axis_title = data.get("axis_title") or data["unit_y"]
        chart.value_axis.axis_title.text_frame.text = axis_title
        chart.value_axis.axis_title.text_frame.paragraphs[0].font.size = Pt(12)
        if element.get("data_labels"):
            from pptx.enum.chart import XL_LABEL_POSITION
            plot = chart.plots[0]
            plot.has_data_labels = True
            plot.data_labels.show_value = True
            has_errors = any(series.get("error") for series in data["series"])
            position = element.get("data_label_position", "INSIDE_BASE" if has_errors and chart_type in {"bar", "grouped_bar"} else "INSIDE_END")
            if position not in XL_LABEL_POSITION.__members__:
                raise ContractError(f"Unknown native data_label_position: {position}; inspect the actual chart rather than removing source error bars")
            plot.data_labels.position = XL_LABEL_POSITION[position]
            plot.data_labels.number_format = element.get("number_format", "General")
            plot.data_labels.font.size = Pt(11)
        if self.theme_name:
            chart.value_axis.tick_labels.font.name = self.theme_name
            chart.category_axis.tick_labels.font.name = self.theme_name
        for number, series in enumerate(chart.series):
            color = element.get("series_colors", [])[number] if number < len(element.get("series_colors", [])) else self.accent_rgb
            if not isinstance(color, str) or len(color) != 7 or not color.startswith("#") or any(char not in "0123456789abcdefABCDEF" for char in color[1:]):
                raise ContractError("Chart series_colors must be #RRGGBB")
            series.format.line.color.rgb = RGBColor.from_string(color[1:])
            if chart_type in {"bar", "grouped_bar"}:
                series.format.fill.solid()
                series.format.fill.fore_color.rgb = RGBColor.from_string(color[1:])
        # Error bars are native DrawingML c:numLit objects, not inferred statistics.
        for cseries, native_series in zip(data["series"], chart.plots[0]._element.ser_lst):
            if not cseries.get("error"):
                continue
            errors = cseries["error"]
            bars = OxmlElement("c:errBars")
            for name, value in (("c:errDir", "y"), ("c:errBarType", "both"), ("c:errValType", "cust"), ("c:noEndCap", "0")):
                node = OxmlElement(name); node.set("val", value); bars.append(node)
            for direction in ("plus", "minus"):
                outer = OxmlElement("c:" + direction); literal = OxmlElement("c:numLit")
                fmt = OxmlElement("c:formatCode"); fmt.text = "General"; literal.append(fmt)
                count = OxmlElement("c:ptCount"); count.set("val", str(len(errors["magnitudes"]))); literal.append(count)
                for index, value in enumerate(errors["magnitudes"]):
                    point = OxmlElement("c:pt"); point.set("idx", str(index))
                    key = OxmlElement("c:v"); key.text = str(value); point.append(key); literal.append(point)
                outer.append(literal); bars.append(outer)
            native_series.insert_element_before(bars, "c:cat", "c:val", "c:xVal", "c:yVal")
        metadata = normalized_metadata(element["id"], "chart", element["evidence"], labels=labels, chart_data=data,
                                     drawingml="native c:chart with editable embedded workbook")
        set_semantics(frame, metadata)
        return {"shape_id": frame.shape_id, "box": box_of(frame, self.prs), "metadata": metadata, "text": [series["name"] for series in data["series"]]}

    def prepare_slide(self, slide, slide_model, ordinal):
        duplicate_free_ids(slide_model.get("elements", []), slide_model["id"])
        preserve_title = slide_model.get("mode") == "edit" and "title" not in slide_model
        title = safe_slide_title(slide_model.get("title"), slide_model["id"]) if not preserve_title else ""
        shape = slide.shapes.title if preserve_title else self.title_shape(slide)
        original_title = shape.text if shape is not None else ""
        if preserve_title:
            title = original_title
        original_notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
        if not preserve_title and slide_model.get("title_kind") not in {"navigation", "scientific"}:
            raise ContractError(f"{slide_model['id']}: declare title_kind=navigation or scientific")
        evidence = [] if preserve_title else slide_model.get("evidence", [])
        labels = check_evidence(evidence, self.sources, slide_model["id"] + " slide title") if slide_model.get("title_kind") == "scientific" else []
        title_element = {"id": slide_model["id"] + "__title", "kind": "title", "text": title, "evidence": evidence, "font_name": slide_model.get("title_font_name")}
        if slide_model.get("title_font_size_pt") is not None:
            title_element["font_size_pt"] = slide_model["title_font_size_pt"]
        if preserve_title:
            title_metadata = normalized_metadata(title_element["id"], "preserved_title", [], title, original_shape_id=shape.shape_id if shape is not None else None)
        elif slide_model.get("title_kind") == "navigation":
            font, size = self.font_and_size(title_element, shape, slide, title=True)
            fit = assert_fits(title, box_of(shape, self.prs), size, font, True, owner=title_element["id"], max_lines=3)
            self.fit_reports.append({"element_id": title_element["id"], **fit})
            shape.text = title
            shape.text_frame.word_wrap = True
            if slide_model.get("title_font_name"):
                shape.text_frame.paragraphs[0].font.name = font
            title_metadata = normalized_metadata(title_element["id"], "navigation_title", [], title)
            set_semantics(shape, title_metadata)
        else:
            self.set_text(slide, title_element, shape)
            title_metadata = normalized_metadata(title_element["id"], "scientific_title", evidence, title)
            set_semantics(shape, title_metadata)
        shapes, labels_all = [{"element_id": title_element["id"], "text": title, "kind": title_metadata["kind"], "evidence": evidence}], list(evidence)
        for element in slide_model.get("elements", []):
            if not isinstance(element, dict) or not isinstance(element.get("id"), str):
                raise ContractError("Every slide element needs a unique string id")
            kind = element.get("kind")
            if slide_model.get("mode") == "edit":
                existing = element.get("target_shape_id")
                if existing is not None:
                    result = self._edit_shape(slide, element, ordinal)
                else:
                    result = self._new_text(slide, element)
            elif kind == "text":
                if element.get("box"):
                    result = self._new_text(slide, element)
                else:
                    ph = self.body_placeholder(slide)
                    if ph is None or getattr(ph, "text", "").strip() and slide_model.get("mode") != "edit":
                        ph = None
                    result = self._new_text(slide, {**element, "box": element.get("alternative_box")}) if ph is None else self.set_text(slide, element, ph)
            elif kind == "flow":
                steps = element.get("paragraphs")
                if not isinstance(steps, list) or not 2 <= len(steps) <= 6:
                    raise ContractError(f"{element['id']}: ordered method flow needs 2–6 evidence-bound steps")
                x, y, w, h = read_box(element)
                width, gap = (w - .045 * (len(steps) - 1)) / len(steps), .045
                objects = []
                groups, ids = [], []
                for number, step in enumerate(steps):
                    child = {**element, **step, "kind": step.get("kind", "text"), "id": element["id"] + "_" + step["id"],
                             "box": [x + number * (width + gap), y, width, h], "font_size_pt": element.get("font_size_pt", 18)}
                    child["paragraphs"] = [step]
                    child["shape_style"] = "flow_node"
                    objects.append(self._new_text(slide, child))
                    ids.append(child["id"])
                metadata = normalized_metadata(element["id"], "ordered_flow", element.get("evidence", []), step_ids=ids)
                result = {"metadata": metadata, "box": box_of(shape, self.prs), "text": [step["text"] for step in steps], "native_editability": "one native text shape per method step"}
            elif kind == "figure":
                if slide_model.get("mode") == "edit":
                    raise ContractError("Existing figure replacement needs the explicit source-preserving edit_deck workflow, not a guessed new picture")
                result = self.figure(slide, element)
            elif kind == "chart":
                if slide_model.get("mode") == "edit":
                    raise ContractError("Replace an existing chart only through a documented edit patch; no hidden chart deletion")
                result = self.chart(slide, element)
            else:
                raise ContractError(f"{element['id']}: unsupported element kind {kind}")
            shapes.append({"element_id": element["id"], "kind": kind, "evidence": element.get("evidence", result["metadata"].get("evidence", [])), "text": result.get("text", []),
                           "native_text_shapes": result.get("shape_id") or [object["shape_id"] for object in objects] if kind == "flow" or slide_model.get("mode") == "edit" else result.get("shape_id")})
        notes = slide_model.get("notes")
        if isinstance(notes, dict):
            check_evidence(notes.get("evidence"), self.sources, slide_model["id"] + " notes")
            if notes.get("mode") == "preserve" and normal_text(notes.get("body", "")):
                raise ContractError("notes.mode=preserve conflicts with a nonempty new notes.body; choose append or replace explicitly")
        note_mode = notes.get("mode", "append") if isinstance(notes, dict) else "preserve"
        if note_mode not in {"append", "replace", "preserve"}:
            raise ContractError(f"{slide_model['id']}: speaker-note mode must be append, replace or preserve")
        if slide_model.get("mode") == "edit" and note_mode == "preserve":
            if not original_notes.strip():
                raise ContractError(f"{slide_model['id']}: there are no existing speaker notes to preserve; supply an explanatory notes.body")
            self.notes_expected[slide_model["id"]] = original_notes
        else:
            note_body = plain_notes(notes)
            if not note_body:
                raise ContractError(f"{slide_model['id']}: speaker notes must be explicitly supplied, not copied from visible text")
            if note_similarity(note_body, [title] + [shape_item["text"] for shape_item in shapes if isinstance(shape_item["text"], str)]):
                raise ContractError(f"{slide_model['id']}: notes must add explanation/transition rather than copy the page")
            index_text = "Evidence index: content_map.json; slide id=" + slide_model["id"]
            if slide_model.get("mode") == "edit" and note_mode == "append" and original_notes.strip():
                frames = slide.notes_slide.notes_text_frame
                frames.add_paragraph().text = note_body
                frames.add_paragraph().text = ""
                frames.add_paragraph().text = index_text
                self.notes_expected[slide_model["id"]] = frames.text
            else:
                self.notes_expected[slide_model["id"]] = note_body + "\n\n" + index_text
                slide.notes_slide.notes_text_frame.text = self.notes_expected[slide_model["id"]]
        if slide_model.get("mode") == "edit":
            self.records.append({"source_ordinal": ordinal, "target": "existing title and speaker-note text body",
                                 "old_title": original_title, "new_title": title,
                                 "old_speaker_notes": original_notes, "new_speaker_notes": self.notes_expected[slide_model["id"]],
                                 "authorization": "Explicit source_ordinal plus audited target_shape_id for each content edit; no wholesale slide reconstruction"})
        references = []
        for element in slide_model.get("elements", []):
            if element.get("kind") == "chart":
                chart_record = read_json(element["chart_data"])
                error_labels = []
                for series in chart_record.get("series", []):
                    error = series.get("error")
                    if error:
                        error_labels.append(f"Error bars: {error['meaning']} ({error['unit']})")
                references.extend(dict.fromkeys(error_labels))
        seen = set()
        for element in slide_model.get("elements", []):
            paragraphs = element.get("paragraphs", [element])
            for row in paragraphs:
                for item in row.get("evidence", []):
                    key = (item.get("source_id"), item.get("display"))
                    if key not in seen:
                        references.append(item.get("display") or item["source_id"]); seen.add(key)
        if notes and isinstance(notes, dict):
            references.append("Notes: content_map.json#" + slide_model["id"])
        if slide_model.get("title_kind") == "scientific":
            references.extend(item.get("display", item["source_id"]) for item in evidence)
        footer_text = "Source: " + "; ".join(dict.fromkeys(references))
        box = slide_model.get("citation_box") or self.configuration.get("citation_box", [.055, .900, .890, .044])
        footer = {"id": slide_model["id"] + "__sources", "kind": "reference", "text": footer_text,
                  "box": box, "font_size_pt": slide_model.get("citation_font_size_pt", 10), "max_lines": slide_model.get("citation_max_lines", 3),
                  "font_name": slide_model.get("citation_font_name"), "number_as_navigation": True}
        if slide_model.get("mode") == "edit":
            candidates = []
            for original_shape in slide.shapes:
                description = original_shape._element.xpath(".//p:cNvPr")[0].get("descr", "")
                try:
                    metadata = json.loads(description) if description.startswith("{") else {}
                    kind = metadata.get("kind") if metadata.get("schema") == "academic-presentation-element/v1" else None
                except json.JSONDecodeError:
                    kind = None
                if kind == "reference":
                    candidates.append(original_shape)
            target_id = slide_model.get("reference_target_shape_id")
            if target_id is not None:
                cited = [shape for shape in slide.shapes if shape.shape_id == target_id]
                if len(cited) != 1:
                    raise ContractError(f"{slide_model['id']}: reference_target_shape_id did not resolve uniquely")
                citation_shape = cited[0]
            elif len(candidates) == 1:
                citation_shape = candidates[0]
            elif len(candidates) > 1:
                raise ContractError(f"{slide_model['id']}: multiple generated source labels exist; select the actual reference_target_shape_id")
            else:
                citation_shape = None
            action = slide_model.get("reference_action", "append")
            if action not in {"append", "preserve", "create"}:
                raise ContractError("reference_action must be append, preserve or create")
            if citation_shape is not None and action == "create":
                raise ContractError("Do not overlay a new citation on an existing source box; select append or preserve")
            if citation_shape is not None and action == "append":
                footer["target_shape_id"] = citation_shape.shape_id
                old_source = citation_shape.text.strip()
                if old_source.startswith("Source: "):
                    old_source = old_source[len("Source: "):]
                footer["text"] = "Source: " + "; ".join(dict.fromkeys([old_source, *references]))
                self._edit_shape(slide, footer, ordinal)
                footer_text = footer["text"]
            elif action == "preserve":
                footer_text = citation_shape.text if citation_shape is not None else "No new source footer was inserted; new evidence remains bound in the shape metadata and content_map"
            else:
                self._new_text(slide, footer)
        else:
            self._new_text(slide, footer)
        entry = {"ordinal": ordinal, "id": slide_model["id"], "title": title, "layout": slide.slide_layout.name,
                 "source_ordinal": slide_model.get("source_ordinal"), "modified": slide_model.get("mode") == "edit" or self.mode != "patch",
                 "evidence": shapes, "speaker_notes": self.notes_expected[slide_model["id"]],
                  "speaker_note_mode": note_mode, "speaker_notes_evidence": notes.get("evidence", []) if isinstance(notes, dict) else [],
                  "original_speaker_notes_retained": note_mode in {"append", "preserve"} if slide_model.get("mode") == "edit" else False,
                 "source_reference": footer_text, "fit_checks": self.fit_reports}
        self.slide_entries.append(entry)
        return entry

    def build(self, output):
        if self.original_path and output.expanduser().resolve() == self.original_path:
            raise ContractError("Refusing to overwrite the exact original starting deck")
        if self.configuration.get("source_deck_required") and not self.configuration.get("source_deck_sha256"):
            raise ContractError("An audited source_deck_sha256 is mandatory for an actual template/starting-deck work order")
        if self.configuration.get("source_deck_required") and not self.original_path:
            raise ContractError("This work order requires the actual source deck/template; no blank default template may be substituted")
        if self.mode == "patch":
            for number, slide in enumerate(self.prs.slides, 1):
                matching = [item for item in self.model["slides"] if item.get("source_ordinal") == number and item.get("mode") == "edit"]
                if matching:
                    if len(matching) > 1:
                        raise ContractError(f"Two patch slide records target source slide {number}")
                    self.prepare_slide(slide, matching[0], number)
        for number, slide_model in enumerate(self.model["slides"], self.slide_count_at_start + 1):
            if self.mode == "patch" or slide_model.get("mode") == "edit":
                if slide_model.get("mode") != "edit":
                    raise ContractError("compose mode cannot edit an existing slide without declaring mode=edit/source_ordinal")
                continue
            slide = self.prs.slides.add_slide(self.layout(slide_model))
            self.prepare_slide(slide, slide_model, number)
        count = self.configuration.get("expected_slide_count")
        if count is not None and len(self.prs.slides) != count:
            raise ContractError(f"Actual final slide count {len(self.prs.slides)} differs from required {count}")
        cap = self.configuration.get("max_slide_count")
        if cap is not None and len(self.prs.slides) > cap:
            raise ContractError(f"Final slide count exceeds work-order maximum {cap}")
        if len(self.prs.slides) == self.slide_count_at_start and self.mode == "compose" and self.configuration.get("allow_zero_additions") is not True:
            raise ContractError("No new presentation content was produced")
        output.parent.mkdir(parents=True, exist_ok=True)
        self.prs.save(str(output))
        saved_parts = self._parts(output)
        protected_changes = sorted(name for name, digest in self.original_parts.items() if saved_parts.get(name) != digest)
        if protected_changes:
            raise ContractError(f"Protected original master/layout/theme/media changed: {protected_changes[:8]}")
        map_data = {"schema": "academic-presentation-content-map/v1", "case_id": self.model.get("case_id"),
                    "deck_schema": self.model["schema"], "operation": self.mode, "presentation": output.name,
                    "source_deck": {"path": str(self.original_path), "sha256": self.original_hash} if self.original_path else None,
                    "original_slide_count": self.slide_count_at_start, "final_slide_count": len(self.prs.slides),
                    "preserved_original_master_layout_theme_media": not protected_changes,
                    "preserved_parts": self.original_parts, "change_records": self.records,
                    "slides": self.export_slide_entries(), "notes": self.notes_expected,
                    "fig_table_label_policy": "Preserve the source figure/table identity, units and captions. Distinguish paper original visuals from displays computed from source rows.",
                    "editability": {"text_and_flow": "native p:sp text and DrawingML", "charts": "native c:chart plus embedded XLSX", "figures": "cropped original images remain movable/editable; internal figure content is not falsely claimed to be newly editable"},
                    "uncertainty": self.model.get("uncertainty", []), "rendering": "Report the actual PDF/PNG export; no visual completeness is claimed by creating the OOXML package."}
        return map_data

    def export_slide_entries(self):
        result = []
        for index, slide in enumerate(self.prs.slides, 1):
            written = next((state for state in self.slide_entries if state["ordinal"] == index), None)
            native = {"text_shapes": sum(1 for shape in slide.shapes if getattr(shape, "has_text_frame", False)),
                      "native_chart_shapes": sum(1 for shape in slide.shapes if getattr(shape, "has_chart", False)),
                      "native_text_present": any(getattr(shape, "has_text_frame", False) and shape.text for shape in slide.shapes),
                      "layout": slide.slide_layout.name, "slide_id": slide.slide_id,
                      "shape_inventory": [{"shape_id": shape.shape_id, "name": shape.name, "type": str(shape.shape_type)} for shape in slide.shapes]}
            if written:
                result.append({**written, **native})
            else:
                # A slide untouched by a patch is not misrepresented as absent or as scientifically revalidated.
                result.append({"ordinal": index, "id": f"preserved_original_slide_{index}", "status": "preserved_unchanged_not_revalidated",
                               "model_elements": [], "notes": slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else "", **native})
        return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--sources", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--content-map", required=True)
    args = parser.parse_args()
    try:
        model = read_json(args.model)
        builder = DeckBuilder(model, read_json(args.sources), Path(args.out).resolve().parent)
        mapping = builder.build(Path(args.out).resolve())
        write_json(args.content_map, mapping)
        print(json.dumps({"presentation": str(Path(args.out).resolve()), "content_map": str(Path(args.content_map).resolve()), "slides": mapping["final_slide_count"], "template_parts_preserved": mapping["preserved_original_master_layout_theme_media"]}, ensure_ascii=False))
    except (ContractError, ImportError, ValueError) as error:
        parser.exit(2, f"error: {error}")

if __name__ == "__main__":
    main()
