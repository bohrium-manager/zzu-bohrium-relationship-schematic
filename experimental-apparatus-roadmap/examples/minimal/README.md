# 装置最小合成接口说明

FT-01、P-01、R-01、W-01 和 C-01 为**虚构设备**，此例只检验来源—端口—步骤—介质—导出接口，不是实际装置设计、操作条件或固定案例。

## 最小执行

从本 Skill 根目录执行；临时目录负责中间文件和最终产物，不把它们写入资源包。

```bash
WORK="$(mktemp -d)"
python scripts/source_index.py \
  --input examples/minimal/sources.txt --out "$WORK/source_index.json"
python scripts/init_result.py \
  --case examples/minimal/case.json --output "$WORK/output"
python scripts/model_check.py examples/minimal/model.json \
  --index "$WORK/source_index.json" --out "$WORK/model-check.json"
python scripts/make_schematic.py examples/minimal/model.json \
  --out "$WORK/figure.svg" --report "$WORK/layout.json"
python scripts/edit_svg.py \
  --svg "$WORK/figure.svg" --model examples/minimal/model.json \
  --edits examples/minimal/edits.json --out "$WORK/final.svg" \
  --model-out "$WORK/final-model.json" --report "$WORK/edit-report.json"
python scripts/model_check.py "$WORK/final-model.json" \
  --index "$WORK/source_index.json" --out "$WORK/final-model-check.json"
python scripts/verify_svg.py "$WORK/final-model.json" \
  --svg "$WORK/final.svg" --out "$WORK/final-svg-check.json"
python scripts/export_svg.py \
  --svg "$WORK/final.svg" --model "$WORK/final-model.json" \
  --source-index "$WORK/source_index.json" \
  --verification "$WORK/final-svg-check.json" \
  --out "$WORK/output" --png --pdf
# 用实际图像/文档工具查看 PNG 或 PDF，不能只看自动报告。
python scripts/finalize_result.py \
  --case examples/minimal/case.json --result "$WORK/output/result.json" \
  --model "$WORK/final-model.json" --source-index "$WORK/source_index.json" \
  --model-check "$WORK/final-model-check.json" \
  --verification "$WORK/final-svg-check.json" \
  --export-report "$WORK/output/export_report.json" \
  --editable-svg "$WORK/final.svg" --edit-report "$WORK/edit-report.json"
python scripts/check_result.py \
  --case examples/minimal/case.json --result "$WORK/output/result.json" \
  --out "$WORK/output/result-check.json"
```

`final-model.json` 只改变有证据的设备名称/颜色，5 个步骤和 10 个端口均保留。若改动步骤、端口、介质或管线方向，必须重新编辑结构化模型并重绘，不能只改 SVG。

## 快速回归

```bash
python scripts/self_test.py
```

测试含正/反例：错引文或 hash、重复步骤、缺端口、错位端口、无关设备穿越、旧 PDF/PNG 以及源保留编辑。合成测试通过不是平台成绩；禁止把例子删去 synthetic 标识后当作正式答案。