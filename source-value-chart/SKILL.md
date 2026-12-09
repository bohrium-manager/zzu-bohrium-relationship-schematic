---
name: source-value-chart
description: Generate or edit source-bound scientific bar, grouped-bar, line, scatter, and heatmap charts with row/field-level data provenance, editable SVG, independent source-value geometry read-back, legend/unit/error-bar checks, source-preserving style edits, and real PDF/PNG previews. Use when a task requires accurate editable charts from CSV, TSV, JSON records, or XLSX; not for choosing statistical methods, computing significance, decorative figures, slide decks, or unsupported chart types.
---

# 源值可回读的科研数据图表

## 目标与责任分工

将真实源数据映射为可编辑、可复核的图表。每个柱、点或热图单元都保留文件哈希、源行、字段和原始值；SVG 回读按坐标比例重新计算数值，检查图形是否仍与源表一致。

Agent 负责阅读任务和材料、选择实际文件与字段、确定任务指定的图型和标签、核对误差线含义、识别不确定性。脚本负责稳定解析、数值映射、SVG 生成、几何回读、样式编辑保留性和真实导出。脚本不替 Agent 判断统计方法是否恰当，不计算显著性，不自动聚合重复测量，也不从领域标签或图名猜测数据。

## 红线

1. 先读 `/input/case.json` 和实际 `task.md`，以文件内容为准。确认 `case_id`、原始 `output_contract`、材料路径、目标图型、导出格式、单位和修改要求。
2. 规格中的 `source.path` 与 SHA-256 必须匹配本次解析的数据文件。图元数值从源行读取，不在规格中另抄一份“绘图答案”。
3. 空值、非数值、超坐标域、缺失系列、重复柱类别、未知字段必须报告。不得把空值或解析失败改成 0，不得静默裁切源值。
4. 误差线只绘制源字段；`encoding.error.meaning` 必须使用材料明确给出的 SD、SEM、置信区间或其他含义。未说明时保留警告和不确定性，不自行命名。
5. SVG 保留 `<text>` 和独立 grid、axes、marks、error-bars、legend 图层。不得嵌入整图位图冒充可编辑文件。
6. 实际预览必须由本次 SVG 导出。只有源值、映射、几何回读和导出均通过才标 `complete`；有选中行未绘制或后端失败时标 `partial` 并列出限制。
7. 全程在 `/app/work` 工作，最终文件放 `/app/output`。预算为 64 次模型请求、900 秒；先保存保底结果，再迭代。不得编造正式案例答案、成绩、对照或日志。

## 执行步骤

### 1. 检查依赖和契约

```bash
python /skills/weekly-skill/scripts/source_data.py --check-env
python /skills/weekly-skill/scripts/init_result.py \
  --case /input/case.json --output /app/output
```

核心 CSV/TSV/JSON、SVG 渲染和回读只需 Python 3.10+ 标准库。XLSX 需要 openpyxl；PDF/PNG 导出首选 CairoSVG，缺失时自动尝试 LibreOffice + Poppler。`task.md` 先查 `/input/task.md`，再查当前任务目录。原 `output_contract` 可为字典、字符串列表或含 `name` 的对象列表；字段名不得改写。

若输入不可读，亲笔保留 `/app/output/result.json`，含可确定的 `case_id`、`status: "failed_input"`、实际错误、`uncertainty` 和 `change_records`。

### 2. 索引真实源数据

对任务指定的每个 CSV、TSV、JSON 记录文件或 XLSX 运行：

```bash
python /skills/weekly-skill/scripts/source_data.py \
  --input /input/data.csv --out /app/work/data_index.json
```

`--input` 可重复。索引记录 SHA-256、表头、源行号、原始字段值及解析错误。XLSX 默认读取第一张工作表并在索引中记录名称；需要其他工作表时先用环境已有工具真实转换并保留来源，不得手工重录数值。旧式 XLS 不受直接支持。

原论文或 PDF 可用于确认实体名、单位、误差线含义和图注。扫描件需要实际 OCR；不得把论文标签当源数据。若任务只有图片而没有可靠数值来源，保留 `partial` 和缺口，不能用视觉估读冒充精确源值。

### 3. Agent 编写图表规格

按 `references/chart-spec.md` 写 `/app/work/chart.json`。规格包含：

- `schema_version: source-value-chart/v1`、`case_id`、`title`、`chart_type`；
- `source`：实际数据路径、SHA-256、版本（未知为 `null`）；
- `encoding.x/y`：字段、标签、类型、单位、可选类别/顺序/数值域；
- 可选 `series`、`error`、`value`（热图）、`filters` 和 `canvas/style`；
- `uncertainty`：空值、未明误差含义、字体替代和其他实际限制。

柱状图的 x 为类别、y 为数值；折线和散点的 x 可为数值或类别；热图使用类别 x/y 和数值 `value`。筛选只用于任务一致的材料子集，保留筛选条件供复核。重复“类别+系列”柱不会自动求均值；若任务需要统计汇总，由数据分析流程先真实生成汇总表并记录方法。

### 4. 画前校验与 SVG 生成

