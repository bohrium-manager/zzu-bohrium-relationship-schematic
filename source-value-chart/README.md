# source-value-chart

从真实 CSV、TSV、JSON 记录或 XLSX 生成可编辑科研柱图、折线图、散点图与热图。每个图元保留文件、行、字段和原始值，独立 SVG 回读反算数值并检查图例、单位、误差线与真实导出。

开源目录：`source-value-chart/`。公开位置：https://github.com/bohrium-manager/zzu-bohrium-relationship-schematic/tree/main/source-value-chart

## 依赖

需要 Python 3.10+。核心 CSV/TSV/JSON 解析、SVG 生成和回读只用标准库。

- XLSX：`openpyxl>=3.1,<4`。
- 导出首选：`cairosvg>=2.7,<3`。
- 无 CairoSVG 时：LibreOffice + Poppler `pdftoppm`，自动降级并记录。
- 字体检查：Fontconfig `fc-match`；PDF 字体状态：`pdffonts`（可选）。

可执行 `python -m pip install -r requirements.txt` 安装可选 Python 包。核心运行不需要网络或私有文件。

## 调用

正式环境路径为 `/skills/weekly-skill`、`/input`、`/app/work` 和 `/app/output`。

```bash
python /skills/weekly-skill/scripts/init_result.py --case /input/case.json --output /app/output
python /skills/weekly-skill/scripts/source_data.py --input /input/data.csv --out /app/work/data_index.json
# Agent 阅读真实任务与数据，按 references/chart-spec.md 编写 chart.json。
python /skills/weekly-skill/scripts/chart_check.py /app/work/chart.json --index /app/work/data_index.json --out /app/work/chart_check.json
python /skills/weekly-skill/scripts/make_chart.py /app/work/chart.json --index /app/work/data_index.json --out /app/work/chart.svg --report /app/work/layout.json
python /skills/weekly-skill/scripts/verify_chart.py /app/work/chart.json --index /app/work/data_index.json --svg /app/work/chart.svg --out /app/work/verification.json
python /skills/weekly-skill/scripts/export_chart.py --svg /app/work/chart.svg --chart /app/work/chart.json --source-index /app/work/data_index.json --verification /app/work/verification.json --out /app/output --name figure --png --pdf
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --result /app/output/result.json --chart /app/output/chart.json --data-index /app/output/data_index.json --chart-check /app/work/chart_check.json --verification /app/output/verification.json --export-report /app/output/export_report.json --editable-svg /app/output/figure.svg
python /skills/weekly-skill/scripts/check_result.py --case /input/case.json --result /app/output/result.json
```

## 最小示例

`examples/minimal/` 是完全合成的分组柱图接口示例，含源提供 SEM，不进行统计计算。由 Skill 根目录运行：

```bash
DEMO=/tmp/source-value-chart-demo
mkdir -p "$DEMO"
python scripts/init_result.py --case examples/minimal/case.json --output "$DEMO/output"
python scripts/source_data.py --input examples/minimal/data.csv --out "$DEMO/data_index.json"
python scripts/chart_check.py examples/minimal/chart.json --index "$DEMO/data_index.json" --out "$DEMO/chart_check.json"
python scripts/make_chart.py examples/minimal/chart.json --index "$DEMO/data_index.json" --out "$DEMO/chart.svg" --report "$DEMO/layout.json"
python scripts/verify_chart.py examples/minimal/chart.json --index "$DEMO/data_index.json" --svg "$DEMO/chart.svg" --out "$DEMO/verification.json"
python scripts/export_chart.py --svg "$DEMO/chart.svg" --chart examples/minimal/chart.json --source-index "$DEMO/data_index.json" --verification "$DEMO/verification.json" --out "$DEMO/output" --name figure --png --pdf
```

再按上一条完整流程的 `finalize_result.py` 和 `check_result.py` 命令汇总实际报告。示意输出树见 `examples/minimal/README.md`，不是正式运行结果。

## 边界

单面板；不选择或验证统计方法，不自动计算显著性、均值或置信区间，不支持任意多面板、科研关系图或 PPT。空值、超范围、字段缺失和导出后端失败会保留诚实部分结果。
