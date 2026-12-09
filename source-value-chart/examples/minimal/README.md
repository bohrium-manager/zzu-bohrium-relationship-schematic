# 合成最小示例：源值分组柱图

> **示例声明**：WT、KO、时间、响应和 SEM 全部是合成接口数据，不是科研结论、平台固定案例、对照白板、成绩或真实平台运行日志。

## 文件

- `data.csv`：4 行合成源数据，SEM 为源文件直接提供。
- `case.json`、`task.md`：示例契约与任务。
- `chart.json`：只引用字段与行筛选，数值由实际 CSV 映射。
- `edits.json`：修改 WT 配色和基础字号，不修改源值或几何。

## 完整调用

从 Skill 根目录执行：

```bash
DEMO=/tmp/source-value-chart-demo
mkdir -p "$DEMO"
python scripts/init_result.py --case examples/minimal/case.json --output "$DEMO/output"
python scripts/source_data.py --input examples/minimal/data.csv --out "$DEMO/data_index.json"
python scripts/chart_check.py examples/minimal/chart.json --index "$DEMO/data_index.json" --out "$DEMO/chart_check.json"
python scripts/make_chart.py examples/minimal/chart.json --index "$DEMO/data_index.json" --out "$DEMO/chart.svg" --report "$DEMO/layout.json"
python scripts/verify_chart.py examples/minimal/chart.json --index "$DEMO/data_index.json" --svg "$DEMO/chart.svg" --out "$DEMO/verification.json"
python scripts/export_chart.py --svg "$DEMO/chart.svg" --chart examples/minimal/chart.json --source-index "$DEMO/data_index.json" --verification "$DEMO/verification.json" --out "$DEMO/output" --name figure --png --pdf
python scripts/finalize_result.py --case examples/minimal/case.json --result "$DEMO/output/result.json" --chart "$DEMO/output/chart.json" --data-index "$DEMO/output/data_index.json" --chart-check "$DEMO/chart_check.json" --verification "$DEMO/output/verification.json" --export-report "$DEMO/output/export_report.json" --editable-svg "$DEMO/output/figure.svg"
python scripts/check_result.py --case examples/minimal/case.json --result "$DEMO/output/result.json"
```

## 局部样式编辑示例

```bash
python scripts/edit_chart.py --svg "$DEMO/chart.svg" --chart examples/minimal/chart.json --edits examples/minimal/edits.json --out "$DEMO/chart_edited.svg" --chart-out "$DEMO/chart_edited.json" --report "$DEMO/edit_report.json"
python scripts/verify_chart.py "$DEMO/chart_edited.json" --index "$DEMO/data_index.json" --svg "$DEMO/chart_edited.svg" --out "$DEMO/edited_verification.json"
```

编辑报告必须证明源行、原始值及图元几何保持不变。

## 示意输出树

```text
output/                            # 示例路径，非随Skill提交的正式输出
├── result.json                    # 原契约字段、真实状态、来源和不确定性
├── figure.svg                     # 分层可编辑图稿
├── chart.json                     # 字段和筛选规格
├── data_index.json                # 实际源表哈希、表头与行记录
├── figure_300dpi.png              # 本次真实渲染预览
├── figure.pdf                     # 本次真实PDF导出
├── verification.json              # 源值—几何回读报告
└── export_report.json             # 实际导出后端与检查
```

任何源值被手工改变、数据文件改变而未更新规格哈希、图例错配或误差线长度被篡改时，验证都应失败，而不是生成“完成”声明。
