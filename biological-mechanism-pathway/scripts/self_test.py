#!/usr/bin/env python3
"""Regression checks on the disclosed synthetic biological interface example."""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
EXAMPLE = ROOT / "examples" / "minimal"
SVG_NS = "http://www.w3.org/2000/svg"


class SkillRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="biological-pathway-self-test-")
        self.work = Path(self.temp.name)
        self.env = dict(os.environ)
        self.env["PYTHONPATH"] = str(SCRIPTS)
        self.index = self.work / "source_index.json"
        self.run_script("source_index.py", "--input", str(EXAMPLE / "sources.txt"), "--out", str(self.index))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_script(self, name: str, *args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run([sys.executable, str(SCRIPTS / name), *args], capture_output=True, text=True, env=self.env, timeout=120, check=False)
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

    def model(self) -> dict:
        return json.loads((EXAMPLE / "model.json").read_text(encoding="utf-8"))

    def test_biological_model_and_svg_pass(self) -> None:
        model_path = self.write_model(self.model())
        check = self.work / "model_check.json"
        self.run_script("model_check.py", str(model_path), "--index", str(self.index), "--out", str(check))
        counts = json.loads(check.read_text(encoding="utf-8"))["counts"]
        _, verification = self.render(model_path)
        report = json.loads(verification.read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertEqual((counts["regions"], counts["localizations"]), (3, 4))
        check_by_name = {row["check"]: row for row in report["checks"]}
        self.assertTrue(check_by_name["biological_localization_and_membranes"]["ok"])
        self.assertTrue(check_by_name["biological_nomenclature_preserved"]["ok"])

    def test_changed_quote_and_source_hash_are_rejected(self) -> None:
        model = self.model()
        model["relations"][0]["evidence"][0]["quote"] = "an invented invented relation quote"
        path = self.write_model(model)
        proc = self.run_script("model_check.py", str(path), "--index", str(self.index), expect=1)
        self.assertIn("evidence_quote_not_found", proc.stdout)
        model = self.model()
        model["sources"][0]["sha256"] = "0" * 64
        path = self.write_model(model)
        proc = self.run_script("model_check.py", str(path), "--index", str(self.index), expect=1)
        self.assertIn("source_hash_mismatch", proc.stdout)

    def test_reversed_geometry_is_rejected(self) -> None:
        model_path = self.write_model(self.model())
        svg, _ = self.render(model_path)
        tree = ET.parse(svg)
        root = tree.getroot()
        edge = root.find(f".//{{{SVG_NS}}}g[@data-relation-id='E-LR']")
        line = edge.find(f"{{{SVG_NS}}}line")
        for first, second in (("x1", "x2"), ("y1", "y2")):
            old_first = line.get(first)
            line.set(first, line.get(second))
            line.set(second, old_first)
        tree.write(svg, encoding="utf-8", xml_declaration=True)
        proc = self.run_script("verify_svg.py", str(model_path), "--svg", str(svg), "--out", str(self.work / "tampered.json"), expect=1)
        self.assertIn("marker_geometry_reversed", proc.stdout)

    def test_non_evidence_entity_and_multiple_localizations_are_rejected(self) -> None:
        model = self.model()
        model["entities"][0]["evidence"] = []
        path = self.write_model(model)
        self.run_script("model_check.py", str(path), "--index", str(self.index), expect=1)
        self.run_script("make_schematic.py", str(path), "--out", str(self.work / "refused.svg"), "--report", str(self.work / "refused-layout.json"), expect=1)
        model = self.model()
        model["localizations"].append(copy.deepcopy(model["localizations"][2]))
        path = self.write_model(model)
        proc = self.run_script("model_check.py", str(path), "--index", str(self.index), expect=1)
        self.assertIn("entity_multiple_localizations", proc.stdout)

    def test_broken_transmembrane_geometry_is_rejected(self) -> None:
        model_path = self.write_model(self.model())
        svg, _ = self.render(model_path)
        tree = ET.parse(svg)
        root = tree.getroot()
        node = root.find(f".//{{{SVG_NS}}}g[@data-node-id='R']")
        box = node.find(f"{{{SVG_NS}}}rect[@data-role='node-box']")
        box.set("y", str(float(box.get("y")) + 50))
        tree.write(svg, encoding="utf-8", xml_declaration=True)
        proc = self.run_script("verify_svg.py", str(model_path), "--svg", str(svg), "--out", str(self.work / "bad-membrane.json"), expect=1)
        self.assertIn("transmembrane_span_failed", proc.stdout)

    def test_source_preserving_edit_and_real_exports(self) -> None:
        model, svg = EXAMPLE / "model.json", self.work / "initial.svg"
        self.run_script("make_schematic.py", str(model), "--out", str(svg), "--report", str(self.work / "initial-layout.json"))
        edited, edited_model = self.work / "edited.svg", self.work / "edited-model.json"
        edit_report = self.work / "edit-report.json"
        self.run_script("edit_svg.py", "--svg", str(svg), "--model", str(model), "--edits", str(EXAMPLE / "edits.json"), "--out", str(edited), "--model-out", str(edited_model), "--report", str(edit_report))
        self.assertTrue(json.loads(edit_report.read_text(encoding="utf-8"))["preserved"]["ok"])
        check_model, verification = self.work / "edited-model-check.json", self.work / "edited-verification.json"
        self.run_script("model_check.py", str(edited_model), "--index", str(self.index), "--out", str(check_model))
        self.run_script("verify_svg.py", str(edited_model), "--svg", str(edited), "--out", str(verification))
        out = self.work / "output"
        common = ("--model", str(edited_model), "--source-index", str(self.index), "--verification", str(verification), "--out", str(out))
        self.run_script("export_svg.py", "--svg", str(edited), *common, "--png", "--pdf")
        first = json.loads((out / "export_report.json").read_text(encoding="utf-8"))
        first_png = next(row for row in first["artifacts"] if row["format"] == "png")
        self.assertTrue(first_png["checks"]["unit_is_meter"])
        self.assertTrue(first["ok"])
        self.assertTrue(all(row.get("compliant") for row in first["artifacts"]))
        tree = ET.parse(edited)
        root = tree.getroot()
        old_height = float(root.get("height"))
        new_height = old_height + 200
        root.set("height", str(new_height))
        root.set("viewBox", f"0 0 1200 {new_height:g}")
        title = root.find(f".//{{{SVG_NS}}}text[@id='figure-title']/{{{SVG_NS}}}tspan")
        self.assertIsNotNone(title)
        title.text = "Regression export changed"
        tree.write(edited, encoding="utf-8", xml_declaration=True)
        future = time.time() + 5
        os.utime(edited, (future, future))
        self.run_script("export_svg.py", "--svg", str(edited), *common, "--png", "--pdf")
        second = json.loads((out / "export_report.json").read_text(encoding="utf-8"))
        second_png = next(row for row in second["artifacts"] if row["format"] == "png")
        self.assertEqual(second_png["source_css_dimensions_px"], [1200.0, new_height])
        pdf_text = subprocess.run(["pdftotext", str(out / "figure.pdf"), "-"], capture_output=True, text=True, check=True, timeout=30).stdout
        self.assertIn("Regression export changed", pdf_text)
        for row in second["artifacts"]:
            self.assertLessEqual(abs(row["checks"].get("dpi", [300])[0] - 300), 0.01) if row["format"] == "png" else None
        init_result = self.work / "final-output"
        self.run_script("init_result.py", "--case", str(EXAMPLE / "case.json"), "--output", str(init_result))
        self.run_script("finalize_result.py", "--case", str(EXAMPLE / "case.json"), "--result", str(init_result / "result.json"), "--model", str(edited_model), "--source-index", str(self.index), "--model-check", str(check_model), "--verification", str(verification), "--export-report", str(out / "export_report.json"), "--editable-svg", str(edited), "--edit-report", str(edit_report))
        result = json.loads((init_result / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "complete")
        self.assertEqual(result["content_map"]["counts"]["regions"], 3)
        self.assertIsNotNone(result["export_artifact"])
        self.assertIsNotNone(result["compliance_checks"])


if __name__ == "__main__":
    result = unittest.main(verbosity=2, exit=False)
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