```bash
python /skills/weekly-skill/scripts/chart_check.py \
  /app/work/chart.json --index /app/work/data_index.json \
  --out /app/work/chart_check.json

python /skills/weekly-skill/scripts/make_chart.py \
  /app/work/chart.json --index /app/work/data_index.json \
  --out /app/work/chart.svg --report /app/work/layout.json
```

先读 `chart_check.json` 的错误、警告和 `mapping`。错误必须修复；警告若有选中行未绘制，最终状态应为 `partial`。坐标域必须包含实际值和误差线端点，禁止通过放大或缩小图形掩盖错误。

### 5. 独立回读与真实导出

```bash
python /skills/weekly-skill/scripts/verify_chart.py \
  /app/work/chart.json --index /app/work/data_index.json \
  --svg /app/work/chart.svg --out /app/work/verification.json
```

回读检查：图元与源行双向覆盖、柱基线及类别/系列位置、点坐标反算、热图色阶、误差字段与长度、图例、轴标签、单位、位图嵌入和可能的文字溢出。数值通过不等于统计方法通过。还应打开真实预览检查重叠、字体、标记和面板可读性。

回读无错误后：

```bash
python /skills/weekly-skill/scripts/export_chart.py \
  --svg /app/work/chart.svg --chart /app/work/chart.json \
  --source-index /app/work/data_index.json \
  --verification /app/work/verification.json \
  --out /app/output --name figure --png --pdf
```

PNG 以 300 dpi 生成并写入实际 pHYs 元数据；PDF 记录文件头、页信息和 `pdffonts` 可用时的字体状态。后端失败链保存在 `export_report.json`。全部后端失败时保留 SVG，将缺失件置 `null` 并说明原因，不能把扩展名改成 PDF/PNG。

### 6. 完成原契约并自查

```bash
python /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --result /app/output/result.json \
  --chart /app/output/chart.json --data-index /app/output/data_index.json \
  --chart-check /app/work/chart_check.json \
  --verification /app/output/verification.json \
  --export-report /app/output/export_report.json \
  --editable-svg /app/output/figure.svg

python /skills/weekly-skill/scripts/check_result.py \
  --case /input/case.json --result /app/output/result.json
```

汇总脚本只填写标准字段；Agent 必须处理无法确定语义的原契约字段。`partial` 返回码 2 是有意的保守状态，不是成功伪装成失败。字段映射见 `references/output-contract.md`。

最终自查：

- 每个图元能否定位到实际文件、源行和字段？
- 图例类别、颜色、系列顺序与实际数据是否一一对应？
- 坐标标签、单位、刻度、误差线含义和显著性文字是否有材料依据？
- 是否保留了未绘制行、解析失败、字体替代和视觉检查限制？
- SVG 是否仍可编辑，PNG/PDF 是否为本次真实导出？
- 原契约全部字段、case_id、状态、来源、不确定性和修改记录是否完整？

## 源文件保留的图表编辑

颜色、标题、轴标签、字体等非数据修改可局部执行：

```bash
python /skills/weekly-skill/scripts/edit_chart.py \
  --svg /app/work/original.svg --chart /app/work/chart.json \
  --edits /app/work/edits.json --out /app/work/chart.svg \
  --chart-out /app/work/chart.json --report /app/work/edit_report.json
```

可用操作见 `references/chart-spec.md`。脚本检查图元几何、源行和原始值未改变。编辑后必须重跑 `chart_check`、`verify_chart` 和真实导出。

以下修改不允许局部补丁：改源值、换字段、改筛选、增删系列、改误差含义、改坐标域、交换类别。此时应修改真实数据或规格后整体重绘。不得直接拉伸柱高、移动点位或改色阶伪称数据编辑。

## 异常处理

| 情况 | 处理 |
|---|---|
| 文件缺失或格式不支持 | 区分 `failed_input` 与单表失败，写出真实路径和支持格式 |
| 缺少字段/筛选后无行 | 修正实际字段或筛选；不建空图冒充完成 |
| 空值或非数值 | 保留行级警告与 locator；其余有效图元可交付 `partial` |
| 柱类别+系列重复 | 报错；未经另行统计流程不得自动平均或求和 |
| 数值超出指定坐标域 | 扩大/修正明确定义的坐标域后重绘，不静默裁切 |
| 系列或图例错配 | 核对 `series.order`、实际类别和 `series_colors` 后重跑回读 |
| 中文或特殊符号变方框 | 用 `fc-match` 检查真实替代字体，选择可用 Noto/系统字体并重渲染、记录替代 |
| 标签过长或重叠 | 调整画布、类别换行/旋转或图例位置；保留预览检查，不能删掉科学标签 |
| 导出错或字体不可用 | 记录实际后端错误并降级；保留 SVG 和 `partial` |
| 图型超出支持范围 | 不强行套柱图；交付源索引、映射计划及 `partial` 原因 |

## 边界与最小示例

支持柱图、分组柱图、折线图、散点图和热图；当前为单面板。多面板布局、任意统计变换、箱线统计计算、显著性检验、科研关系示意图、学术 PPT 和艺术插画不属于本 Skill 核心。若任务要求超出能力，应明确部分交付，不能把不支持当作成功。

`examples/minimal/` 是明确标记的合成接口示例，不是正式案例、对照、成绩或平台运行日志。安装和维护见 `README.md` 与 `references/maintenance.md`。
