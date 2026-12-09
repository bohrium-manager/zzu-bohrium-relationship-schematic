# 装置/技术路线的输出契约

实际 `/input/case.json` 中 `output_contract` 是字段事实来源；`init_result.py` 先保留所有键。默认接口：

| 字段 | 应有真实内容 |
|---|---|
| case_id | 任务、IR 和最终 SVG 一致标识 |
| status | running / complete / partial |
| editable_source | SVG 与已更新模型，容器/步骤/关系/端口/图例独立可编辑 |
| export_artifact | 真正 PDF/PNG 的路径、大小、hash、尺寸、DPI、后端和检查结果 |
| content_map | 设备 kind/step，端口位置/证据，连接的 source_port/target_port、medium 和 route |
| compliance_checks | 实际模型、SVG、编辑、导出检查报告及 ok 状态 |
| exceptions | 未知接口/介质、回流/侧线路由、字体替代或实际失败信息 |

这并非替代原契约；未知字段继续保留，并说明尚未映射或实际填写的值。

## 目录与交付规则

典型最终目录：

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

文件真实命名随执行输入/导出记录确定。结果 JSON 所在目录必须是最终可编辑源、预览和导出件的同一 `/app/output`，不然 `check_result.py` 会拒绝完整状态。模型与 SVG 必须是最终编辑后同一版本，不是编辑前缓存。

SVG 不是整图位图，node 的图形与文字分开，端口和连线带 data attributes。PNG 是真实像素渲染且 pHYs 接近 300 dpi；PDF 检查实际页数、尺寸与可用时字体嵌入。回退工具输出的实际 backend 必须保留。

## 陈旧产物检查

局部修改后若导出到新 SVG，不能只覆盖 PDF：

1. 由 SVG 与目标 mtime 判别本轮是否需重建 PDF/PNG。
2. 回退路径每次从当前 SVG 转 PDF，再从该 PDF 生成 PNG。
3. 本轮要求重建 PNG 时，将新 `pdftoppm` 文件复制到最终路径，而不是因为同名 PNG 已存在就跳过。
4. 验证历史报告或开发证据明确记录 PDF 文本和 PNG hash 是否同步变化；正式文件不要给旧图编号来冒充刷新。

## complete 与 partial

`complete` 需要原字段有真实值、源模型/SVG 检查通过、源保留编辑通过、目标导出实际存在合规、PNG 预览和图片检查实际完成。其余保留 partial，并为未生成、判断未知与工具失败分别给原因。

`exceptions` 不删除回流/未知道路或转换器 fallback 警告。`null_reasons` 说明每个缺失字段，而不编造更宽松的完成词。未渲染预览、中文方框、方向不明、连接穿越、端口证源不足都不能用完整层次图形掩盖。