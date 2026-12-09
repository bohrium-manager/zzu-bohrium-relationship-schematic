# 生物通路的运行输出

实际 `/input/case.json` 的 `output_contract` 优先；脚手架不删除陌生字段。公开接口示例与题面说明支持下列默认字段，同时保留 sources/uncertainty/change_records/null_reasons。

| 字段 | 实际内容 |
|---|---|
| case_id | 与任务、模型和 SVG 根属性一致 |
| status | running / complete / partial |
| editable_source | SVG、模型路径；regions/groups/relations/entities/legend 图层和文本可编辑性 |
| export_artifact | 实际生成的 PDF/PNG 路径、hash、尺寸、DPI、后端和检查结果 |
| content_map | 实体 label/kind/aliases、关系 type/direction/mechanism、区室、定位、复合组、证据；以模型为完整事实来源 |
| compliance_checks | 模型、SVG、导出和编辑报告路径及真实 ok 状态 |
| exceptions | 模型/SVG/导出的实际警告与不确定性，包括未知方向、环反馈、OCR 或后端替代 |

## 完整交付目录示例

```text
/app/output/
  result.json
  result-check.json
  figure.svg
  final-model.json
  source_index.json
  final-svg-check.json
  figure.pdf
  figure_300dpi.png
  export_report.json
```

实际伴随文件名称由输入与复制工具决定，不得预先捏造。最终 SVG 不是整幅 PNG 的嵌入包装；其节点文字、矩形、分组、区域、边与图例分别有 XML 元素。模型和报告应与最终 SVG 而非编辑前版本对应。

## 完成与例外

`complete` 只在下列同时为真时使用：实际模型与 SVG 回读通过；编辑（若有）通过；目标导出实际存在且通过对应签名/DPI检查；PNG 预览存在；原契约字段有真实值。自动检查与实际看图各自是必要的，任一步未完成不能把图稿声明为已完整复核。

部分结果需以 `null_reasons` 和 `exceptions` 区分：
- **材料缺失**：某一原论文/文件无法读取，索引 error 状态及原因。
- **判断不确定**：方向、别名、定位或具体修饰未知，未用强结论图元替代。
- **工具失败**：后端命令、退出码、缺失产物；不可把空报告伪写成功。
- **几何问题**：遮挡、错误包含、跨膜失败、陈旧文件，须修正或 partial。

`check_result.py` 会检查实际文件签名和路径；而科学正确性、图中标签保留及像素可读性由 Agent 在原始证据和真实 PDF/PNG 上复核。