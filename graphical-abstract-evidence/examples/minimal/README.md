# 合成图形摘要与数据图示例

以下命令从 Skill 根目录执行。所有文本、ID、条件和值均为合成接口，**不是论文、figure03 或平台固定案例**。终端预览必须用真实图像或 PDF 工具查看，stdout 成功并不代替视觉验证。

## 共同材料

```bash
WORK="$(mktemp -d)"
python scripts/source_index.py \
  --input examples/minimal/sources.txt --out "$WORK/source-index.json"
python scripts/source_data.py \
  --input examples/minimal/data.csv --out "$WORK/data-index.json"
```

## 四面板与实体关系图

```bash
python scripts/model_check.py examples/minimal/model.json \
  --index "$WORK/source-index.json" --out "$WORK/model-check.json"
python scripts/make_schematic.py examples/minimal/model.json \
  --out "$WORK/figure.svg" --report "$WORK/layout.json"
python scripts/init_result.py \
  --case examples/minimal/case.json --output "$WORK/abstract-output"

python scripts/edit_svg.py \
  --svg "$WORK/figure.svg" --model examples/minimal/model.json \
  --edits examples/minimal/edits.json --out "$WORK/final.svg" \
  --model-out "$WORK/final-model.json" --report "$WORK/edit-report.json"
python scripts/model_check.py "$WORK/final-model.json" \
  --index "$WORK/source-index.json" --out "$WORK/final-model-check.json"
python scripts/verify_svg.py "$WORK/final-model.json" \
  --svg "$WORK/final.svg" --out "$WORK/final-svg-check.json"

python scripts/export_svg.py \
  --svg "$WORK/final.svg" --model "$WORK/final-model.json" \
  --source-index "$WORK/source-index.json" \
  --verification "$WORK/final-svg-check.json" \
  --out "$WORK/abstract-output" --png --pdf
# 在这里实际查看 abstract-output/figure_300dpi.png 或 figure.pdf。
python scripts/finalize_result.py \
  --case examples/minimal/case.json --result "$WORK/abstract-output/result.json" \
  --model "$WORK/final-model.json" --source-index "$WORK/source-index.json" \
  --model-check "$WORK/final-model-check.json" \
  --verification "$WORK/final-svg-check.json" \
  --export-report "$WORK/abstract-output/export_report.json" \
  --editable-svg "$WORK/final.svg" --edit-report "$WORK/edit-report.json"
python scripts/check_result.py \
  --case examples/minimal/case.json --result "$WORK/abstract-output/result.json" \
  --out "$WORK/abstract-output/result-check.json"
```

示例输出含四张 Source-evidence panel、Entity X→Y 关系和局部颜色/名称改变。实体为合成接口，面板之间的角色色不编码效果量。

## 真实源行的数据柱图

```bash
python scripts/chart_check.py examples/minimal/chart.json \
  --index "$WORK/data-index.json" --out "$WORK/chart-check.json"
python scripts/make_chart.py examples/minimal/chart.json \
  --index "$WORK/data-index.json" --out "$WORK/chart.svg" --report "$WORK/chart-layout.json"
python scripts/init_result.py \
  --case examples/minimal/case.json --output "$WORK/chart-output"

python scripts/edit_chart.py \
  --svg "$WORK/chart.svg" --chart examples/minimal/chart.json \
  --edits examples/minimal/chart-edits.json --out "$WORK/chart-final.svg" \
  --chart-out "$WORK/chart-final.json" --report "$WORK/chart-edit-report.json"
python scripts/chart_check.py "$WORK/chart-final.json" \
  --index "$WORK/data-index.json" --out "$WORK/chart-final-check.json"
python scripts/verify_chart.py "$WORK/chart-final.json" \
  --index "$WORK/data-index.json" --svg "$WORK/chart-final.svg" \
  --out "$WORK/chart-final-verify.json"

python scripts/export_svg.py \
  --svg "$WORK/chart-final.svg" --model "$WORK/chart-final.json" \
  --source-index "$WORK/data-index.json" \
  --verification "$WORK/chart-final-verify.json" \
  --out "$WORK/chart-output" --name chart --png --pdf
# 对 chart-output/chart_300dpi.png 或 chart.pdf 做实际预览。
python scripts/finalize_result.py \
  --case examples/minimal/case.json --result "$WORK/chart-output/result.json" \
  --model "$WORK/chart-final.json" --source-index "$WORK/data-index.json" \
  --model-check "$WORK/chart-final-check.json" \
  --verification "$WORK/chart-final-verify.json" \
  --export-report "$WORK/chart-output/export_report.json" \
  --editable-svg "$WORK/chart-final.svg" --edit-report "$WORK/chart-edit-report.json"
python scripts/check_result.py \
  --case examples/minimal/case.json --result "$WORK/chart-output/result.json" \
  --out "$WORK/chart-output/result-check.json"
```

源 CSV 的两个数据标记各自有 `row=2/3`，原始值为 1.0/2.0，单位是 synthetic units；error 字段被明确声明为虚构接口误差幅度，不是生物统计不确定性。颜色修改不改变源行或几何。

## 集成自测

```bash
python scripts/self_test.py
```

测试会额外生成长类别标签和源行缺值，并检查部分输出是否能如实标为 partial。六个合成回归通过不能推定任何平台固定案例的效果与成绩。