# result.json 与输出契约

始终以 `/input/case.json` 的 `output_contract` 为准。本说明只提供默认结构和语义映射，不覆盖具体案例字段。

## 默认结构

当 `output_contract` 缺失时，`init_result.py` 创建：

- `case_id`
- `editable_source`：SVG、模型及可编辑性说明；建议 `{svg, model, format, layers, text_editable}`
- `exported_artifacts`：真实导出件及检查；列表项建议 `{path, format, width_px, height_px, dpi, backend, checks}`
- `rendered_preview`：实际 PNG 路径；未生成则为 `null`
- `entity_relation_table`：模型路径及实体、关系、组计数
- `verification_report`：模型、SVG、导出报告路径及通过状态
- `sources`：实际输入来源、版本、SHA-256、解析状态
- `uncertainty`：具体不确定性列表
- `change_records`：实际生成/编辑/导出记录，包含时间、操作、输入、输出、结果
- `status`：`running`、`complete`、`partial` 或 `failed_input`
- `null_reasons`：所有未产出字段的具体原因

## 保留原契约

若 `output_contract` 为字典，逐键镜像；若为列表，逐项使用字符串或对象的 `name`。已有字段不得改名、删除或以自定义字段替代。脚本会额外保留 `case_id`、`status`、`sources`、`uncertainty`、`change_records` 和 `null_reasons`，用于本题通用交付要求。

将契约字段映射到实际产物，而不是复制本说明里的示例值。例如字段名为 `source_files` 时填写真实源文件列表；字段名为 `figure` 时填写主图路径。语义无法确定的字段保留原值 `null` 并解释，不猜测评分器含义。

## 路径与状态

结果中的路径使用 `/app/output/...` 绝对路径，文件必须存在。`complete` 要求：可编辑 SVG、模型、实际 PNG 预览、来源、验证报告均存在；模型/SVG/结果检查没有 error；PDF 若被案例明确要求则也必须存在。被裁剪、伪造或只有扩展名变化的文件不得标为完成。

`partial` 必须说明缺失能力和受限范围。`failed_input` 只用于输入本身无法读取，不用于导出失败或科学证据不足。

## 修改记录

每条记录只写实际发生的操作：

```json
{
  "timestamp_utc": "2026-01-01T00:00:00Z",
  "operation": "render_and_export",
  "inputs": ["/app/work/model.json"],
  "outputs": ["/app/output/figure.svg"],
  "status": "success",
  "details": "由本次模型生成；实际后端见 export_report.json"
}
```

时间来自实际运行，命令失败时记录失败与错误摘要。不得预写未来步骤为成功。
