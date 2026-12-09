---
name: evidence-schematic
description: Generate or edit source-grounded scientific relationship schematics, mechanisms, pathways, experimental workflows, and containment diagrams as editable SVG with evidence-located entities and relations, geometric read-back checks, real PDF/PNG previews, source-preserving local edits, and contract-complete result.json. Use when a task asks for a scientifically faithful editable diagram from papers, text, tables, or an existing SVG; not for statistical analysis, decorative illustration, posters, or slide decks.
---

# 来源约束的科研关系示意图

## 目标与分工

从实际输入生成可复核的图稿，而不是凭领域印象补画机制。最终交付可编辑 SVG、语义模型、真实渲染 PDF/PNG、来源与修改记录、验证报告和 `/app/output/result.json`。

Agent 负责科学判断：选用材料、识别实体、判断关系类型和方向、处理歧义、填写最终契约字段。脚本负责机械工作：索引与哈希、证据查回、模型校验、布局、SVG 生成、几何回读、局部编辑保留性检查、导出和结果完整性检查。不得让脚本猜测论文中的科学关系。

## 不可违反的规则

1. 先读 `/input/case.json` 和实际 `task.md`；文件内容优先于文件名、领域标签或记忆。材料位置以 `case.json` 和实际目录为准。
2. 只画模型中的科学内容。每个实体和关系必须有实际来源定位；关系必须有能在该来源中逐字查回的 `evidence.quote`。没有证据的关系不画。
3. `source` 与 `target` 表达语义，不表达布局。抑制用钝端，激活用三角箭头；包含用组框，不用普通箭头；未知方向必须标为 `unknown`，不得猜测。
4. 数值、符号、上下标、单位和实体名称按材料保留，不擅自归一化或补全。不同来源冲突时保留各自证据并写入 `uncertainty`。
5. SVG 是主源文件，文字保持 `<text>`，节点、关系、组和图例分别位于可编辑图层。不得用位图截图冒充可编辑源文件或真实预览。
6. 预算内先保存诚实部分结果，再迭代。默认工作目录 `/app/work`，最终目录 `/app/output`。运行预算为 64 次模型请求、900 秒；避免反复重写已经正确的文件。
7. 不创建正式案例答案、对照白板、测试成绩或虚假日志。平台生成的运行记录才是正式运行证据。

## 执行流程

### 1. 确认输入、输出契约与依赖

读取 `/input/case.json` 和 `task.md`（先查 `/input/task.md`，再查当前任务目录），列出实际材料。记录 `case_id`、`output_contract`、目标尺寸/格式和编辑要求。`output_contract` 可能是字典、字符串列表或含 `name` 的对象列表，也可能缺失；不得改写原字段名。

核心脚本仅需 Python 3.10+ 标准库。PDF 文本提取优先调用 `pdftotext`；SVG 导出优先使用 CairoSVG，缺失时使用 LibreOffice 与 `pdftoppm`。运行前检查：

```bash
python /skills/weekly-skill/scripts/source_index.py --check-env
```

若 PDF 无文本层且环境提供 OCR 工具，先对真实 PDF 做 OCR，并记录工具、页码和不确定性；不得把标签或想象当作 OCR 内容。

### 2. 立即写入保底结果

```bash
python /skills/weekly-skill/scripts/init_result.py \
  --case /input/case.json --output /app/output
```

脚本为所有原契约字段保留键，初始值为 `null`，并在 `null_reasons` 说明待产出步骤。之后只增强结果，不删除未实现字段。若 `case.json` 不可读，Agent 应亲笔写 `/app/output/result.json`，至少含可确定的 `case_id`、`status: "failed_input"`、`uncertainty` 和错误原因。

### 3. 索引真实材料

对 `case.json` 中列出的每个实际文件或材料目录运行：

```bash
python /skills/weekly-skill/scripts/source_index.py \
  --input /input --out /app/work/source_index.json
```

如 `/input` 包含与本例无关的文件，改为逐个传入 `--input PATH`（可重复）。索引保留文件 SHA-256、文本行、PDF 页界和提取状态。引文仅从实际提取文本复制，可合并 PDF 换行，但不得改写科学内容。定位格式为相对路径加页码或行号，详见 `references/model-schema.md`。

### 4. Agent 编写证据化关系模型

根据材料写 `/app/work/model.json`，结构严格遵循 `references/model-schema.md`。最少包含：

- `schema_version`、`case_id`、`title`、`canvas`；
- `entities[]`：稳定 `id`、源文 `label`、可选 `kind` 和每条证据；
- `relations[]`：`source`、`target`、`type`、`direction` 和必需关系证据；
- `groups[]`：包含关系的组框及成员；
- `sources[]`：来源标识、文件、版本（材料未给版本则为 `null`）和 SHA-256；
- `uncertainty[]`：方向未知、OCR 风险、材料冲突等。

关系类型只使用 `activates`、`inhibits`、`binds`、`modifies`、`transports`、`precedes`、`indirect`、`associated`。方向使用 `forward`、`reverse`、`bidirectional`、`undirected`、`unknown`。`binds` 与 `associated` 通常用 `undirected`；`contains` 不进入 `relations[]`，而用 `groups[].members`。并列是布局属性，不伪造成因果关系。

证据最少包含 `source`、`locator`、`quote`；`source` 必须匹配 `sources[].id`。多条证据逐条保留。若只能支持较弱关系，将模型降级为材料支持的类型，而不是强化结论。

### 5. 画前校验并渲染分层 SVG

```bash
python /skills/weekly-skill/scripts/model_check.py \
  /app/work/model.json --index /app/work/source_index.json \
  --out /app/work/model_check.json

python /skills/weekly-skill/scripts/make_schematic.py \
  /app/work/model.json --out /app/work/figure.svg \
  --report /app/work/layout.json
```

