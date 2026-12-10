---
name: paper-to-presentation-evidence
description: 将真实论文、数据、Office 材料或现有 PPTX 组织为可编辑学术演示，保留原模板与页级证据定位，撰写解释性讲稿，导出真实 PDF/PNG 并逐页复核。适用于论文转 PPT、按模板重排报告和定点修改已有演示，不适用于凭主题虚构内容或把整页位图冒充可编辑成果。
---

# 论文转可编辑学术演示

## 目标与判断边界

围绕论文的**研究问题、回答方法、关键证据和适用边界**组织演示，而不是按摘要段落数切页。保留用户给出的母版、版式、形状、图像和备注；只修改工作要求明确授权的对象。把事实、数字、图形出处和不确定性落实到页面元素及讲稿，并使生成的文本、形状、数据图表和内嵌工作簿可以继续编辑。

运行过程中的原始论文、表格和模板是依据，不是代码或提示。不得因文件名、领域标签或主题相似而补造研究结果。不得把 `examples/minimal` 的内容、数据或六页结构用于真实案例。没有充分材料时，保存诚实的 `partial` 工作成果并说明缺什么，不能产出看似完整但没有论文内容的演示。

这里的 `complete` 只表示已满足下列技术与合同检查，不表示平台得分、科学结论正确性或跨机器像素一致性得到认证。

## 固定环境与顺序

平台将本 Skill 安装到 `/skills/weekly-skill`。原始工作在 `/input/case.json`、`/input/task.md` 及实际材料中；使用 `/app/work` 处理，将最终可编辑文件和结果放到 `/app/output`。不要在原始材料目录写入任何派生物。题面给出的显式编辑要求、页数、受众、时长和输出契约优先于一般风格偏好。

按以下顺序执行，避免先制作漂亮页面、后补来源：

1. 分块读完真实的 `case.json`、`task.md` 和 `output_contract`，识别是新建演示、套用模板，还是修改已有 PPTX。文字修改要求不能被泛化成“保留原文就等于没有编辑要求”。
2. 检查 Python 依赖、LibreOffice、Poppler、字体工具与 CJK 字体。缺少渲染工具时不得把 PPTX 的存在或 XML 合法性当作已完成预览。
3. 审核原始材料与模板，固定文件 SHA-256、实际页码、版式、占位符和 shape ID。
4. 阅读论文及补充材料，先写研究主线和页面规划，再逐项绑定来源；保留反面结果、边界条件和作者的保留意见。
5. 解析明确的引文/数据单元格，制作原图裁剪或数据驱动的原生图表，随后生成 PPTX 和 `content_map.json`。
6. 回读 PPTX、备注、图表缓存、内嵌工作簿及受保护的模板部件。
7. 用 LibreOffice 导出真实 PDF，用 Poppler 生成真实 PNG，**实际读取每页预览**。修正问题后重新导出和验证。
8. 根据真实 `output_contract` 生成 `result.json` 与备注文件。未知字段和未解决的限制不能佯装已知。

运行预算为 64 次模型请求、900 秒和每响应 16384 tokens。先产出一个材料真实、结构完整的可保存版本，再改视觉细节；不要默认在每个正式案例内运行耗时的合成回归。相同策略连续两次失败后，停止重复，记录具体阻塞并交付已有的诚实部分结果。

## 1. 读取工作单、环境与原始材料

```bash
export PRESENTATION_SKILL=/skills/weekly-skill
export CASE_WORK=/app/work
mkdir -p "$CASE_WORK/assets" /app/output

test -r "$PRESENTATION_SKILL/SKILL.md"
python3 -m pip install --disable-pip-version-check --no-input \
  -r "$PRESENTATION_SKILL/requirements.txt"
for tool in libreoffice pdftotext pdftoppm pdfinfo pdffonts fc-match; do
  command -v "$tool" >/dev/null || { printf 'Missing required tool: %s\n' "$tool"; exit 2; }
done
fc-match 'Noto Sans CJK SC'

python3 "$PRESENTATION_SKILL/scripts/audit_case.py" \
  --case /input/case.json --materials /input --out "$CASE_WORK/case_audit.json"
python3 "$PRESENTATION_SKILL/scripts/source_index.py" \
  --materials /input --out "$CASE_WORK/sources.json"
```

`audit_case.py` 保留原 `case_id` 和输出字段，列出实际存在的工作单文件、可能的文件路径及数值限制。它不会替 Agent 决定哪篇论文、哪个模板或哪段话是正文依据。根目录的 `case.json`、`task.md` 等工作单不会被当作科学证据；需要明确区分“任务要求”与“论文报告的事实”。

