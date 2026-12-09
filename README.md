# evidence-schematic

来源约束的科研实体—关系示意图 Skill。它把论文或文本中的实体、关系和组结构转成可编辑 SVG，保留逐字证据与定位，回读箭头方向和包含关系，并真实导出 PDF/300-dpi PNG。仅提交 Skill 与必要资源，不包含平台正式案例答案、白板或成绩。

公开仓库：https://github.com/bohrium-manager/zzu-bohrium-relationship-schematic

## 安装与依赖

需要 Python 3.10+。索引、模型校验、SVG 生成、回读、局部编辑和结果检查只使用 Python 标准库。

- PDF 文本提取：Poppler `pdftotext`（推荐）；缺失时可由 Agent 使用环境已有 PDF 工具生成带页界文本。
- PNG/PDF 导出首选：`cairosvg>=2.7,<3`，可用 `python -m pip install -r requirements.txt` 安装。
- 无 CairoSVG 时：LibreOffice + Poppler `pdftoppm`，自动执行后端降级。
- 字体检查：Fontconfig `fc-match`（可选）。运行时使用环境中真实可用字体，缺失或替代必须记录。

核心功能不要求网络、个人目录、私有服务或预先提取的论文答案层。正式运行路径由平台固定：Skill 在 `/skills/weekly-skill`，输入在 `/input`，工作目录 `/app/work`，输出目录 `/app/output`。

## 调用步骤

```bash
python /skills/weekly-skill/scripts/source_index.py --check-env
python /skills/weekly-skill/scripts/init_result.py --case /input/case.json --output /app/output
python /skills/weekly-skill/scripts/source_index.py --input /input --out /app/work/source_index.json
# Agent 阅读真实材料并写 /app/work/model.json；不要让脚本猜测科学关系。
python /skills/weekly-skill/scripts/model_check.py /app/work/model.json --index /app/work/source_index.json --out /app/work/model_check.json
python /skills/weekly-skill/scripts/make_schematic.py /app/work/model.json --out /app/work/figure.svg --report /app/work/layout.json
python /skills/weekly-skill/scripts/verify_svg.py /app/work/model.json --svg /app/work/figure.svg --out /app/work/verification.json
python /skills/weekly-skill/scripts/export_svg.py --svg /app/work/figure.svg --model /app/work/model.json --source-index /app/work/source_index.json --verification /app/work/verification.json --out /app/output --name figure --png --pdf
python /skills/weekly-skill/scripts/finalize_result.py --case /input/case.json --result /app/output/result.json --model /app/output/model.json --source-index /app/output/source_index.json --model-check /app/work/model_check.json --verification /app/output/verification.json --export-report /app/output/export_report.json --editable-svg /app/output/figure.svg
python /skills/weekly-skill/scripts/check_result.py --case /input/case.json --result /app/output/result.json
```

详细的科学判断规则、异常处理与已有 SVG 编辑流程见 `SKILL.md`。模型字段见 `references/model-schema.md`，结果字段见 `references/output-contract.md`。

## 输入与输出

输入是实际 `case.json`、`task.md` 以及案例列出的 PDF、文本、数据或 SVG。输出至少包括可编辑 SVG、语义模型、真实 PNG 预览、按环境能力生成的 PDF、来源索引、模型和 SVG 验证报告、导出报告以及含原输出契约全部字段的 `result.json`。

## 最小示例

`examples/minimal/` 是完全合成的接口示例。进入本目录后：

```bash
python scripts/source_index.py --input examples/minimal/source.txt --out /tmp/evidence-schematic-demo/source_index.json
python scripts/model_check.py examples/minimal/model.json --index /tmp/evidence-schematic-demo/source_index.json
python scripts/make_schematic.py examples/minimal/model.json --out /tmp/evidence-schematic-demo/figure.svg --report /tmp/evidence-schematic-demo/layout.json
python scripts/verify_svg.py examples/minimal/model.json --svg /tmp/evidence-schematic-demo/figure.svg --out /tmp/evidence-schematic-demo/verification.json
python scripts/export_svg.py --svg /tmp/evidence-schematic-demo/figure.svg --model examples/minimal/model.json --out /tmp/evidence-schematic-demo/output --name figure --png --pdf
```

这不是正式案例运行，也不代表任何分数。示意输出树见 `examples/minimal/README.md`。

## 限制

当前自动布局面向层次较清晰的机制、流程和容器关系，不处理复杂嵌套组、任意曲线-router 或统计计算。科学关系由 Agent 从材料抽取，脚本不能替代领域判断。导出依赖可用后端；全部后端不可用时会诚实地保留 SVG 和 `partial` 状态。
