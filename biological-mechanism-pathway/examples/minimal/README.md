# 合成最小示例

本例测试 biological-mechanism-pathway/v1 接口。Ligand L、Receptor R、Kinase K、Transcription Factor T 均为**虚构合成实体**，不代表任何真实蛋白、论文结论或平台固定案例。

覆盖细胞外配体、跨膜受体、胞质激酶、负反馈、复合物、别名/颜色编辑、真实导出和默认结果契约。

在本 Skill 根目录按顺序执行，产物放在临时工作目录，而不是提交资源目录：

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
# 必须先使用真实图像工具查看 output/figure_300dpi.png 或 PDF，再汇总状态。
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

`final.svg` 是标签与颜色局部编辑后的结果；`final-model.json` 同步更新，其他节点、边、组和来源必须不变。正式运行中只做任务/来源允许的编辑，不为了演示改名而破坏科学标签。

也可直接运行六项检查：

```bash
python scripts/self_test.py
```

合成接口检查不是平台成绩。正式材料只由评测环境提供；此目录内不得加入正式案例、平台对照或预制结论。