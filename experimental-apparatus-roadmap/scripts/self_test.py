#!/usr/bin/env python3
"""Regression checks on the disclosed synthetic apparatus interface example."""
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
        self.temp = tempfile.TemporaryDirectory(prefix="experimental-apparatus-self-test-")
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

    def model(self) -> dict:
        return json.loads((EXAMPLE / "model.json").read_text(encoding="utf-8"))

    def render(self, model_path: Path) -> tuple[Path, Path]:
        svg, verification = self.work / "figure.svg", self.work / "verification.json"
        self.run_script("make_schematic.py", str(model_path), "--out", str(svg), "--report", str(self.work / "layout.json"))
        self.run_script("verify_svg.py", str(model_path), "--svg", str(svg), "--out", str(verification))
        return svg, verification

    def test_apparatus_ports_steps_and_media_pass(self) -> None:
        model_path = self.write_model(self.model())
        check = self.work / "model_check.json"
        self.run_script("model_check.py", str(model_path), "--index", str(self.index), "--out", str(check))
        counts = json.loads(check.read_text(encoding="utf-8"))["counts"]
        _, verification = self.render(model_path)
        report = json.loads(verification.read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertEqual((counts["ports"], counts["numbered_steps"]), (10, 5))
        checks = {row["check"]: row for row in report["checks"]}
        self.assertTrue(checks["apparatus_ports_alignment"]["ok"])
        self.assertTrue(checks["step_number_visibility"]["ok"])

    def test_changed_quote_and_source_hash_are_rejected(self) -> None:
        model = self.model()
        model["relations"][0]["evidence"][0]["quote"] = "invented unsupported connection"
        proc = self.run_script("model_check.py", self.write_model(model), "--index", str(self.index), expect=1)
        self.assertIn("evidence_quote_not_found", proc.stdout)
        model = self.model()
        model["sources"][0]["sha256"] = "0" * 64
        proc = self.run_script("model_check.py", self.write_model(model), "--index", str(self.index), expect=1)
        self.assertIn("source_hash_mismatch", proc.stdout)

    def test_duplicate_steps_and_missing_ports_are_rejected(self) -> None:
        model = self.model()
        model["entities"][1]["step"] = model["entities"][0]["step"]
        proc = self.run_script("model_check.py", self.write_model(model), "--index", str(self.index), expect=1)
        self.assertIn("step_number_duplicate", proc.stdout)
        model = self.model()
        del model["relations"][0]["target_port"]
        proc = self.run_script("model_check.py", self.write_model(model), "--index", str(self.index), expect=1)
        self.assertIn("connection_ports_required", proc.stdout)

    def test_port_marker_and_connection_endpoint_tampering_are_rejected(self) -> None:
        model_path = self.write_model(self.model())
        svg, _ = self.render(model_path)
        tree = ET.parse(svg)
        root = tree.getroot()
        node = root.find(f".//{{{SVG_NS}}}g[@data-node-id='FT1']")
        marker = node.find(f"{{{SVG_NS}}}circle[@data-port-id='out']")
        original_cy = marker.get("cy")
        marker.set("cy", str(float(original_cy) + 3))
        tree.write(svg, encoding="utf-8", xml_declaration=True)
        proc = self.run_script("verify_svg.py", str(model_path), "--svg", str(svg), "--out", str(self.work / "tampered-port.json"), expect=1)
        self.assertIn("port_alignment_failed", proc.stdout)
        marker.set("cy", original_cy)
        edge = root.find(f".//{{{SVG_NS}}}g[@data-relation-id='F1']")
        line = edge.find(f"{{{SVG_NS}}}line")
        line.set("x1", str(float(line.get("x1")) + 2))
        tree.write(svg, encoding="utf-8", xml_declaration=True)
        proc = self.run_script("verify_svg.py", str(model_path), "--svg", str(svg), "--out", str(self.work / "tampered-connection.json"), expect=1)
        self.assertIn("connection_port_alignment_failed", proc.stdout)

    def test_unrelated_component_crossing_is_rejected(self) -> None:
        model = self.model()
        control = next(row for row in model["relations"] if row["id"] == "D1")
        del control["route"]
        model_path = self.write_model(model)
        self.run_script("model_check.py", str(model_path), "--index", str(self.index))
        svg = self.work / "crossing.svg"
        self.run_script("make_schematic.py", str(model_path), "--out", str(svg), "--report", str(self.work / "cross-layout.json"))
        proc = self.run_script("verify_svg.py", str(model_path), "--svg", str(svg), "--out", str(self.work / "crossing-report.json"), expect=1)
        self.assertIn("connection_crosses_unrelated_component", proc.stdout)

    def test_source_preserving_edit_and_both_exports_refresh(self) -> None:
        model, svg = EXAMPLE / "model.json", self.work / "initial.svg"
        self.run_script("make_schematic.py", str(model), "--out", str(svg), "--report", str(self.work / "initial-layout.json"))
        edited, edited_model, edit_report = self.work / "edited.svg", self.work / "edited-model.json", self.work / "edit-report.json"
        self.run_script("edit_svg.py", "--svg", str(svg), "--model", str(model), "--edits", str(EXAMPLE / "edits.json"), "--out", str(edited), "--model-out", str(edited_model), "--report", str(edit_report))
        self.assertTrue(json.loads(edit_report.read_text(encoding="utf-8"))["preserved"]["ok"])
        checked, verified = self.work / "checked.json", self.work / "verified.json"
        self.run_script("model_check.py", str(edited_model), "--index", str(self.index), "--out", str(checked))
        self.run_script("verify_svg.py", str(edited_model), "--svg", str(edited), "--out", str(verified))
        out = self.work / "output"
        common = ("--model", str(edited_model), "--source-index", str(self.index), "--verification", str(verified), "--out", str(out))
        self.run_script("export_svg.py", "--svg", str(edited), *common, "--png", "--pdf")
        first = json.loads((out / "export_report.json").read_text(encoding="utf-8"))
        first_png = next(row for row in first["artifacts"] if row["format"] == "png")
        self.assertTrue(first["ok"] and first_png["checks"]["unit_is_meter"])
        tree = ET.parse(edited)
        root = tree.getroot()
        title = root.find(f".//{{{SVG_NS}}}text[@id='figure-title']/{{{SVG_NS}}}tspan")
        title.text = "Regression export changed"
        tree.write(edited, encoding="utf-8", xml_declaration=True)
        future = time.time() + 5
        os.utime(edited, (future, future))
        self.run_script("export_svg.py", "--svg", str(edited), *common, "--png", "--pdf")
        second = json.loads((out / "export_report.json").read_text(encoding="utf-8"))
        second_png = next(row for row in second["artifacts"] if row["format"] == "png")
        self.assertNotEqual(first_png["sha256"], second_png["sha256"], "Second export reused stale PNG pixels")
        pdf_text = subprocess.run(["pdftotext", str(out / "figure.pdf"), "-"], capture_output=True, text=True, check=True, timeout=30).stdout
        self.assertIn("Regression export changed", pdf_text)
        final = out
        self.run_script("init_result.py", "--case", str(EXAMPLE / "case.json"), "--output", str(final))
        self.run_script("finalize_result.py", "--case", str(EXAMPLE / "case.json"), "--result", str(final / "result.json"), "--model", str(edited_model), "--source-index", str(self.index), "--model-check", str(checked), "--verification", str(verified), "--export-report", str(out / "export_report.json"), "--editable-svg", str(edited), "--edit-report", str(edit_report))
        result = json.loads((final / "result.json").read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "complete")
        self.assertEqual(sum(len(row["ports"]) for row in result["content_map"]["entities"]), 10)
        contract_report = self.work / "result-check.json"
        self.run_script("check_result.py", "--case", str(EXAMPLE / "case.json"), "--result", str(final / "result.json"), "--out", str(contract_report))
        self.assertEqual(len(result["export_artifact"]), 2)
        self.assertTrue(json.loads(contract_report.read_text(encoding="utf-8"))["ok"])


if __name__ == "__main__":
    result = unittest.main(verbosity=2, exit=False)
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
