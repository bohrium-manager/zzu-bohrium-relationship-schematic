---
name: biological-mechanism-pathway
description: Create or locally edit evidence-mapped biological mechanism and pathway figures from actual papers, figure workorders, tables, or textual materials, with gene/protein naming distinctions, activation/inhibition/modification/transport semantics, source-declared subcellular compartments, transmembrane placement, feedback routing, layered SVG, and real PDF/PNG export. Do not use for academic slide decks or for statistical claims without source evidence.
---

# Biological mechanism and pathway figures

把真实材料转成可编辑、可逐条追溯的生物机制图。核心职责是生物实体、关系、方向、亚细胞位置和图例的一致表达；唯一性包括跨膜边界和反馈路径的独立几何回读。科学判断来自实际材料与 Agent，不由关键词脚本替代。

## 适用边界

适用于有实际来源的受体—配体、激酶级联、复合物、反馈环、细胞类型或多区室通路，以及这些图稿的标签/颜色局部编辑。可以用实际数据字段说明颜色或大小编码，但不得计算源材料未给出的表达量、统计显著性或实验结论。

不用于 PPT、无来源的装饰插图、论文全文写作。若任务要求完全不同的统计图或任意自由排版，保留对应工作单并说明本流程的适用范围，不用通路语义替代数据检查。正式 `biological_mechanism_pathway` 案例以实际 `figure-workorder.json`、论文和数据为准，fiction labels 不能指导内容。

## 在固定评测环境中的执行顺序

按以下顺序工作，避免科学关系尚未核验就生成看似完整的图片。步骤 1–3 的结果先落盘，再逐步完善。

### 1. 读取真实输入并建立结果脚手架

- 运行环境为官方 DeepSeek Harness；本目录被安装为 `/skills/weekly-skill`。
- 读 `/input/case.json`、`task.md`，以及该案例列出的实际 `artifacts/figure-workorder.json`、论文、补充材料、数据文件。不得假设固定文件一定叫某个名称，也不得使用提交包中的合成数据替代真实来源。
- 工作文件置于 `/app/work`，最终真实文件与 `result.json` 置于 `/app/output`。保证在约 900 秒内先完成可用版本。
- 立即运行：

```bash
python /skills/weekly-skill/scripts/init_result.py \
  --case /input/case.json --output /app/output
```

保留原 `output_contract` 字段。默认生物通路接口包含 `case_id`、`status`、`editable_source`、`export_artifact`、`content_map`、`compliance_checks`、`exceptions`；运行时还保留 `sources`、`uncertainty`、`change_records` 和 `null_reasons`。

### 2. 索引论文和补充材料

```bash
python /skills/weekly-skill/scripts/source_index.py \
  --input /实际来源目录或文件 \
  --out /app/work/source_index.json
```

`--input` 可重复。PDF 使用实际 `pdftotext -layout` 页码与行号，文本逐行记录。SHA-256 用于绑定模型生成时看到的文件，不是来源真实性证明。无 PDF 文本层时，可使用实际 OCR/视觉读取；应记录 `partial`、页码和 OCR 不确定性，不将空解析当作有证据。

### 3. 构建 biological-mechanism-pathway/v1 JSON

`/app/work/model.json` 的完整结构见 [references/model-schema.md](references/model-schema.md)。先列原子清单，再布局：

- `entities[]`：稳定 `id`、材料中的 `label`、明确的 `kind`（gene、protein、receptor、complex、cell_type 等）与证据。同名基因和蛋白不得以名称自动合并；需要视觉区分时用来源支持的限定词或独立状态 ID。基因名斜体只在 `kind=gene` 时应用。
- `aliases[]`：旧名/缩写必须也能回到来源。无权威命名记录时不自造 HGNC、UniProt 等 ID，不凭记忆把同名分子视作同一种。
- `relations[]`：source、target、type、direction、标签和证据。激活箭头、抑制 T 端、结合无箭头、修饰/转运可区分。磷酸化/泛素化等写入 `mechanism` 与可见关系标签；未指明时保持通用 modification，并记录不确定性。
- `regions[]`：有证据的区室或膜以及本图 `order`。排序是材料/任务约束，不是普遍生物学定律。不得把胞外受体无端画入细胞核。
- `localizations[]`：一个实体 ID 对应一条实际定位。跨膜节点用 `placement=membrane`；迁移前后两种状态用不同 ID，禁止同一节点同时出现在两个区室。
- `groups[]`：仅用于材料表达的复合物/包含关系，不用于把通路节点围成装饰分组。发现图形包围了非成员时调整位置，不得用尽来源约束后仍宣称通过。

每条实体、关系、区室、定位、复合物和别名都需 `{source, locator, quote}`，`locator` 以 `#page=N` 或 `#line=N-M` 结束。引用字符串应在指定范围内按空白归一化后逐字找到；关系类型和方向仍需 Agent 的科学判断，逐字存在并不自动证明关系。

### 4. 校验科学映射并渲染分层 SVG

```bash
python /skills/weekly-skill/scripts/model_check.py /app/work/model.json \
  --index /app/work/source_index.json --out /app/work/model-check.json
python /skills/weekly-skill/scripts/make_schematic.py /app/work/model.json \
  --out /app/work/figure.svg --report /app/work/figure-layout.json
python /skills/weekly-skill/scripts/verify_svg.py /app/work/model.json \
  --svg /app/work/figure.svg --out /app/work/svg-check.json
```

