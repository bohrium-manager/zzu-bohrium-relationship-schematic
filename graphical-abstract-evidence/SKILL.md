---
name: graphical-abstract-evidence
description: Create or locally edit a source-bound, single-page scientific graphical abstract with question-method-result-conclusion narrative panels, biological/entity relationships, actual-data charts, editable layered SVG, page/row evidence, and real PDF/PNG previews. Use for paper figure workorders, graphical abstracts, mechanism/flow summaries and scientific figure editing; not for slide decks, unsupported causal conclusions, or automatic statistical inference.
---

# 证据绑定的单页图形摘要

从真实论文与数据提取“研究问题—方法—核心结果—结论”，将它们放进同页可编辑叙事面板，并与实体、关系、分区及逐个数据标记建立映射。对于明确的原图编辑工作，先保留原始结构和来源，不能为套模板而重画成无关图。

## 触发边界

适用于图形摘要、机制/流程与实体关系图、原始科研图局部的有依据修改，以及定量结果的数据图。具体工作单 `graphical_abstract` 优先于泛性的 PPT 说明，本 Skill 不交付幻灯片。

支持 CSV/TSV、扁平 JSON 数据数组及 XLSX 第一工作表。支持柱状/分组柱状、折线、散点和热图。脚本校验来源、结构与显式映射，不替 Agent 判断科学含义、研究方案或统计显著性。

## 正式评测执行顺序

### 1. 先读工作单、原图与原输出字段

安装位置为 `/skills/weekly-skill`。输入是 `/input/case.json`、实际 `task.md`、案例中列出的图稿 workorder、论文和源数据。工作只能在 `/app/work`，最终图稿与报告必须在同一 `/app/output`。约 900 秒预算内先保存 partial，再实时完善。

原题原文“Primary biological sources for figure03; actual source data for charts”表明至少有生物来源与真实数据图两个方向。不能据标签猜数据、选择固定科学答案或把正式案例硬编码在模型里。

```bash
python /skills/weekly-skill/scripts/init_result.py \
  --case /input/case.json --output /app/output
```

默认接口含 `case_id/status/editable_source/export_artifact/content_map/compliance_checks/exceptions`，加 sources、uncertainty、change_records 和 null_reasons。实际 `output_contract` 有其他字段时必须原样保留并完成其语义。

- **原图编辑优先：**先读原文件格式、元素、源 hash、要保留/修改的对象。以原结构局部编辑，记录 patch；任意不可读、不同源或不可保留几何时说明 partial。
- **重新组织图形摘要：**建立四个叙事面板及科学图元模型，避免只堆图表或把相关性箭头升级成因果箭头。
- **真实数值图：**选择最小有意义的图表，为每个 mark 保留源行与 raw value；不凭图形搜集或伪造 CSV。

### 2. 建立有版本的来源位图

```bash
python /skills/weekly-skill/scripts/source_index.py \
  --input /实际论文或正确材料路径 --out /app/work/source-index.json
python /skills/weekly-skill/scripts/source_data.py \
  --input /实际CSV/TSV/JSON/XLSX --out /app/work/data-index.json
```

论文 PDF 使用 `pdftotext -layout` 输出页和行 locator，文本逐行索引；数据按源文件物理行、JSON record 或 XLSX 工作表行号定位。每条 source 都含 SHA-256，改变文件、源行、字段含义或分辨率后重新索引与生成。

扫描 PDF 无文字层必须用真实 OCR/查看原页并标局限。不要创建“论文转录摘要”来替代已提供 PDF。版本未知写 null，不编造 DOI、卷页或作者。

### 3A. 建立图形摘要与面板—图元证据模型

模型及范例见 [references/model-schema.md](references/model-schema.md) 和 [examples/minimal/model.json](examples/minimal/model.json)。

`graphical-abstract/v1` 包含：

- `panels[]`：`question`、`method`、`result`、`conclusion` 各一项，`order` 依次为 1–4。每项有非空 `summary`、证据和可选 `entity_ids`、`relation_ids`、`chart_ids`。
- `entities/relations`：以实体 ID、实际 label 和关系类型保存机制、流程或流程依赖；因果方向不明时标 unknown，关联/结合不等于激活。每个科学对象必须有引文及定位。
- `regions/localizations`：只有在原文支持时才写 compartment/membrane 或布局区段。不要凭空补细胞、组织层级、分子结合或器官定位。
- `groups`：仅限来源支持的包含关系，不能把邻近实体误写成结合体，也不能把简洁摘要需要省略的细节当成缺失发现。
- `charts[]`：声明与面板关联的真实图表 ID；数值事件本身由下面的图表管线完整验证。不要在只有两者数值差异时创造通路或统计显著性。
- 可按需支持已给定的步骤编号、明确装置接口与布局；原任务不要求时避免无关装配细节。

