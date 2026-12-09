# 图表 result.json 契约

以实际 `/input/case.json` 的 `output_contract` 为准。若缺失，默认字段为 `case_id`、`editable_source`、`exported_artifacts`、`rendered_preview`、`data_mapping`、`verification_report`、`sources`、`uncertainty`、`change_records`、`status` 和 `null_reasons`。

- `editable_source`：SVG 与图表规格路径、图层和文字可编辑性。
- `exported_artifacts`：真实导出报告中的路径、格式、像素、dpi、后端、SHA-256 和检查。
- `rendered_preview`：本次渲染 PNG；未生成为 `null`。
- `data_mapping`：源文件哈希、字段映射、每个图元的源行/字段/原始值/解析值、未绘制行。
- `verification_report`：画前校验、SVG 回读、导出和可选编辑报告及真实布尔状态。
- `sources`：实际文件、版本、状态、表头与行数。
- `uncertainty`：具体的解析、误差含义、字体、导出和科学解释限制。
- `change_records`：实际发生的初始化、生成、编辑、导出与结果汇总记录。

若原契约为字典，逐键保留；若为列表，使用字符串项或对象项的 `name`。自定义字段必须按真实语义填写，无法可靠映射时保留 `null` 并在 `null_reasons` 说明，不能猜测字段含义。

最终路径使用实际绝对路径且文件必须存在。SVG 需保留文本和图元，PNG/PDF 验证签字。`complete` 要求数据映射和回读无 error、所有已选有效源行均被处理或明确无遗漏、真实 PNG 存在且原契约未解决字段为空。`partial` 说明未绘制行、后端失败或不支持图型；`failed_input` 只用于输入无法读取。
