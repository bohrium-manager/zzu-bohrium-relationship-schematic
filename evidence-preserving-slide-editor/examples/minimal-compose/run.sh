#!/usr/bin/env bash
# Required runtime after synthetic inputs exist: Bash, Python + requirements.txt,
# LibreOffice, and Poppler. The create_synthetic_materials step additionally needs
# the dev-only Matplotlib dependency from dev-requirements.txt.
# Binaries are generated only beneath the new work root, never in this public example.
set -Eeuo pipefail

if [[ $# -lt 1 || $# -gt 2 ]]; then
  printf 'usage: %s NEW_WORK_ROOT [PYTHON_EXE]\n' "$0" >&2
  exit 64
fi
ROOT_ARG=$1
PYTHON=${2:-python3}
EXAMPLE_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
SKILL_DIR=$(cd -- "$EXAMPLE_DIR/../.." && pwd -P)
SCRIPTS=$SKILL_DIR/scripts

# Never clean/reuse a previous root. This also refuses a dangling symlink.
if [[ -e "$ROOT_ARG" || -L "$ROOT_ARG" ]]; then
  printf 'error: work root already exists; choose a new path: %s\n' "$ROOT_ARG" >&2
  exit 65
fi
if ! command -v "$PYTHON" >/dev/null 2>&1 && [[ ! -x "$PYTHON" ]]; then
  printf 'error: Python executable not found: %s\n' "$PYTHON" >&2
  exit 66
fi
mkdir -p -- "$(dirname -- "$ROOT_ARG")"
mkdir -- "$ROOT_ARG"
ROOT=$(cd -- "$ROOT_ARG" && pwd -P)
INPUT=$ROOT/input
WORK=$ROOT/case-work
VERSIONS=$ROOT/case-versions
RENDER=$ROOT/render
RESULTS=$ROOT/result-files
LOGS=$ROOT/logs
COMMANDS=$LOGS/commands.jsonl
mkdir -p -- "$INPUT/artifacts" "$LOGS"
: > "$COMMANDS"

fail_report() {
  local step=$1 code=$2
  set +e
  "$PYTHON" "$EXAMPLE_DIR/compose_plan.py" report --root "$ROOT" --out "$ROOT/report.json" \
    --failed-step "$step" --failed-exit "$code" > "$LOGS/report-after-failure.log" 2>&1
  local report_code=$?
  set -e
  printf 'FAILED step=%s exit=%s; retained root=%s; report_exit=%s\n' "$step" "$code" "$ROOT" "$report_code" >&2
  exit "$code"
}

run_cmd() {
  local step=$1
  shift
  local log=$LOGS/${step}.log
  printf 'RUN %s\n' "$step"
  set +e
  "$@" >"$log" 2>&1
  local code=$?
  set -e
  "$PYTHON" - "$COMMANDS" "$step" "$code" "$log" "$@" <<'PY'
import json, shlex, sys
from pathlib import Path
record_path, step, code, log = sys.argv[1:5]
argv = sys.argv[5:]
record = {"step": step, "argv": argv, "shell_command": shlex.join(argv),
          "exit_code": int(code), "log_path": str(Path(log).resolve())}
with Path(record_path).open("a", encoding="utf-8") as stream:
    stream.write(json.dumps(record, ensure_ascii=False) + "\n")
PY
  printf 'EXIT %s %s log=%s\n' "$step" "$code" "$log"
  if [[ $code -ne 0 ]]; then
    fail_report "$step" "$code"
  fi
}

# Dev-only binary generation. Only its PPTX/PDF are copied to actual input; the
# generated workbook remains an unused bootstrap artifact and enters no allowlist.
run_cmd create_synthetic_materials "$PYTHON" "$SCRIPTS/create_synthetic_materials.py" --outdir "$ROOT/bootstrap"
cp -- "$ROOT/bootstrap/synthetic_template.pptx" "$INPUT/target-template.pptx"
cp -- "$ROOT/bootstrap/synthetic_source.pdf" "$INPUT/synthetic_source.pdf"
cp -- "$EXAMPLE_DIR/case.json" "$INPUT/case.json"
cp -- "$EXAMPLE_DIR/task.md" "$INPUT/task.md"
cp -- "$EXAMPLE_DIR/material.json" "$INPUT/material.json"
cp -- "$EXAMPLE_DIR/artifacts/slide-workorder.json" "$INPUT/artifacts/slide-workorder.json"
cp -- "$EXAMPLE_DIR/sources.txt" "$INPUT/sources.txt"
cp -- "$EXAMPLE_DIR/measurements.csv" "$INPUT/measurements.csv"

run_cmd prepare_case_discover "$PYTHON" "$SCRIPTS/prepare_case.py" discover \
  --input-dir "$INPUT" --work "$WORK" --workorder "$INPUT/artifacts/slide-workorder.json" \
  --out "$WORK/discovery.json"
run_cmd prepare_case_source_list "$PYTHON" "$SCRIPTS/prepare_case.py" source-list \
  --context "$WORK/discovery.json" --path "$INPUT/sources.txt" \
  --path "$INPUT/synthetic_source.pdf" --path "$INPUT/measurements.csv" \
  --out "$WORK/scientific-documents.json"
run_cmd source_index "$PYTHON" "$SCRIPTS/source_index.py" --materials "$INPUT" \
  --documents "$WORK/scientific-documents.json" --out "$WORK/evidence/source-index.json"
run_cmd audit_template "$PYTHON" "$SCRIPTS/audit_template.py" \
  --template "$INPUT/target-template.pptx" --out "$WORK/template-audit.json"
run_cmd native_baseline_template "$PYTHON" "$SCRIPTS/native_versions.py" baseline \
  --source "$INPUT/target-template.pptx" --kind template \
  --versions-root "$VERSIONS" --out "$WORK/baseline.json"
# Select the graph region, not a new chart. The PDF text-bbox guard ensures that
# the original literal Figure caption is inside the chosen pixel-only crop.
run_cmd figure_crop "$PYTHON" "$SCRIPTS/figure_crop.py" --sources "$WORK/evidence/source-index.json" \
  --source-id synthetic_source.pdf --page 1 --crop '[0.035,0.17,0.93,0.56]' --dpi 160 \
  --must-include-text 'Figure 1. Synthetic interface illustration, not a research result.' \
  --out "$WORK/crops/original_crop.png"
run_cmd source_data "$PYTHON" "$SCRIPTS/source_data.py" --sources "$WORK/evidence/source-index.json" \
  --request "$EXAMPLE_DIR/chart_request.json" --out "$WORK/data/chart_values.json"
run_cmd prepare_model "$PYTHON" "$EXAMPLE_DIR/prepare_model.py" --case "$INPUT/case.json" \
  --model-template "$EXAMPLE_DIR/model.template.json" --template "$INPUT/target-template.pptx" \
  --crop-provenance "$WORK/crops/original_crop.png.provenance.json" \
  --chart-data "$WORK/data/chart_values.json" --out "$WORK/model.prepared.json"
run_cmd resolve_evidence "$PYTHON" "$SCRIPTS/resolve_evidence.py" \
  --sources "$WORK/evidence/source-index.json" --model "$WORK/model.prepared.json" \
  --requests "$EXAMPLE_DIR/evidence.json" --out "$WORK/model.resolved.json"
mkdir -p -- "$VERSIONS/candidate"
run_cmd make_deck "$PYTHON" "$SCRIPTS/make_deck.py" --model "$WORK/model.resolved.json" \
  --sources "$WORK/evidence/source-index.json" --out "$VERSIONS/candidate/presentation.pptx" \
  --content-map "$WORK/make-content-map.json"
run_cmd compose_origins "$PYTHON" "$SCRIPTS/compose_origins.py" --case "$INPUT/case.json" \
  --model "$WORK/model.resolved.json" --deck "$VERSIONS/candidate/presentation.pptx" \
  --registry "$VERSIONS/versions.json" --baseline-snapshot "$VERSIONS/v000-source/snapshot.json" \
  --out "$WORK/origins.json"
run_cmd native_checkpoint_v001 "$PYTHON" "$SCRIPTS/native_versions.py" checkpoint \
  --versions-root "$VERSIONS" --candidate "$VERSIONS/candidate/presentation.pptx" \
  --reason 'compose six source-bound synthetic interface pages from an empty template' \
  --origins-json "$WORK/origins.json" --report "$WORK/checkpoint-v001.json"
run_cmd render_deck "$PYTHON" "$SCRIPTS/render_deck.py" --deck "$VERSIONS/v001-change/presentation.pptx" \
  --outdir "$RENDER" --report "$RENDER/render_report.json" --input-root "$INPUT" --dpi 96
run_cmd verify_deck "$PYTHON" "$SCRIPTS/verify_deck.py" --deck "$VERSIONS/v001-change/presentation.pptx" \
  --model "$WORK/model.resolved.json" --sources "$WORK/evidence/source-index.json" \
  --content-map "$WORK/make-content-map.json" --render-report "$RENDER/render_report.json" \
  --out "$ROOT/validation/verify_deck.json"
run_cmd compose_plan "$PYTHON" "$EXAMPLE_DIR/compose_plan.py" plan --case "$INPUT/case.json" \
  --model "$WORK/model.resolved.json" --registry "$VERSIONS/versions.json" \
  --native-snapshot "$VERSIONS/v001-change/snapshot.json" --render-report "$RENDER/render_report.json" \
  --result-dir "$RESULTS" --out "$WORK/run-plan.json" --values-out "$WORK/contract-values.json"
run_cmd workflow_result "$PYTHON" "$SCRIPTS/workflow_result.py" --case "$INPUT/case.json" \
  --plan "$WORK/run-plan.json" --kind compose --deck "$VERSIONS/v001-change/presentation.pptx" \
  --model "$WORK/model.resolved.json" --legacy-validation "$ROOT/validation/verify_deck.json" \
  --sources "$WORK/evidence/source-index.json" --render "$RENDER/render_report.json" \
  --registry "$VERSIONS/versions.json" --context "$WORK/discovery.json" \
  --template "$INPUT/target-template.pptx" --template-audit "$WORK/template-audit.json" \
  --values "$WORK/contract-values.json" --output-dir "$RESULTS" --out "$RESULTS/result.json"

# No visual-review input, delivery view, shipment, score, or comparison is created.
run_cmd final_report "$PYTHON" "$EXAMPLE_DIR/compose_plan.py" report --root "$ROOT" --out "$ROOT/report.json"
printf 'Synthetic compose proof retained at %s; expected state=partial pending real agent review of six PNGs.\n' "$ROOT"