每块面板须有实际摘要和可回查证据。若确实缺少某四要素内容，不要虚构叙述：报告中写明缺失和其来源范围。忠实复现/修改原图时可不用强制模板；专为图形摘要组织单页时不可悄悄丢四要素后仍标记完成。

### 3B. 建立真实数据标记映射

`graphical-abstract-chart/v1` 需含 `case_id`、`title`、`chart_type`、唯一源文件 hash 和 `encoding`，其中：

- `x.field` 是类别或数值；`y.field` 是数值（热图行类别除外），写明可见单位。
- `series.field` 选择真实分组列；热源 `value.field` 保存实际格子数。
- `error.field` 仅在有真实来源时绑定，且 `meaning` 说明误差究竟是 SD、SE、CI 或论文其他定义，不能自动解释为不确定性。
- `filters` 明确排除依据但不静默插补/重复聚合。只保留当前任务所需组，任何有效源行未通过映射都要说明。

柱/分组柱的类别—系列组合必须唯一，零基线与数值长度经反算；负值和误差棒保留真实符号与尺度。缺数据不可自动作零，相关性不可默认写成因果，颜色仅编码声明的分组或数值。

### 4. 模型/数据验证、作图与回读

示意图：

```bash
python /skills/weekly-skill/scripts/model_check.py /app/work/model.json \
  --index /app/work/source-index.json --out /app/work/model-check.json
python /skills/weekly-skill/scripts/make_schematic.py /app/work/model.json \
  --out /app/work/figure.svg --report /app/work/layout.json
python /skills/weekly-skill/scripts/verify_svg.py /app/work/model.json \
  --svg /app/work/figure.svg --out /app/work/svg-check.json
```

数据图：

```bash
python /skills/weekly-skill/scripts/chart_check.py /app/work/chart.json \
  --index /app/work/data-index.json --out /app/work/chart-check.json
python /skills/weekly-skill/scripts/make_chart.py /app/work/chart.json \
  --index /app/work/data-index.json --out /app/work/chart.svg --report /app/work/chart-layout.json
python /skills/weekly-skill/scripts/verify_chart.py /app/work/chart.json \
  --index /app/work/data-index.json --svg /app/work/chart.svg --out /app/work/chart-verify.json
```

示意图独立检查四要素角色/顺序、摘要与图元链接、实体/关系/引文、相对位置、箭头语义、文本截断和 SVG 分层。检查器不会仅凭同一渲染器的报告宣称正确。

数据检查从实际 SVG 反解 x/y 数据值、类别/系列坐标、误差长度和热图颜色 bin，并与唯一索引行 raw value 比较。并非只比对 JSON 中的“已生成值”。类别标签逐个回读并检查画布边界估计，旋转字体与字体实际外观仍需真实预览。

警告不能被删除。数值非有限、字段不在源表、hash 不同、重复柱值或几何脱离数据均失败。遇到不适用不支持的复杂自由曲线、未经建模的原图形状、任意立体绘图或组合图形时保留局部成果并说明，而不是把另一种图形当作完成。

### 5. 只对可证明的具体对象做局部编辑

示意模型支持 `set_node_label`、`set_panel_summary`、`set_fill`、`set_stroke`、`set_font_size`。文本/结论修改必须给新 `evidence`，所有操作需 `reason`。

```bash
python /skills/weekly-skill/scripts/edit_svg.py \
  --svg /app/work/figure.svg --model /app/work/model.json \
  --edits /app/work/edits.json --out /app/work/final.svg \
  --model-out /app/work/final-model.json --report /app/work/edit-report.json
```

图表使用 `edit_chart.py`：`--svg`、`--chart`、`--edits`、`--out`、`--chart-out`、`--report` 六参数均需要，支持系列色、标题、轴标签、字体。它逐项核对 mark 的原始值、源行和几何不变；不能通过它偷偷改数据或比例。

```bash
python /skills/weekly-skill/scripts/edit_chart.py \
  --svg /app/work/chart.svg --chart /app/work/chart.json \
  --edits /app/work/chart-edits.json --out /app/work/chart-final.svg \
  --chart-out /app/work/chart-final.json --report /app/work/chart-edit-report.json
```

