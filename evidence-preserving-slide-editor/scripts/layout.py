"""Font-aware text fitting. Never silently truncate or shrink scientific text."""
from __future__ import annotations

import subprocess
from functools import lru_cache
from xml.etree import ElementTree as ET

from PIL import ImageFont
from common import ContractError, normal_text

NS = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main", "p": "http://schemas.openxmlformats.org/presentationml/2006/main"}


def semantic_attr(element: dict) -> str:
    import json
    return json.dumps(element, ensure_ascii=False, separators=(",", ":"))


def shape_nv(shape):
    """Return a text/picture/graphic-frame cNvPr, not a placeholder's mesh."""
    nodes = shape._element.xpath(".//p:cNvPr")
    if not nodes:
        raise ContractError("Shape has no OOXML cNvPr metadata holder")
    return nodes[0]


def set_semantics(shape, semantic: dict) -> None:
    # Keep existing alt text inside the edit record rather than silently deleting it.
    node = shape_nv(shape)
    if node.get("descr") and not node.get("descr", "").startswith("{\"schema\":"):
        semantic = dict(semantic)
        semantic.setdefault("original_alt_text", node.get("descr"))
    node.set("descr", semantic_attr(semantic))


def plain_notes(notes: dict | str) -> str:
    body = notes if isinstance(notes, str) else notes.get("body", "") if isinstance(notes, dict) else ""
    if not isinstance(body, str):
        raise ContractError("Speaker notes must contain text")
    return body.strip()


def _font_path(family: str | None, bold: bool = False) -> str | None:
    if not family:
        return None
    spec = family + (":style=Bold" if bold else ":style=Regular")
    result = subprocess.run(["fc-match", "--format=%{file}\n", spec], capture_output=True, text=True, timeout=10)
    return result.stdout.strip() if result.returncode == 0 else None


@lru_cache(maxsize=64)
def _glyph(family: str | None, bold: bool, size_px: int):
    path = _font_path(family, bold)
    try:
        return ImageFont.truetype(path, size_px) if path else ImageFont.load_default(size=size_px)
    except OSError:
        return ImageFont.load_default(size=size_px)


def _break_lines(text: str, width_px: int, font) -> list[str]:
    """Prefer word boundaries; split long CJK strings/tokens only to fit."""
    lines: list[str] = []
    for raw in text.replace("\r", "").split("\n"):
        current = ""
        for word in raw.split(" "):
            candidate = (current + " " + word).strip()
            if current and font.getlength(candidate) <= width_px:
                current = candidate
                continue
            if candidate and font.getlength(candidate) <= width_px:
                current = candidate
                continue
            if current:
                lines.append(current)
                current = ""
            token = word
            chunk = ""
            for character in token:
                next_chunk = chunk + character
                if chunk and font.getlength(next_chunk) > width_px:
                    lines.append(chunk)
                    chunk = character
                else:
                    chunk = next_chunk
            current = chunk
        lines.append(current)
    return lines


def required_text_height(text: str, width_pt: float, size_pt: float,
                         family: str | None, bold: bool = False, spacing_after_pt: float = 5) -> tuple[float, int]:
    """Measure real font outlines at 4 px/pt; reserve both text-frame margins."""
    if width_pt <= 26 or size_pt < 1:
        raise ContractError(f"Text box is too narrow/small for rendering: {width_pt:.1f} pt wide, {size_pt:g} pt")
    font = _glyph(family, bool(bold), round(size_pt * 4))
    lines = _break_lines(normal_text(text), round((width_pt - 22) * 4), font)
    line_height = size_pt * 1.23
    return len(lines) * line_height + spacing_after_pt + 10, len(lines)


def inherited_title_font_size(shape, slide) -> float | None:
    """Read the actual title/layout/master size chain; never infer it from slide thumbnails."""
    def direct_font_size(obj) -> float | None:
        if not getattr(obj, "has_text_frame", False):
            return None
        # Reading a python-pptx Font can materialize default rPr nodes. Use XML
        # for source layouts so a measurement cannot silently mutate the template.
        for paragraph in obj._element.xpath("./p:txBody/a:p"):
            for node in paragraph.xpath("./a:pPr/a:defRPr | ./a:r/a:rPr | ./a:fld/a:rPr"):
                if node.get("sz"):
                    try:
                        value = float(node.get("sz")) / 100
                        if value > 0:
                            return value
                    except ValueError:
                        return None
        for node in obj._element.xpath("./p:txBody/a:lstStyle//a:defRPr"):
            if node.get("sz"):
                try:
                    value = float(node.get("sz")) / 100
                    if value > 0:
                        return value
                except ValueError:
                    return None
        return None
    size = direct_font_size(shape)
    if size is not None:
        return size
    if getattr(shape, "is_placeholder", False):
        index = shape.placeholder_format.idx
        for placeholder in slide.slide_layout.placeholders:
            if placeholder.placeholder_format.idx == index:
                size = direct_font_size(placeholder)
                if size is not None:
                    return size
    nodes = slide.slide_layout.slide_master.element.xpath("./p:txStyles/p:titleStyle/a:lvl1pPr/a:defRPr")
    if nodes and nodes[0].get("sz"):
        try:
            value = float(nodes[0].get("sz")) / 100
            return value if value > 0 else None
        except ValueError:
            return None
    return None


def assert_fits(text: str, box: dict, size_pt: float, family: str | None,
                bold: bool = False, owner: str = "text", max_lines: int | None = None) -> dict:
    width_pt, height_pt = box["width"] / 12700, box["height"] / 12700
    needed, lines = required_text_height(text, width_pt, size_pt, family, bold)
    if needed > height_pt + 0.5 or max_lines is not None and lines > max_lines:
        raise ContractError(f"{owner}: needs {needed:.1f} pt height/{lines} lines at {size_pt:g} pt, "
                            f"but only {height_pt:.1f} pt is available. Rewrite from evidence, widen/reflow within the template, "
                            "or use another allowed slide; text was not truncated or auto-shrunk.")
    return {"font_size_pt": size_pt, "estimated_lines": lines, "required_height_pt": needed,
            "fit_method": "fc-match and real font glyph metrics; final rendered preview still required"}


def note_similarity(notes: str, texts: list[str]) -> bool:
    note = normal_text(notes)
    body = normal_text(" ".join(texts))
    return not body or note == body or note == normal_text("Evidence index: content_map.json " + body)
