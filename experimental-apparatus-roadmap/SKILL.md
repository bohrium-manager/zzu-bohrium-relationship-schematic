---
name: experimental-apparatus-roadmap
description: Create or locally edit source-bound experimental apparatus, process-flow, and research-roadmap figures from actual papers, methods, parts lists, and figure workorders, with evidenced equipment ports, numbered steps, material/energy/information flow, recycle routes, layered SVG, and real PDF/PNG export. Do not use for academic slide decks or to infer unreported experimental connections or physical operating safety.
---

# Experimental apparatus and technical-route figures

把实际方法和装置材料转成可编辑、可回读的图。专注“部件—接口—步骤—流向”的结构化映射：每条物质/能量/信息连接落到有证据的端口，即使有端口的几何合适，也不允许线穿过无关设备。科学连接由实际材料和 Agent 判断，脚本不发明实验装配。

## 边界与触发

适用于装置清单、装配段落、工艺流程、研究阶段/里程碑和已有图的有依据局部修改。系统支持流程支路、回流、控制信息和分区阶段，不负责数值拟合、设备选型、实验安全评价或物理可行性证明。

不用于学术 PPT、无来源装饰装置图。技术路线中的纯步骤先后不应虚构物料接口。同一型号多个设备必须独立 ID（如 PUMP_A/PUMP_B），不能按 label 自动合并。若原题要求其他图种，先按任务确定目标，再使用本流程的适用部分。

## 正式评测运行顺序

### 1. 读实际工作单并尽早建立结果

- 本目录被安装为 `/skills/weekly-skill`，实际输入为 `/input/case.json`、`task.md`、案例中列出的 `artifacts/figure-workorder.json` 和论文/表格。不要按标签补写装置，PPT 不是本工作单的产物。
- 所有中间结果在 `/app/work`，最终输出在 `/app/output`。总预算约 900 秒；先留 partial，再完善。
- 立刻创建含原 contract 字段的 scaffold：

```bash
python /skills/weekly-skill/scripts/init_result.py \
  --case /input/case.json --output /app/output
```

默认接口包括 `case_id`、`status`、`editable_source`、`export_artifact`、`content_map`、`compliance_checks`、`exceptions`，并额外保留 sources、uncertainty、change_records、null_reasons。实际字段不同则以 case 为准。

### 2. 索引真实来源，不猜方法参数

```bash
python /skills/weekly-skill/scripts/source_index.py \
  --input /实际论文或方法目录 \
  --out /app/work/source_index.json
```

`--input` 可重复。PDF 由 `pdftotext -layout` 建立页/行 locator；文本逐行索引，所有资料同时记录 SHA-256。扫描 PDF 无文字层时需实际 OCR/视觉检查并注明局限；哈希变化必须重新构建模型，不沿用旧引文。

不要根据常识补设备尺寸、管径、流量、顺序和连接方式。任务未给出的参数空缺应是异常或限制，而非零值。

### 3. 建立 experimental-apparatus-route/v1 模型

完整结构见 [references/model-schema.md](references/model-schema.md)。

- `entities[]`：部件 `id`、原文 `label`、设备 `kind`、可选 `step`、可编辑颜色和证据。步骤是正整数、必须唯一；保留原文的步骤间隔，不按图面排序自行重号。
- `ports[]`：每个设备局部端口 ID、标签、`side=north/south/east/west`、0–1 内 `offset`、接口方向和证据。端口是图上布局与连接约束，不能用虚构端口替代元件的真实接口。同一设备进口、出口、控制口分别命名。
- `relations[]`：源/目标、关系类型、方向、证据和可见标签。`transports` 和 `controls` 必须显式 `source_port` 与 `target_port`，并给出 `medium`；reverse 时端口属于交换后的源/目标。
- `precedes`：用于纯步骤次序，不要求物理端口；并列、循环或终止条件仅在材料支持时绘制。
- `regions/localizations`：按资料定义 `stage` 或 `zone` 及设备的图面归属。它不是装置现实存在的证明。
- `route`：仅给实际选定的绕线策略 `outer_left/outer_right`，其作用是避免覆盖设备或文字，不能解释成额外管线。

任何实体、端口、阶段或连接需 `{source, locator, quote}`，locator 使用 `#page=N` 或 `#line=N-M`。引文位置正确不自动证明连接正确；语义和方向仍回到原文判断。

### 4. 验证、绘图和独立回读

```bash
python /skills/weekly-skill/scripts/model_check.py /app/work/model.json \
  --index /app/work/source_index.json --out /app/work/model-check.json
python /skills/weekly-skill/scripts/make_schematic.py /app/work/model.json \
  --out /app/work/figure.svg --report /app/work/figure-layout.json
python /skills/weekly-skill/scripts/verify_svg.py /app/work/model.json \
  --svg /app/work/figure.svg --out /app/work/svg-check.json
```

