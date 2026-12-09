#!/usr/bin/env python3
"""Regression tests using only disclosed synthetic data, never formal cases."""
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
NS = "http://www.w3.org/2000/svg"


class SourceValueChartTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="source-value-chart-self-test-")
        self.work = Path(self.temp.name)
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(SCRIPTS))
        self.index = self.work / "data_index.json"
        self.run_script("source_data.py", "--input", str(EXAMPLE / "data.csv"), "--out", str(self.index))
        self.base_spec = json.loads((EXAMPLE / "chart.json").read_text(encoding="utf-8"))

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_script(self, script: str, *args: str, expect: int = 0) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run([sys.executable, str(SCRIPTS / script), *args], env=self.env, capture_output=True, text=True, timeout=60, check=False)
        if proc.returncode != expect:
            self.fail(f"{script} returned {proc.returncode}, expected {expect}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        return proc

    def unique_name(self) -> str:
        return self.id().replace(".", "_")

    def render(self, spec: dict, index: Path | None = None) -> tuple[Path, Path, Path]:
        prefix = self.work / self.unique_name()
        spec_path = prefix.with_suffix(".json")
        svg = prefix.with_suffix(".svg")
        verification = self.work / f"{prefix.name}_verification.json"
        spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
        index = index or self.index
        self.run_script("chart_check.py", str(spec_path), "--index", str(index), "--out", str(self.work / f"{prefix.name}_check.json"))
        self.run_script("make_chart.py", str(spec_path), "--index", str(index), "--out", str(svg), "--report", str(self.work / f"{prefix.name}_layout.json"))
        self.run_script("verify_chart.py", str(spec_path), "--index", str(index), "--svg", str(svg), "--out", str(verification))
        return spec_path, svg, verification

    def test_grouped_bar_and_source_preserving_style_edit(self) -> None:
        spec_path, svg, verification = self.render(self.base_spec)
        report = json.loads(verification.read_text(encoding="utf-8"))
        self.assertEqual(report["summary"]["numeric_marks_read_back"], 4)
        self.assertEqual(report["summary"]["max_abs_value_delta"], 0)
        edited_svg = self.work / "edited.svg"
        edited_spec = self.work / "edited.json"
        self.run_script("edit_chart.py", "--svg", str(svg), "--chart", str(spec_path), "--edits", str(EXAMPLE / "edits.json"), "--out", str(edited_svg), "--chart-out", str(edited_spec), "--report", str(self.work / "edit_report.json"))
        self.run_script("verify_chart.py", str(edited_spec), "--index", str(self.index), "--svg", str(edited_svg), "--out", str(self.work / "edited_verification.json"))
        edit = json.loads((self.work / "edit_report.json").read_text(encoding="utf-8"))
        self.assertTrue(edit["source_and_geometry_preserved"]["ok"])

    def test_line_and_scatter_numeric_x(self) -> None:
        for chart_type in ("line", "scatter"):
            with self.subTest(chart_type=chart_type):
                spec = copy.deepcopy(self.base_spec)
                spec["chart_type"] = chart_type
                spec["encoding"]["x"]["type"] = "number"
                spec["encoding"]["x"].pop("categories")
                spec["encoding"]["x"]["domain"] = [0, 24]
                _, _, verification = self.render(spec)
                report = json.loads(verification.read_text(encoding="utf-8"))
                self.assertTrue(report["ok"])
                self.assertEqual(report["summary"]["numeric_marks_read_back"], 4)

    def test_heatmap_value_color_mapping(self) -> None:
        raw = self.work / "heat.csv"
        raw.write_text("Condition,Dose,Response\nA,Low,1\nA,High,3\nB,Low,2\nB,High,4\n", encoding="utf-8")
        index = self.work / "heat_index.json"
        self.run_script("source_data.py", "--input", str(raw), "--out", str(index))
        sha = json.loads(index.read_text(encoding="utf-8"))["tables"][0]["sha256"]
        spec = copy.deepcopy(self.base_spec)
        spec.update(title="Synthetic heatmap", chart_type="heatmap", source={"path": "heat.csv", "sha256": sha, "version": None})
        spec["encoding"] = {
            "x": {"field": "Dose", "label": "Dose", "type": "category", "categories": ["Low", "High"]},
            "y": {"field": "Condition", "label": "Condition", "type": "category", "categories": ["A", "B"]},
            "value": {"field": "Response", "label": "Response", "domain": [0, 4]},
        }
        _, _, verification = self.render(spec, index)
        report = json.loads(verification.read_text(encoding="utf-8"))
        self.assertTrue(report["ok"])
        self.assertEqual(report["summary"]["marks"], 4)

    def test_tampered_bar_height_is_rejected(self) -> None:
        spec_path, svg, _ = self.render(self.base_spec)
        tree = ET.parse(svg)
        rect = tree.getroot().find(f".//{{{NS}}}rect[@data-mark-id='mark-r2']")
        rect.set("y", str(float(rect.get("y")) - 10))
        rect.set("height", str(float(rect.get("height")) + 10))
        tampered = self.work / "tampered.svg"
        tree.write(tampered, encoding="utf-8", xml_declaration=True)
        proc = self.run_script("verify_chart.py", str(spec_path), "--index", str(self.index), "--svg", str(tampered), "--out", str(self.work / "tampered_verification.json"), expect=1)
        self.assertIn("source_value_geometry_mismatch", proc.stdout)

    def test_changed_source_data_invalidates_hash(self) -> None:
        copied = self.work / "data.csv"
        copied.write_text((EXAMPLE / "data.csv").read_text(encoding="utf-8") + "KO,48,18,1\n", encoding="utf-8")
        index = self.work / "changed_index.json"
        self.run_script("source_data.py", "--input", str(copied), "--out", str(index))
        proc = self.run_script("chart_check.py", str(EXAMPLE / "chart.json"), "--index", str(index), "--out", str(self.work / "changed_check.json"), expect=1)
        self.assertIn("source_hash_mismatch", proc.stdout)

    def test_duplicate_bar_key_is_not_aggregated_silently(self) -> None:
        raw = self.work / "duplicate.csv"
        raw.write_text((EXAMPLE / "data.csv").read_text(encoding="utf-8") + "WT,24,27,2.1\n", encoding="utf-8")
        index = self.work / "duplicate_index.json"
        self.run_script("source_data.py", "--input", str(raw), "--out", str(index))
        spec = copy.deepcopy(self.base_spec)
        spec["source"] = {"path": "duplicate.csv", "sha256": json.loads(index.read_text(encoding="utf-8"))["tables"][0]["sha256"], "version": None}
        path = self.work / "duplicate.json"
        path.write_text(json.dumps(spec), encoding="utf-8")
        proc = self.run_script("chart_check.py", str(path), "--index", str(index), "--out", str(self.work / "duplicate_check.json"), expect=1)
        self.assertIn("duplicate_bar_key", proc.stdout)


if __name__ == "__main__":
    result = unittest.main(verbosity=2, exit=False)
    raise SystemExit(0 if result.result.wasSuccessful() else 1)