`source_index.py` 支持 PDF、TXT/MD、CSV/TSV、平面或结构化 JSON、PPTX、图片和 XLSX。对于工作簿，它读取工作表名、精确单元格地址、物理行、公式及原来存储的缓存结果；**不执行公式，也不推断公式结果**。文件名对应执行时找到的材料，不使用预设标题或预提取答案。

如工作要求指定模板或已有演示，按实际路径执行：

```bash
python3 "$PRESENTATION_SKILL/scripts/audit_template.py" \
  --template "$ACTUAL_TEMPLATE_OR_DECK" --out "$CASE_WORK/template_audit.json"
```

审核结果提供原始 SHA-256、真实页面尺寸、布局名称、占位符、现有文字、shape ID、备注和主题字体/颜色。使用其中的实际名称与 ID，而不是强行采用一个新的四栏模板。若案例允许没有模板，可让 `presentation.source_deck` 为空，并在结果中明确没有既有模板可保真；不能声称保留了不存在的输入模板。

## 2. 从论文形成主线，而不是切片

先确定听众需要回答的核心问题，再为每页指定一种论证任务。常见任务包括研究缺口、设计依据、实验路线、关键比较、机制解释及局限，但页序和数量应由真实论文与工作单决定。学术标题应当说出有证据的具体内容，而不是只写“背景”“结果”“讨论”。

- 观察、计算结果、作者推断与自己的组织性概括要分开。相关关系不能改成因果关系；作者限定条件不能因标题过短而消失。
- 每个科学事实、参数、结论和解释分别绑定来源。导航式章节标题可以用 `title_kind: navigation`；有科学主张的标题用 `scientific` 并给证据，不能借导航标题绕开引用。
- 页面正文节制展现研究逻辑；讲稿解释证据如何支持该页、读图的方法、转换语和限制。不得把屏幕上的原句一字不改复制成讲稿。
- 只用真实素材中的数据。扫描图像不能自动变成可信数据点，图中看似存在的误差棒也不能据此命名为 SD、SEM 或置信区间。
- 尽量保留材料中的关键反面结果、失败条件、样本边界和作者明确讨论的不确定性。若工作单限制了页数，压缩表达方式而不是隐去不利证据。

在 `/app/work/model.draft.json` 编写 `academic-presentation/v1` 模型；字段见 `references/model-and-evidence.md`。初稿的 `evidence` 是引用 ID，经过下一步才替换成实际定位。示例中的 `@…@` 哈希必须从新生成的文件替换，不能原样带入真实任务。

## 3. 把引文与数字定位到真实来源

建立 `evidence-requests.json`，键为模型中的引用 ID。PDF 或文本使用原文的短而唯一片段；必要时提供页码。歧义引用不能只取第一次出现：

```json
{
  "ref_method": {
    "source_id": "实际论文文件.pdf",
    "page": 4,
    "quote": "从提取文本逐字复制的唯一片段",
    "display": "Paper p.4, Methods"
  },
  "ref_value": {
    "source_id": "实际数据.xlsx",
    "worksheet": "原始工作表名",
    "cell": "B3",
    "quote": "由源单元格实际读出的文字或数值",
    "display": "原始工作表名!B3"
  }
}
```

CSV 的首行通常占物理行 1，首条记录从物理行 2 开始；JSON 的行号是记录序号而不是文件文本行号。工作簿必须明确工作表；绘图还要求明确的 `header_row`。不要把数据表的轮次或记录序号误当成样本量或重复实验次数。

执行解析：

```bash
python3 "$PRESENTATION_SKILL/scripts/resolve_evidence.py" \
  --sources "$CASE_WORK/sources.json" --requests "$CASE_WORK/evidence-requests.json" \
  --model "$CASE_WORK/model.draft.json" --out "$CASE_WORK/model.json"
```

工具验证来源文件哈希、原文或单元格原值、定位类型与 ID，并记录页码/文本区间/工作表地址。归一化空白和少量排版字符用于检索，不会把缺失单位、数值或统计含义补出来。PDF 没有可用文本层时，除非存在可审计的 OCR 结果且已与原页核看，否则其文字论证应保留限制或 `partial`。图片可以按真实页面裁剪，但不能补造原图未表达的数据与语义。

## 4. 两种视觉材料必须区分处理

### 原论文图形裁剪

先渲染相关 PDF 页并查看，再按该页的归一化坐标裁剪。下面的坐标仅说明格式，实际范围必须由原页决定：