步骤、关系拓扑、数值字段、筛选、数值坐标、比例和新实体必须回模型重绘。编辑器检查未触及节点/关系/面板 XML 的保持。长名局部改动按现有允许宽度换行；保留不下时拒绝省略文字，需重新设计或重绘。

### 6. 真实导出与实际查看

先在同一个 `/app/output` 创建 scaffold，然后导出；不要把 result 存在 A 目录而 SVG/PNG 存在 B 目录。

```bash
python /skills/weekly-skill/scripts/export_svg.py \
  --svg /app/work/final.svg --model /app/work/final-model.json \
  --source-index /app/work/source-index.json --verification /app/work/final-svg-check.json \
  --out /app/output --png --pdf
```

图模式用 `--name chart`，模型/索引/验证换成相应数据路径。真实 backend 为 CairoSVG 或有记录的 LibreOffice+Poppler。SVG 配套源模型、索引和验证保留，PNG 读 pHYs、PDF 读页数/页面大小及可用时 `pdffonts` 状态。

编辑后须重导出当前版本。旧 PDF 以 mtime 重新驱动，PNG 本轮需重建时必须复制新位图，不因同名文件已存在而留旧图。二次修改应比较实际哈希，并在 PDF/PNG 两者都核查。

**强制实际查看图像/PDF**，主要看：面板阅读顺序、四要素是否确实出现、结论条件、箭头触边、类别/误差/单位/图例、字体替换、横纵文本重叠、画布裁切。自动报告和 stdout 成功不是预览。长类别会有限扩展宽度或多行置于轴下，无法保持可读时明确失败。

### 7. 原契约汇总与诚实状态

```bash
python /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --result /app/output/result.json \
  --model /app/work/final-model.json --source-index /app/work/source-index.json \
  --model-check /app/work/final-model-check.json \
  --verification /app/work/final-svg-check.json \
  --export-report /app/output/export_report.json \
  --editable-svg /app/work/final.svg --edit-report /app/work/edit-report.json
python /skills/weekly-skill/scripts/check_result.py \
  --case /input/case.json --result /app/output/result.json \
  --out /app/output/result-check.json
```

图模式参数换成最终 chart/index/check/verify。示意模式自动写 panels→scientific elements；数据模式写 data_mapping、encoding、行级原始值、数值反算和未绘制行状态。未知原契约字段需 Agent 按实际对象填写，不能用雷同无关字段敷衍。

`complete` 仅在实际报告通过、无原字段空值、预览真实生成、源行无未说明遗漏时赋值。缺材料、无法判断、字体/导出失败，分别记录类型、文件与原因；应部分完成但仍有预览可留为 partial，不能因 finalizer 非零就删除已生成的真实图像。

## 依赖与异常处理

- 核心文本/PDF 索引、模型和 SVG 使用 Python 标准库；PDF 需 Poppler。
- XLSX 需要可选 `openpyxl`（`data_only=True`）。CSV/TSV/扁平 JSON 无需外部包。
- SVG 转 PDF/PNG 优先 CairoSVG，回退需 LibreOffice 与 Poppler；字体实际检查使用 fc-match/pdffonts。
- 原始来源或字段缺失：标缺，不用输入名称猜列、组数或值。
- 因果/组间统计意义不明：不改箭头方向、不加显著性星号、不推断实验质量；使用 `uncertainty`。
- 数据行未绘制：保留 valid source 的 locator 与原因；未明确省略时 partial。
- 面板过密、长标签遮挡、原图元素无法映射、字体缺失：调整以满足可读性或保留 partial；不能粉饰报告。
- 预设草图和示例均为合成界面数据，不作正式案例答案、真实论文复证或对照评分。

## 最小示例与参考

```bash
cd /skills/weekly-skill
python scripts/self_test.py
```

六项合成检查覆盖：四要素/角色顺序、面板证据与端点、数值 hash 与几何、两种源保留编辑和实际导出、长分类标签，以及缺数值 partial。

完整两种调用见 [examples/minimal/README.md](examples/minimal/README.md)。模型说明、输出契约与维护边界：

- [references/model-schema.md](references/model-schema.md)
- [references/output-contract.md](references/output-contract.md)
- [references/maintenance.md](references/maintenance.md)
- [关系与面板符号](symbols/symbols.json)、[期刊图形样例](styles/journal.json)