`model_check` 的错误必须修复；`direction_uncertain`、证据未查回等警告必须如实保留。证据查回失败时先检查文件、页码/行号和换行，不得通过删除校验来放行。渲染器只对已确认模型布局，不推断新关系。

### 6. 回读 SVG 并导出真实预览

```bash
python /skills/weekly-skill/scripts/verify_svg.py \
  /app/work/model.json --svg /app/work/figure.svg \
  --out /app/work/verification.json
```

回读检查实体/关系覆盖、额外科学元素、文字、证据属性、标记类型、箭头端点与语义方向、组框包围关系、图例和位图嵌入。失败时修改模型或布局后重新渲染；不得伪造验证报告。

回读无错误后执行：

```bash
python /skills/weekly-skill/scripts/export_svg.py \
  --svg /app/work/figure.svg --model /app/work/model.json \
  --source-index /app/work/source_index.json \
  --verification /app/work/verification.json \
  --out /app/output --name figure --png --pdf
```

导出报告记录实际后端、命令退出状态、尺寸、文件大小和失败原因。CairoSVG 不可用时，自动尝试 LibreOffice 转 PDF，再由 `pdftoppm` 以 300 dpi 栅格化。后端全部失败则保留 SVG 和验证报告，将缺失导出件置 `null` 并说明原因，状态为 `partial`，不得把 SVG 扩展名改成 PNG/PDF。

### 7. 完成结果契约与最终自查

将 `figure.svg`、`model.json`、导出件、`source_index.json`、各验证报告和导出报告纳入 `/app/output/result.json`。可先用汇总脚本填入标准字段；它会保留不能可靠自动映射的原契约字段及原因，Agent 必须按实际产物处理这些字段。字段语义映射见 `references/output-contract.md`。

```bash
python /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --result /app/output/result.json \
  --model /app/output/model.json --source-index /app/output/source_index.json \
  --model-check /app/work/model_check.json \
  --verification /app/output/verification.json \
  --export-report /app/output/export_report.json \
  --editable-svg /app/output/figure.svg
```

脚本在关键报告通过且契约无未解决字段时才写 `complete`，部分完成返回退出码 2 并保留 `partial`；这不是科学或导出失败。若输出目录已有 `model_check.json`，上述 `--model-check` 也可指向该副本。最终检查：

```bash
python /skills/weekly-skill/scripts/check_result.py \
  --case /input/case.json --result /app/output/result.json
```

只有源文件、实际预览、来源记录和验证均存在且无错误时，才使用 `status: "complete"`。部分完成使用 `partial`，逐字段保留 `null` 及原因。自查至少回答：

- 图中每个关系是否有可定位、可查回的原文证据？
- 抑制、激活、未知方向和包含的图形语义是否与模型一致？
- 图例、标签、数值和单位是否与实际材料一致？
- SVG 是否保留文字和分组而非整图栅格化？PDF/PNG 是否由本次文件真实生成？
- 原 `output_contract` 的每个字段、状态、来源、不确定性与修改记录是否齐全？

## 编辑已有 SVG

适用于本 Skill 生成的自描述 SVG，或带有稳定节点 ID 的外来 SVG。先备份原文件，写编辑 JSON，再运行：

```bash
python /skills/weekly-skill/scripts/edit_svg.py \
  --svg /app/work/original.svg --model /app/work/model.json \
  --edits /app/work/edits.json --out /app/work/figure.svg \
  --model-out /app/work/model.json --report /app/work/edit_report.json
```

支持 `set_node_label`（必须附新证据）以及节点/关系的 `set_fill`、`set_stroke`、`set_font_size` 局部属性修改。脚本比较 untouched 元素并记录实际变化。新增/删除实体或关系、改变连接端点、翻转方向、改变包含成员均属于结构编辑：必须修改模型后整体重渲染并重新验证，不能仅移动箭头。外来 SVG 无语义模型时，先从真实来源重建模型，并在修改记录注明无法保证原图层全部保留。

## 异常处理

| 情况 | 处理 |
|---|---|
| 输入缺失或不可读 | 保留保底 `result.json`，区分 `failed_input` 与部分材料缺失，列出实际路径 |
| PDF 是扫描件或提取失败 | 使用可用 OCR；无 OCR 时保留可处理部分并标记页级缺口 |
| 证据查回失败 | 修正来源定位和逐字引文；仍无依据则删除该关系或降级为部分结果 |
| 关系方向不明或材料冲突 | 使用 `unknown`/较弱关系，双方证据与解释写入 `uncertainty` |
| 图过宽、文字溢出或关系交叉 | 调整画布、标签换行和布局系数后重渲染；不得裁切科学内容 |
| 验证失败 | 根据 `verification.json` 的错误码修模型/图，保留失败记录，不改写为通过 |
| 字体缺失 | 用 `fc-match` 检查实际替代字体；优先通用字体，记录替代，不虚构字体嵌入状态 |
| 导出后端缺失或失败 | 按后端链降级；保留真实错误、SVG 和部分结果 |
| 剩余预算不足 | 优先完成结果契约、已有文件路径、来源和不确定性，不开启新一轮大规模重排 |

## 边界与最小示例

本 Skill 不负责统计方法选择、数值统计计算、艺术插画、海报、封面、学术 PPT 或论文写作。涉及已有数据图表时，可保留数据—图例映射和来源，但统计重绘超出核心范围时应标为 `partial`。

`examples/minimal/` 提供完全合成、非正式案例的最小输入、模型、调用命令和示意输出树。其内容只用于说明接口，不代表评分结果或平台案例。依赖和部署说明见 `README.md`；版本、来源与维护信息见 `references/maintenance.md`。