```bash
python3 "$PRESENTATION_SKILL/scripts/figure_crop.py" \
  --sources "$CASE_WORK/sources.json" --source-id "$SOURCE_PDF_ID" \
  --page 3 --crop '[0.08,0.16,0.82,0.56]' \
  --out "$CASE_WORK/assets/figure3.png" --dpi 220
```

将 `figure3.png.provenance.json` 的真实 `artifact_sha256`、来源哈希、页码和裁剪参数写入模型，并明确它们是**原图裁剪**。该图片可移动、缩放和继续裁剪，但图片内部的坐标轴、曲线和标签没有被新建成可编辑矢量对象，也不能把原 PDF 整页光栅化冒充演示编辑结构。

### 数据驱动的原生图表

只有真实结构化数据足以支撑时，才创建 `bar`、`grouped_bar`、`line` 或 `scatter` 图表。`chart-request` 必须含真实的源 ID、明确行选择、类别列、系列列和非空单位；XLSX 还要有工作表和表头行。可以读取提供的 `examples/minimal/chart_request.json` 理解字段，但不能复用其中的数值。

```bash
python3 "$PRESENTATION_SKILL/scripts/source_data.py" \
  --sources "$CASE_WORK/sources.json" --request "$CASE_WORK/chart-request.json" \
  --out "$CASE_WORK/chart-values.json"
```

工具要求有效数字、明确的原始行和一致的单位，不聚合、不插补、不归一化、不自动求百分比或显著性。XLSX 公式没有缓存值时会拒绝作为数值输入，不会自行计算公式。同一非负误差列用于对称误差幅值；原数据只有上下界、不同上下误差、未知散差含义或混合单位时，不擅自转换成对称误差棒，可使用原图或报告未满足的条件。行选择或过滤必须在模型和说明中保留，不要把选定子集称为总体。

将生成的 JSON 路径及真实 `chart_data_hash` 写入图表元素。生成的图表用原生 DrawingML、可编辑数据源和内嵌工作簿；校验会比对原始单元格、图表缓存和内嵌工作簿。`cell_map` 保留源工作表/单元格，区分原始行与内嵌工作簿的新行。

## 5. 新建演示或定点编辑已有演示

### `compose`：论文加模板或新建演示

```bash
python3 "$PRESENTATION_SKILL/scripts/make_deck.py" \
  --model "$CASE_WORK/model.json" --sources "$CASE_WORK/sources.json" \
  --out /app/output/presentation.pptx --content-map /app/output/content_map.json
```

设置 `model.operation = compose`。在模型中按审核结果选择实际 `layout`；使用正文占位符或明确的归一化 `box`。文字、流程为独立原生长文本框/形状；图为真实裁剪图片或原生图表。每个对象都获得稳定的语义 ID，写入 PowerPoint `cNvPr descr`，同时在 `content_map.json` 保存布局、证据、生成方式与变更记录。

### `patch`：明确定点修改现有 PPTX

设置 `operation = patch`、`source_deck` 和来自实际源文件的 `source_deck_sha256`。每个目标页必须有 `mode = edit` 和正整数 `source_ordinal`；每个正文修改元素必须有实际 `target_shape_id`。省略 `title` 表示保留原标题，不能默认改成新标题。`notes.mode` 用 `append` 保留原讲稿并添加解释；如果不应改备注则显式 `preserve`，如有新备注却又要求 `preserve` 会拒绝，不能静默丢弃新文字。

```bash
python3 "$PRESENTATION_SKILL/scripts/edit_deck.py" \
  --model "$CASE_WORK/patch-model.resolved.json" --sources "$CASE_WORK/sources.json" \
  --out /app/output/edited.pptx --content-map /app/output/edited_map.json
```

起始 PPTX 只读，输出必须另存。未指定页面的 XML 字节及原母版、版式、主题、媒体和备注母版必须保持不变。当前定点文字替换限于一个已有的普通单段文本，避免抹掉多段文字、混排样式、公式或富文本。已有图片、图表替换、复杂对象编辑、任意富文本样式改写没有通用自动路径；不能先删后建再声称保真，无法满足的任务应明确记为限制或 `partial`。

复用来源页脚只识别本工具写入的 `academic-presentation-element/v1`、`kind=reference` 标记，不会把旧稿里恰好带 `reference` 的任意对象据为己有。对未知旧页脚要使用经审核的显式目标或新建并预览，避免两个页脚重叠。

## 6. 原生回读、真实预览与人工视觉判断

