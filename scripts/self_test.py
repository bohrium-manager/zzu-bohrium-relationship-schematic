#!/usr/bin/env python3
"""Standard-library regression checks on the disclosed synthetic interface example."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
EXAMPLE = ROOT / "examples" / "minimal"
SVG_NS = "http://www.w3.org/2000/svg"


class SkillRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="evidence-schematic-self-test-")
        self.work = Path(self.temp.name)
        self.env = dict(os.environ)
        self.env["PYTHONPATH"] = str(SCRIPTS)
        self.index = self.work / "source_index.json"
        self.run_script("source_index.py", "--input", str(EXAMPLE / "source.txt"), "--out", str(self.index))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_script(self, name: str, *args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run([sys.executable, str(SCRIPTS / name), *args], capture_output=True, text=True, env=self.env, timeout=60, check=False)
        if proc.returncode != expect:
            self.fail(f"{name} returned {proc.returncode}, expected {expect}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        return proc

    def write_model(self, model: dict, name: str = "model.json") -> Path:
        path = self.work / name
        path.write_text(json.dumps(model, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def render(self, model_path: Path) -> tuple[Path, Path]:
        svg = self.work / "figure.svg"
        verification = self.work / "verification.json"
        self.run_script("make_schematic.py", str(model_path), "--out", str(svg), "--report", str(self.work / "layout.json"))
        self.run_script("verify_svg.py", str(model_path), "--svg", str(svg), "--out", str(verification))
        return svg, verification

    def test_evidence_model_and_svg_pass(self) -> None:
        model_path = self.write_model(json.loads((EXAMPLE / "model.json").read_text(encoding="utf-8")))
        self.run_script("model_check.py", str(model_path), "--index", str(self.index), "--out", str(self.work / "model_check.json"))
        _, verification = self.render(model_path)
        self.assertTrue(json.loads(verification.read_text(encoding="utf-8"))["ok"])

    def test_changed_quote_is_rejected(self) -> None:
        model = json.loads((EXAMPLE / "model.json").read_text(encoding="utf-8"))
        model["relations"][0]["evidence"][0]["quote"] = "Kinase A inhibits Protein B in this synthetic example."
        path = self.write_model(model)
        proc = self.run_script("model_check.py", str(path), "--index", str(self.index), expect=1)
        self.assertIn("evidence_quote_not_found", proc.stdout)

    def test_reversed_geometry_is_rejected(self) -> None:
        model_path = self.write_model(json.loads((EXAMPLE / "model.json").read_text(encoding="utf-8")))
        svg, _ = self.render(model_path)
        tree = ET.parse(svg)
        root = tree.getroot()
        edge = root.find(f".//{{{SVG_NS}}}g[@data-relation-id='activation_ab']")
        line = edge.find(f"{{{SVG_NS}}}line")
        for first, second in (("x1", "x2"), ("y1", "y2")):
            old_first = line.get(first)
            line.set(first, line.get(second))
            line.set(second, old_first)
        tree.write(svg, encoding="utf-8", xml_declaration=True)
        proc = self.run_script("verify_svg.py", str(model_path), "--svg", str(svg), "--out", str(self.work / "tampered.json"), expect=1)
        self.assertIn("marker_geometry_reversed", proc.stdout)

    def test_non_evidence_entity_cannot_render(self) -> None:
        model = json.loads((EXAMPLE / "model.json").read_text(encoding="utf-8"))
        model["entities"][0]["evidence"] = []
        path = self.write_model(model)
        self.run_script("model_check.py", str(path), "--index", str(self.index), expect=1)
        self.run_script("make_schematic.py", str(path), "--out", str(self.work / "refused.svg"), "--report", str(self.work / "refused-layout.json"), expect=1)


if __name__ == "__main__":
    result = unittest.main(verbosity=2, exit=False)
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
