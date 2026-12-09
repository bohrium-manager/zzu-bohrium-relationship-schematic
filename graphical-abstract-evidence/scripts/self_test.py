#!/usr/bin/env python3
"""Regression tests for disclosed synthetic graphical-abstract and data interfaces."""
from __future__ import annotations

import hashlib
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
SCRIPTS, EXAMPLE = ROOT / "scripts", ROOT / "examples" / "minimal"
SVG_NS = "http://www.w3.org/2000/svg"


class GraphicalAbstractRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="graphical-abstract-synthetic-test-")
        self.work = Path(self.temp.name)
        self.env = dict(os.environ)
        self.env["PYTHONPATH"] = str(SCRIPTS)
        self.index, self.data_index = self.work / "source-index.json", self.work / "data-index.json"
        self.run_script("source_index.py", "--input", str(EXAMPLE / "sources.txt"), "--out", str(self.index))
        self.run_script("source_data.py", "--input", str(EXAMPLE / "data.csv"), "--out", str(self.data_index))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_script(self, name: str, *args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run([sys.executable, str(SCRIPTS / name), *args], capture_output=True, text=True, env=self.env, timeout=120, check=False)
        if proc.returncode != expect:
            self.fail(f"{name} returned {proc.returncode}, expected {expect}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        return proc

    def read_json(self, path: Path) -> dict:
        return json.loads(path.read_text(encoding="utf-8"))

    def write_json(self, value: dict, name: str = "model.json") -> Path:
        path = self.work / name
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return path

    def render(self, model_path: Path) -> tuple[Path, Path]:
        svg, verification = self.work / "diagram.svg", self.work / "diagram-check.json"
        self.run_script("make_schematic.py", str(model_path), "--out", str(svg), "--report", str(self.work / "layout.json"))
        self.run_script("verify_svg.py", str(model_path), "--svg", str(svg), "--out", str(verification))
        return svg, verification

    def render_chart(self, chart_path: Path, index: Path | None = None) -> tuple[Path, Path]:
        data_index = index or self.data_index
        svg, verification = self.work / "chart.svg", self.work / "chart-verify.json"
        self.run_script("make_chart.py", str(chart_path), "--index", str(data_index), "--out", str(svg), "--report", str(self.work / "chart-layout.json"))
        self.run_script("verify_chart.py", str(chart_path), "--index", str(data_index), "--svg", str(svg), "--out", str(verification))
        return svg, verification

    def test_narrative_coverage_role_order_and_relation_labels(self) -> None:
        model = json.loads((EXAMPLE / "model.json").read_text(encoding="utf-8"))
        path = self.write_json(model)
        self.run_script("model_check.py", str(path), "--index", str(self.index), "--out", str(self.work / "model-check.json"))
        svg, verification = self.render(path)
        report = json.loads(verification.read_text(encoding="utf-8"))
        panels = {row["check"]: row for row in report["checks"]}["graphical_abstract_narrative"]
        self.assertTrue(report["ok"] and panels["ok"])
        self.assertEqual(panels["reading_order"], [1, 2, 3, 4])
        model["panels"].pop(3)
        proc = self.run_script("model_check.py", str(self.write_json(model)), "--index", str(self.index), expect=1)
        self.assertIn("abstract_roles_incomplete", proc.stdout)
        model = json.loads((EXAMPLE / "model.json").read_text(encoding="utf-8"))
        model["panels"][1]["order"], model["panels"][2]["order"] = 3, 2
        proc = self.run_script("model_check.py", str(self.write_json(model)), "--index", str(self.index), expect=1)
        self.assertIn("abstract_narrative_order", proc.stdout)

    def test_evidence_hashes_and_panel_or_endpoint_tampering_fail(self) -> None:
        model = json.loads((EXAMPLE / "model.json").read_text(encoding="utf-8"))
        original = json.loads(json.dumps(model))
        model["panels"][0]["evidence"][0]["quote"] = "an invented conclusion outside the source"
        self.assertIn("evidence_quote_not_found", self.run_script("model_check.py", str(self.write_json(model)), "--index", str(self.index), expect=1).stdout)
        model["sources"][0]["sha256"] = "0" * 64
        proc = self.run_script("model_check.py", str(self.write_json(model)), "--index", str(self.index), expect=1)
        self.assertIn("source_hash_mismatch", proc.stdout)
        svg, _ = self.render(self.write_json(original))
        tree = ET.parse(svg)
        panel = tree.getroot().find(f".//{{{SVG_NS}}}g[@data-panel-id='R']")
        original_evidence = panel.get("data-evidence")
        panel.set("data-evidence", "[]")
        tree.write(svg, encoding="utf-8", xml_declaration=True)
        model_path = self.write_json(original)
        proc = self.run_script("verify_svg.py", str(model_path), "--svg", str(svg), "--out", str(self.work / "tampered-panel.json"), expect=1)
        self.assertIn("panel_link_or_evidence_mismatch", proc.stdout)
        panel.set("data-evidence", original_evidence)
        line = tree.getroot().find(f".//{{{SVG_NS}}}g[@data-relation-id='ACT']/{{{SVG_NS}}}line")
        line.set("y1", str(float(line.get("y1")) + 5))
        tree.write(svg, encoding="utf-8", xml_declaration=True)
        proc = self.run_script("verify_svg.py", str(model_path), "--svg", str(svg), "--out", str(self.work / "tampered-vector.json"), expect=1)
        self.assertIn("edge_endpoint_detached", proc.stdout)
        self.assertTrue(model_path.is_file())

    def test_data_hash_geometry_and_axis_source_labels(self) -> None:
        chart = self.write_json(json.loads((EXAMPLE / "chart.json").read_text(encoding="utf-8")), "chart.json")
        good = self.write_json(json.loads((EXAMPLE / "chart.json").read_text(encoding="utf-8")), "good-chart.json")
        self.run_script("chart_check.py", str(chart), "--index", str(self.data_index), "--out", str(self.work / "chart-check.json"))
        svg, report = self.render_chart(chart)
        self.assertEqual(json.loads(report.read_text(encoding="utf-8"))["summary"]["numeric_marks_read_back"], 2)
        altered = json.loads((EXAMPLE / "chart.json").read_text(encoding="utf-8"))
        altered["source"]["sha256"] = "0" * 64
        proc = self.run_script("chart_check.py", str(self.write_json(altered, "wrong-data.json")), "--index", str(self.data_index), "--out", str(self.work / "wrong-data-check.json"), expect=1)
        self.assertIn("source_hash_mismatch", proc.stdout)
        tree = ET.parse(svg)
        bar = tree.getroot().find(f".//{{{SVG_NS}}}rect[@data-mark-id='mark-r2']")
        bar.set("height", str(float(bar.get("height")) + 15))
        tree.write(svg, encoding="utf-8", xml_declaration=True)
        proc = self.run_script("verify_chart.py", str(good), "--index", str(self.data_index), "--svg", str(svg), "--out", str(self.work / "tampered-bar.json"), expect=1)
        self.assertIn("bar_baseline", proc.stdout)

    def test_source_preserving_edits_exports_and_both_result_contracts(self) -> None:
        model = EXAMPLE / "model.json"
        svg = self.work / "base.svg"
        self.run_script("make_schematic.py", str(model), "--out", str(svg), "--report", str(self.work / "layout.json"))
        edited, edited_model, edit_report = self.work / "final.svg", self.work / "final-model.json", self.work / "edit.json"
        self.run_script("edit_svg.py", "--svg", str(svg), "--model", str(model), "--edits", str(EXAMPLE / "edits.json"), "--out", str(edited), "--model-out", str(edited_model), "--report", str(edit_report))
        self.assertTrue(json.loads(edit_report.read_text(encoding="utf-8"))["preserved"]["ok"])
        model_check, verification = self.work / "final-model-check.json", self.work / "final-svg-check.json"
        self.run_script("model_check.py", str(edited_model), "--index", str(self.index), "--out", str(model_check))
        self.run_script("verify_svg.py", str(edited_model), "--svg", str(edited), "--out", str(verification))
        out = self.work / "abstract-output"
        self.run_script("init_result.py", "--case", str(EXAMPLE / "case.json"), "--output", str(out))
        common = ("--model", str(edited_model), "--source-index", str(self.index), "--verification", str(verification), "--out", str(out))
        self.run_script("export_svg.py", "--svg", str(edited), *common, "--png", "--pdf")
        first = json.loads((out / "export_report.json").read_text(encoding="utf-8"))["artifacts"]
        first_png_hash = next(row["sha256"] for row in first if row["format"] == "png")
        tree = ET.parse(edited)
        tree.getroot().find(f".//{{{SVG_NS}}}text[@id='figure-title']").set("fill", "#AA2800")
        tree.write(edited, encoding="utf-8", xml_declaration=True)
        stamp = time.time() + 5
        os.utime(edited, (stamp, stamp))
        self.run_script("export_svg.py", "--svg", str(edited), *common, "--png", "--pdf")
        second = json.loads((out / "export_report.json").read_text(encoding="utf-8"))["artifacts"]
        self.assertNotEqual(first_png_hash, next(row["sha256"] for row in second if row["format"] == "png"))
        result = self.work / "abstract-output" / "result.json"
        self.run_script("finalize_result.py", "--case", str(EXAMPLE / "case.json"), "--result", str(result), "--model", str(edited_model), "--source-index", str(self.index), "--model-check", str(model_check), "--verification", str(verification), "--export-report", str(out / "export_report.json"), "--editable-svg", str(edited), "--edit-report", str(edit_report))
        self.assertEqual(len(json.loads(result.read_text(encoding="utf-8"))["content_map"]["panels"]), 4)
        self.run_script("check_result.py", "--case", str(EXAMPLE / "case.json"), "--result", str(result), "--out", str(out / "result-check.json"))

        chart, chart_svg = EXAMPLE / "chart.json", self.work / "base-chart.svg"
        self.run_script("make_chart.py", str(chart), "--index", str(self.data_index), "--out", str(chart_svg), "--report", str(self.work / "chart-layout.json"))
        chart_edited, chart_model, chart_edit = self.work / "chart-final.svg", self.work / "chart-final.json", self.work / "chart-edit.json"
        self.run_script("edit_chart.py", "--svg", str(chart_svg), "--chart", str(chart), "--edits", str(EXAMPLE / "chart-edits.json"), "--out", str(chart_edited), "--chart-out", str(chart_model), "--report", str(chart_edit))
        self.assertTrue(json.loads(chart_edit.read_text(encoding="utf-8"))["source_and_geometry_preserved"]["ok"])
        chart_check, chart_verify = self.work / "chart-final-check.json", self.work / "chart-final-verify.json"
        self.run_script("chart_check.py", str(chart_model), "--index", str(self.data_index), "--out", str(chart_check))
        self.run_script("verify_chart.py", str(chart_model), "--index", str(self.data_index), "--svg", str(chart_edited), "--out", str(chart_verify))
        self.assertNotIn("possible_text_overflow", chart_verify.read_text(encoding="utf-8"))
        chart_out = self.work / "chart-output"
        self.run_script("init_result.py", "--case", str(EXAMPLE / "case.json"), "--output", str(chart_out))
        self.run_script("export_svg.py", "--svg", str(chart_edited), "--model", str(chart_model), "--source-index", str(self.data_index), "--verification", str(chart_verify), "--out", str(chart_out), "--name", "chart", "--png", "--pdf")
        chart_result = chart_out / "result.json"
        self.run_script("finalize_result.py", "--case", str(EXAMPLE / "case.json"), "--result", str(chart_result), "--model", str(chart_model), "--source-index", str(self.data_index), "--model-check", str(chart_check), "--verification", str(chart_verify), "--export-report", str(chart_out / "export_report.json"), "--editable-svg", str(chart_edited), "--edit-report", str(chart_edit))
        response = json.loads(chart_result.read_text(encoding="utf-8"))
        self.assertEqual(response["status"], "complete")
        self.assertEqual(len(response["data_mapping"]["marks_to_sources"]), 2)
        self.run_script("check_result.py", "--case", str(EXAMPLE / "case.json"), "--result", str(chart_result), "--out", str(chart_out / "result-check.json"))

    def test_long_categories_keep_full_visible_labels_and_source_values(self) -> None:
        data = self.work / "long-categories.csv"
        data.write_text("condition,estimate,uncertainty\n" + "\n".join(f"{f'A deliberately long synthetic condition {letter} with distinct receptor response measurement and multiple words'},{value},0.1" for letter, value in zip("ABC", (1, 2, 3))) + "\n", encoding="utf-8")
        index = self.work / "long-index.json"
        self.run_script("source_data.py", "--input", str(data), "--out", str(index))
        chart = json.loads((EXAMPLE / "chart.json").read_text(encoding="utf-8"))
        chart["title"] = "Synthetic long category labels"
        chart["source"] = {"path": data.name, "sha256": hashlib.sha256(data.read_bytes()).hexdigest()}
        chart["encoding"]["x"].update(field="condition", categories=None)
        chart["encoding"]["error"].update(field="uncertainty", meaning="declared synthetic uncertainty magnitude")
        path = self.write_json(chart, "long-chart.json")
        svg, report = self.render_chart(path, index)
        verification = json.loads(report.read_text(encoding="utf-8"))
        self.assertTrue(verification["ok"])
        self.assertNotIn("possible_text_overflow", verification["warnings"])
        self.assertNotIn("category_axis_overlap", [row["code"] for row in verification["warnings"]])
        self.assertEqual(verification["summary"]["numeric_marks_read_back"], 3)
        self.assertGreaterEqual(float(ET.parse(svg).getroot().get("width")), 1000)

    def test_unplotted_source_value_becomes_honest_partial(self) -> None:
        data = self.work / "data.csv"
        data.write_text("group,marker,estimate,error\nControl,Marker Y,#N/A,0.1\nResponse,Marker Y,2.0,0.2\n", encoding="utf-8")
        index = self.work / "partial-index.json"
        self.run_script("source_data.py", "--input", str(data), "--out", str(index))
        chart = json.loads((EXAMPLE / "chart.json").read_text(encoding="utf-8"))
        chart["source"]["sha256"] = hashlib.sha256(data.read_bytes()).hexdigest()
        chart_path = self.write_json(chart, "partial-chart.json")
        check = self.work / "partial-chart-check.json"
        self.run_script("chart_check.py", str(chart_path), "--index", str(index), "--out", str(check))
        self.assertTrue(json.loads(check.read_text(encoding="utf-8"))["incomplete"])
        svg, verification = self.render_chart(chart_path, index)
        out = self.work / "partial-output"
        self.run_script("init_result.py", "--case", str(EXAMPLE / "case.json"), "--output", str(out))
        self.run_script("export_svg.py", "--svg", str(svg), "--model", str(chart_path), "--source-index", str(index), "--verification", str(verification), "--out", str(out), "--name", "chart", "--png", "--pdf")
        self.run_script("finalize_result.py", "--case", str(EXAMPLE / "case.json"), "--result", str(out / "result.json"), "--model", str(chart_path), "--source-index", str(index), "--model-check", str(check), "--verification", str(verification), "--export-report", str(out / "export_report.json"), "--editable-svg", str(svg), expect=2)
        self.assertEqual(json.loads((out / "result.json").read_text(encoding="utf-8"))["status"], "partial")
        self.run_script("check_result.py", "--case", str(EXAMPLE / "case.json"), "--result", str(out / "result.json"), "--out", str(out / "result-check.json"))


if __name__ == "__main__":
    outcome = unittest.main(verbosity=2, exit=False)
    raise SystemExit(0 if outcome.result.wasSuccessful() else 1)