输出 SVG 分为 regions、groups、relations、entities、legend。设备文字、步骤编号、端口圆点与标签、连接曲线和图例均可单独编辑；端口证据及方向保存在 XML 属性中。

检查器从 SVG 重新读取，拒绝重复步骤、无证据端口、虚构连接端口、错位端口、接口脱离、反向几何、非端点设备穿越、数据/图例不一致和整幅图位图嵌入。曲线路由仍需像素检查，不能通过属性正确推定无遮挡。

有向回流不能覆盖正向线；需要时明确选择外侧绕行并看图。复杂自由曲线、立体剖视、任意 CAD 或非矩形元件不是当前自动验证范围，应说明并以实际证明代替错误保证。

### 5. 只做有依据的局部编辑

`edit_svg.py` 支持 `set_node_label`、`set_fill`、`set_stroke`、`set_font_size`。每项操作需要 `reason`，命名改变还必须给出新 `evidence`。步骤、端口、流向、接口位置、介质等结构变化必须修改模型并重绘验证，不能只挪 SVG 线条。

```bash
python /skills/weekly-skill/scripts/edit_svg.py \
  --svg /app/work/figure.svg --model /app/work/model.json \
  --edits /app/work/edits.json --out /app/work/final.svg \
  --model-out /app/work/final-model.json --report /app/work/edit-report.json
```

编辑脚本检查未触碰节点和关系的 XML 不变。编辑完成后重新执行 model_check 与 verify_svg，得到与 final-model/final.svg 对应的报告。

### 6. 真实导出、防止陈旧 PNG，并实际读图

```bash
python /skills/weekly-skill/scripts/export_svg.py \
  --svg /app/work/final.svg --model /app/work/final-model.json \
  --source-index /app/work/source_index.json --verification /app/work/final-svg-check.json \
  --out /app/output --png --pdf
```

此目录的初始化必须早于导出，最终 result 与实际文件同目录。输出 SVG/模型/索引/验证副本、PDF、PNG 和 export_report。优先 CairoSVG，缺少有真实记录的 LibreOffice+Poppler 后端。检查 300-dpi pHYs、文件签名、PDF 页数、可用时 pdffonts 的实际嵌入状态；不能伪造这些运行环境信息。

每次重导出注意两条陈旧路径：新 SVG 对应 PDF 已比较 mtime；本轮需要重建 PNG 时也必须将新生成的位图复制回最终路径。只报 PDF/PNG 各自的实际哈希和运行结果，不假设更新一个就等于更新另一个，必要时比较前后哈希。

**必须实际查看 PNG/PDF**，检查端口文字、图例、箭头端点、中文/公式字体、溢出和三次重复的视觉一致性。特别检查直线穿过无关部件、端口词与关系词重叠和回流卷回。只看自动报告不算预览。

### 7. 按原契约汇总并自审文件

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

`content_map` 包括每个设备 kind/step、端口及其证据、连接端口、介质、方向和 route。`compliance_checks` 仅记录真实报告，`exceptions` 保留回流、未知介质、字体和导出异常等限制。签名、文件缺失、原始字段空值或导出失败时标为 partial 并给原因，不删除警告来伪造完整。

## 依赖和失败处理

核心索引、模型、SVG 与契约使用 Python 标准库。输入 PDF 需要 Poppler。PNG/PDF 首选 CairoSVG，回退需 LibreOffice 和 Poppler。字体检查使用 fc-match/pdffonts，中文或特殊字体必须实际发现/替换并预览。

- 材料/参数缺失：标缺失，不补造；OCR 无法辨认则位置标 uncertain。
- 型号相同：保留独立实体 ID 和来源别名，不自动合并数量。
- 端口歧义/冲突：停止对应连接，报告接口不明，不拉一条“合理”管线。
- 介质/方向未知：使用 unknown 与异常记录，不以绿色实线掩盖。
- 重复步骤或步骤断号：重复为错误；断号保留原文并解释，不 silent reindex。
- 穿线、交叉、文本拥挤：失败后调整路由/间距，重新验证和看图。
- 字体、转换器、XML 前缀或输出目录问题：报告真错误；不得改扩展名冒充导出成功。
- 原步骤不适合物理端口：用 precedes 表示技术路线，不推导配件结构。

## 最小示例

`examples/minimal` 是明确虚构的供料—泵—反应器—废料—回流及控制接口，不是装置设计或操作指南。

```bash
cd /skills/weekly-skill
python scripts/self_test.py
```

逐步命令见 [examples/minimal/README.md](examples/minimal/README.md)。六项合成检查覆盖端口/步骤、引文/hash、重复步骤/缺端口、端口篡改、无关设备穿越、保留源编辑与 PDF 和 PNG 同步重导出；它们不是固定案例成绩。

## 参考资源

- [装置/步骤/端口模型](references/model-schema.md)
- [运行输出与契约](references/output-contract.md)
- [维护、测试与第三方使用](references/maintenance.md)
- [连接与流程符号](symbols/symbols.json)