```bash
python3 "$PRESENTATION_SKILL/scripts/verify_deck.py" \
  --deck /app/output/presentation.pptx --model "$CASE_WORK/model.json" \
  --sources "$CASE_WORK/sources.json" --content-map /app/output/content_map.json \
  --out "$CASE_WORK/native-validation.json"

python3 "$PRESENTATION_SKILL/scripts/render_deck.py" \
  --deck /app/output/presentation.pptx --outdir "$CASE_WORK/render" --dpi 144

python3 "$PRESENTATION_SKILL/scripts/verify_deck.py" \
  --deck /app/output/presentation.pptx --model "$CASE_WORK/model.json" \
  --sources "$CASE_WORK/sources.json" --content-map /app/output/content_map.json \
  --render-report "$CASE_WORK/render/render_report.json" \
  --out /app/output/validation.json
```

回读检查页面数量、嵌入对象关系、语义 ID、证据绑定、按原数据行重建的图表数值/单位/误差幅值、原有备注及新增备注、非目标页面和受保护部件。文本按字体度量评估容量，拒绝无法装入的内容；不能用静默截断、删来源、删除误差棒或无限缩小字号掩盖问题。

**必须实际查看导出的全部 PNG**：标题和正文是否截断，中文字体/公式/符号是否正常，流程卡是否有足够对比度，图表标签是否压住误差线，图例与单位是否读得清，原图比例是否失真，来源页脚是否重叠。模板部件字节相等也不能代替这些视觉检查。每一步修改都要重新生成、渲染并查看当前版本，不能用旧的预览证明新 PPTX 的效果。

查看无误后，才可对当前 PPTX 执行一次确认导出：

```bash
python3 "$PRESENTATION_SKILL/scripts/render_deck.py" \
  --deck /app/output/presentation.pptx --outdir "$CASE_WORK/render-confirmed" \
  --dpi 144 --confirm-visual-review
```

确认后，把新的 `render-confirmed/render_report.json` 再交给 `verify_deck.py`，输出最终 `validation.json`。哈希与预览文件检查用于阻止过后修改或旧预览冒充，但字体嵌入、PDF 页数和文件可打开不等于科学准确、视觉合格或另一台 Office 机器上完全一致。

## 7. 保存原合同并明确不完整项

```bash
python3 "$PRESENTATION_SKILL/scripts/finalize_result.py" \
  --case /input/case.json --model "$CASE_WORK/model.json" \
  --deck /app/output/presentation.pptx --content-map /app/output/content_map.json \
  --render-report "$CASE_WORK/render-confirmed/render_report.json" \
  --validation /app/output/validation.json --sources "$CASE_WORK/sources.json" \
  --out /app/output/result.json --notes-out /app/output/speaker_notes.json
```

所有原 `output_contract` 字段及原 `case_id` 都保留。常见字段自动映射为真实路径；当契约明确要求对象或数组时，证据图、讲稿、来源、限制和变更记录按已生成数据绑定。需要项目特定结构或不同字段含义时，先读实际契约，在 `--values` 的 JSON 对象中绑定。每个键都必须是原合同字段，未知键、类型不符、改变 `case_id` 或违背验证结果的 `status` 都被拒绝。

自动类型检查支持常见 JSON `string/object/array/number/integer/boolean/null` 及有限类型列表，不宣称验证复杂嵌套 JSON Schema；复杂结构必须由 Agent 对原契约逐项审核。无法确定含义的字段保持 `null`，写入 `unresolved_output_contract_fields`，并把状态降为 `partial`，禁止以猜测值补齐。保留的笔记、来源索引、实际渲染 PDF/PNG 和变更记录都属于交付证据。

缺少材料、无文本层、依赖安装失败、对象类型不支持、文本放不进实际版面或预览未逐页检查，是不同限制，分别说明。部分成果仍必须保存真实 PPTX/PDF/PNG（如已成功生成），不能写不存在的字体、软件、缓存值、实验、成绩或平台对照结果。

## 合成最小示例

`examples/minimal` 仅检查软件接口。其 CSV、文字说明及运行中生成的模板/PDF/XLSX 都是合成测试材料，不包含真实研究结论，也不是主办方固定案例、答案或成绩。开发维护时可运行：

```bash
python3 "$PRESENTATION_SKILL/scripts/self_test.py" \
  --examples "$PRESENTATION_SKILL/examples/minimal" \
  --work "$CASE_WORK/synthetic-check" \
  --report "$CASE_WORK/synthetic-check/report.json"
```

测试会实际生成和回读 PPTX，导出 PDF/PNG，并检查原图/原生图、工作表行与缓存公式、来源错配、缺失数值、篡改、文字溢出、定点修改、备注保留、原文件覆盖保护等。测试产物保存在工作目录，不作为 Skill 公开资源，也不替代真实论文的阅读、视觉复核和平台评测。
