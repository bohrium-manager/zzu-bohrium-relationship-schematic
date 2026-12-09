# 证据化关系模型规范

模型是科学语义与绘图层之间的唯一事实来源。ID 使用 `[A-Za-z][A-Za-z0-9_-]*`，不得使用文件路径作为科学 ID。

## 顶层结构

```json
{
  "schema_version": "evidence-schematic/v1",
  "case_id": "synthetic-minimal",
  "title": "图中标题",
  "canvas": {"width": 1200, "height": 760, "orientation": "vertical", "font_family": "Arial, Noto Sans, sans-serif"},
  "entities": [],
  "relations": [],
  "groups": [],
  "sources": [],
  "uncertainty": []
}
```

`canvas.width` 为 800–2400，`height` 为 500–2400。渲染器可按内容增加高度并在布局报告记录，不裁切节点。

## sources

```json
{
  "id": "paper1",
  "path": "paper.pdf",
  "version": "材料明确给出的版本或 DOI；未知则为 null",
  "sha256": "source_index.json 中的实际哈希"
}
```

路径应能对应 `source_index.json` 中的 `path` 或原始输入路径。版本未知时必须为 `null`，不能凭经验填写。

## evidence

```json
{
  "source": "paper1",
  "locator": "paper.pdf#page=3",
  "quote": "该页提取文本中的连续原句",
  "note": "可选，说明换行合并或 OCR"
}
```

文本定位采用 `relative/path.txt#line=4-7`，PDF 采用 `relative/path.pdf#page=3`。`quote` 会被空白归一化后在限定页/行范围查回。引号只表示字符串，不要求原文有引号。

## entities

```json
{
  "id": "kinase_a",
  "label": "Kinase A",
  "kind": "enzyme",
  "evidence": [{"source": "paper1", "locator": "paper.pdf#page=3", "quote": "Kinase A phosphorylates protein B."}]
}
```

`label` 保留源文印刷形式；`kind` 只是视觉类别，不得添加源文没有的属性。每个实体至少一条证据。

## relations

```json
{
  "id": "r1",
  "source": "kinase_a",
  "target": "protein_b",
  "type": "modifies",
  "direction": "forward",
  "label": "phosphorylates",
  "evidence": [{"source": "paper1", "locator": "paper.pdf#page=3", "quote": "Kinase A phosphorylates protein B."}]
}
```

允许类型及默认视觉：

| type | 含义 | 默认标记 |
|---|---|---|
| activates | 激活/促进 | 实线、三角箭头 |
| inhibits | 抑制 | 实线、钝端杠 |
| binds | 结合 | 实线、无箭头 |
| modifies | 化学修饰 | 实线、三角箭头 |
| transports | 转运 | 实线、三角箭头 |
| precedes | 时序先后 | 实线、三角箭头 |
| indirect | 材料明确支持但中间步骤未解析 | 虚线、三角箭头 |
| associated | 关联而非因果 | 实线、无箭头 |

`forward` 为 `source → target`，`reverse` 为 `target → source`，`bidirectional` 双端标记，`undirected` 无方向，`unknown` 为虚线加问号且无方向性断言。选择 `reverse` 时仍需保留原文证据。

## groups

```json
{
  "id": "complex_ab",
  "label": "Complex AB",
  "members": ["protein_a", "protein_b"],
  "evidence": [{"source": "paper1", "locator": "paper.pdf#page=4", "quote": "Complex AB contains protein A and protein B."}]
}
```

组表示包含。当前验证器支持非嵌套组；一个实体最多属于一个组。重叠或嵌套需求应记录为限制并拆分画布，不得画成误导性的普通关系。

## uncertainty

每项使用 `{ "id": "u1", "kind": "unknown_direction", "message": "具体限制", "related_ids": ["r2"], "evidence": [] }`。不要以空泛免责声明代替可操作的不确定性说明。
