# Graphical abstract / evidence mapping Skill

面向固定真实材料生成单页科研图形摘要，输出四类叙事面板、科学图元/真实数据映射、分层 SVG、实际 PDF/PNG 和可复核报告。原图编辑任务优先保留来源与结构，不强套四面板模板。

**实际工作单为 `graphical_abstract`，不是学术 PPT。** 不自带正式案例答案、对照结果、平台成绩或预渲染答辩。`examples/minimal/` 中的文本、实体、类别和数值全部声明为合成测试接口。

## 工作模式

| 模式 | 主要输入 | 主要输出 |
|---|---|---|
| 图形摘要/关系模型 | 论文、图稿工作单、原始图及其来源 | question/method/result/conclusion 面板、实体关系、页级定位和 SVG |
| 源数据图表 | CSV/TSV/JSON/XLSX、绘图约束 | 每个 mark 的回行索引、数值坐标、范围/图例与 SVG |
| 来源保留编辑 | 原图、语义模型、明确编辑理由 | 局部更新 SVG/模型、未触及元素保留记录与双格式预览 |

## 直接运行合成测试

```bash
cd graphical-abstract-evidence
python scripts/self_test.py
```

最小组合命令与两种真实输出流程见 `examples/minimal/README.md`。正式安装后文件根为 `/skills/weekly-skill`，结果应始终在同一 `/app/output` 中初始化、导出和汇总。

## 资源

- `source_index.py`：文本/PDF 页行定位与实际 source hash；扫描材料如实报告。
- `model_check.py`/`make_schematic.py`/`verify_svg.py`：叙事—科学对象及其证据、关系、区域与位置验证。
- `source_data.py`/`chart_check.py`/`make_chart.py`/`verify_chart.py`：真实源表标记、数值反算、分类与系列、误差长度、颜色 bin、类别标签和边界检查。
- `edit_svg.py`/`edit_chart.py`：有依据局部文本/样式编辑和源、几何保留。
- `export_svg.py`： CairoSVG 或有记录的后备工具，300-dpi/真实页/字体检查及陈旧 PNG 防护。
- `init_result.py`/`finalize_result.py`/`check_result.py`：原契约、完整性与 partial 状态。
- `symbols/symbols.json`、`styles/journal.json`：可复用符号和期刊样式。修改配色或符号时同步验证器/图例，不只改颜色。

完整步骤、依赖、失败处理和限制以 `SKILL.md` 及 `references/` 为准。当前固定任务预算约 900 秒，先保存诚实部分结果，再增量完善并真实看图。

## 公开作品目录

`https://github.com/bohrium-manager/zzu-bohrium-relationship-schematic/tree/main/graphical-abstract-evidence`

采用公开仓库独立子目录，不改写前几作品。许可证见 `LICENSE`。