`model_check` 失败时不得继续声称完成。`make_schematic` 创建独立 `regions`、`groups`、`relations`、`entities`、`legend` 图层，节点文字与边界分离，证据写入 SVG 属性。

有向环和双向关系用分离曲线，不能互相覆盖；膜区具有多个纵向 rank 时绘图失败，需要依据材料重新设计，不压缩成错误的跨膜位置。`verify_svg` 独立检查端点靠近语义源/靶、T 端/箭头样式、组包含、跨膜双线、区室外节点误包含、命名和证据完整性。它不能评价机制是否真实，仍需真实预览和科学复核。

### 5. 做任务要求的局部编辑，并保留来源

`edit_svg.py` 支持有证据的 `set_node_label`，以及 `set_fill`、`set_stroke`、`set_font_size`。每次修改必须有 `reason`；改名还需新 `evidence`，并输出更新后的模型。先将编辑操作记到现有模型/任务记录，只修改被授权目标。

```bash
python /skills/weekly-skill/scripts/edit_svg.py \
  --svg /app/work/figure.svg --model /app/work/model.json \
  --edits /app/work/edits.json --out /app/work/final.svg \
  --model-out /app/work/final-model.json --report /app/work/edit-report.json
```

关系方向、节点成员、区室、实体类型或证据不足的结构变化不能只改 SVG；应更新结构化模型并完整重绘、核对来源。局部编辑后，脚本检查未触碰的语义元素序列化前后相同。随后对更新模型再次执行步骤 4 的检查。若任务没有要求改名，不为制造编辑痕迹而改写科学标签。

### 6. 真实导出、实际看图并检查陈旧文件

```bash
python /skills/weekly-skill/scripts/export_svg.py \
  --svg /app/work/final.svg --model /app/work/final-model.json \
  --source-index /app/work/source_index.json --verification /app/work/final-svg-check.json \
  --out /app/output --png --pdf
```

输出包括编辑源副本、模型、索引、验证报告、`figure.pdf`、`figure_300dpi.png` 和 `export_report.json`。优先 CairoSVG；不可用时真实调用 LibreOffice 和 Poppler。检查文件签名、300 dpi pHYs、PDF 页数和可用时的嵌入字体。编辑器保存同名旧文件时，比较输入和输出时间，禁止把旧导出当作修改后的结果。

**必须用可用的图像/文档查看工具看实际 PDF 或 PNG**，读图例、T 端、箭头、长标签、跨膜、遮挡及裁切。自动报告通过不能替代此步；例如描边属性可能导致导出器丢失标签，需看真实图面才能发现。视觉不可用时保留该限制。每次重导出必须重新检查。

### 7. 完成原契约并验证可交付文件

```bash
python /skills/weekly-skill/scripts/finalize_result.py \
  --case /input/case.json --result /app/output/result.json \
  --model /app/work/final-model.json --source-index /app/work/source_index.json \
  --model-check /app/work/final-model-check.json \
  --verification /app/work/final-svg-check.json \
  --export-report /app/output/export_report.json \
  --editable-svg /app/work/final.svg --edit-report /app/work/edit-report.json
python /skills/weekly-skill/scripts/check_result.py \
  --case /input/case.json --result /app/output/result.json \
  --out /app/output/result-check.json
```

`content_map` 保留实体种类、别名、关系、方向、修饰机制、区室及证据。`compliance_checks` 指向真实报告。`exceptions` 包含环路由、未知方向、字体替代、OCR/导出等实际不确定性，不通过删除警告提高完整度。无真实文件、报告失败或原字段未填时为 `partial` 并写明原因。绝对输出路径与签名由检查器读取，不预先写假路径。

## 依赖和异常

核心标准库即可。PDF 解析需要 Poppler；导出优先 CairoSVG，回退需 LibreOffice+Poppler；`fc-match`、`pdffonts` 用于字体检查。根目录 `requirements.txt` 只声明首选可选渲染器，不能声称可选模块或外部命令已安装。

- 来源缺失、无文本层、引文不匹配：停止对应内容生成，标记 `partial` 或 OCR/人工核验，不补造。
- 名称歧义、同名基因/蛋白：独立 ID，保留原始表面形式及证据，待确认项明示。
- 关系未知：虚线加问号，不用普通激活箭头；结合默认非因果。
- 双重定位：拒绝；迁移使用材料支持的离散状态实体。
- 膜区多 rank、非成员被组框包围、交叉遮挡：失败或调整布局后回读。
- 字体或导出工具缺失：记录替代与后端，不把 SVG 改名伪装 PDF。
- 合法但命名空间前缀变化的 SVG：按 XML 而不是字面根标签读取；300 dpi 导出仍要求数值 size。

## 最小示例

`examples/minimal/` 含虚构的配体—膜受体—激酶/转录因子负反馈，并标明 synthetic。运行：

```bash
cd /skills/weekly-skill
python scripts/self_test.py
```

最小逐步调用见 [examples/minimal/README.md](examples/minimal/README.md)。该例只验证证据、跨膜、反馈、编辑和导出接口，不代表任何真实生物学结论、固定案例或评测分数。

## 参考资料

- [生物与证据模型](references/model-schema.md)
- [最终输出契约](references/output-contract.md)
- [维护、测试与资源复用](references/maintenance.md)
- [关系符号与配色](symbols/symbols.json)
