# graphical-abstract/v1 与图表模型

此模块定义需要 Agent 根据当前论文生成的结构，不保存固定案例答案。示例 `examples/minimal/` 是虚构接口。

## 来源绑定

示意模型顶层 `sources[]` 为 `{id, path, sha256, version}`，所有实体、关系、分组、区域和面板都要有：

```json
{"source":"S1","locator":"paper.pdf#page=3","quote":"原文对应内容"}
```

文本来源可用 `#line=N-M`。数值表另有源行定位与唯一源 hash。引文在给出的页或行范围内做空白归一化逐字存在性检查，但科学含义、结构和结论是否得到支持仍由 Agent 阅读原论文判断。

## 叙事面板

```json
{"id":"R","order":3,"role":"result","summary":"实际条件下的主要结果","entity_ids":["ENT"],"relation_ids":[],"chart_ids":["C1"],"evidence":[]}
```

四角色 `question/method/result/conclusion` 必须各只出现一次，按 1–4 从左到右阅读。summary 是可以简述、但不能与结论条件和原文不一致的科学陈述；不是来自输入标签的自由扩写。长叙述如果会被截断则生成失败，需要保留条件地简化或转入备注/异常。

- `entity_ids` 对应科研图实体，双侧覆盖核查提醒未解释的核心细节。
- `relation_ids` 对应因果/结合/过程等关系。
- `chart_ids` 对应当前模型声明并另行验证的数据图。没有实际图时不要只填一个编号冒充数值证明。
- role 背景色是阅读角色，不是效应量、治疗方法或统计显著性的编码。相同事实不要无意间通过颜色改变解释。

若入图任务是忠实重绘/修改原图而不是重新组织图形摘要，可以不使用 panels。若 workorder 明确要求研究问题—方法—结果—结论的单页表达，缺少任一项时必须保留可验证的 partial 或撰写有证据的内容。

## 图源与关系

实体包括 `id`、`label`、`kind`、`evidence`、可选布局和样式。可使用 `gene/protein/protein_family/complex/receptor/ion/small_molecule/cell_type/organism/material/device/sample` 等，或 `other` 加来源原文说明，不能凭文件名把物种和分子当成已知。别名及 molecular state 如有都保留自己的证据和 ID。

关系包含 `source`、`target`、`type`、`direction`、`label`、证据。类型有 activates/inhibits/binds/modifies/transport/precedes/indirect/associated/controls；明确知道双向和无向才能使用相应方向，不知则 `unknown`。作用位置、膜关系或群组包含都需独立证据。跨膜图必须有两条边界和单位正确的元素跨越，不能把简单邻居当复合物。

有同图元/端口的接口布局时可写 source_port/target_port 与 medium；判断缺失时记录 partial 且不自动补管口。与当前任务无关的装配元素不需要加入图形摘要。

图 SVG 将 panel/region/group/relation/entity/legend 分层，文本为 editable `<text>`，属性包括 panel evidence、关系 ID、方向/端点及节点 label。禁止整幅图嵌入 PNG。

## 图形约定与边界

绘制同一 rank、方向回路和多段反向边；严格比较有效方向上的真实边框，不是只读 XML 属性。曲面互反关系、未知方向、未定位实体需真实预览。任意三维原图、复杂自由曲线和多层技术 CAD 不是当前自动验证的可完成领域。

模型引用 source_relation_table 时须当同一版本；仅局部修改 label/颜色等则更新模型和 SVG，不改变未触及 XML。科学拓扑、数据、度和空间重排必须重建模型并重绘。

## graphical-abstract-chart/v1 数据图

```json
{
  "schema_version":"graphical-abstract-chart/v1",
  "case_id":"实际案例标识",
  "title":"实际标题",
  "chart_type":"bar|grouped_bar|line|scatter|heatmap",
  "source":{"path":"data.csv","sha256":"真实 SHA-256"},
  "encoding":{
    "x":{"field":"group","type":"category","categories":[]},
    "y":{"field":"estimate","unit":"文中单位","label":"Measure (unit)"},
    "series":{"field":"arm","order":[]},
    "error":{"field":"se","meaning":"文中明确的误差定义"}
  },
  "filters":[{"field":"set_id","op":"eq","value":"实际集合"}]
}
```

heat map 需 `x/y/value`，row/col 类别顺序与数据颜色 bin 一致。bar/grouped_bar 要求类别—系列唯一且不自动聚合。y 基线默认包含零，非零截断必须显式 domain 并实际标注。不能让 domain 裁掉任何源值。

`error.field` 只绑定实际原始列，绝对误差值大于/等于零，长度按当前坐标变换；不得自动从星号推 CI 或自动生成误差。缺失值不能补 0。`filters` 可以是 eq/in/not_empty，其它操作不应悄然忽略。

### 类别、图例与版面

分类名不直接写进短柱。长名称在轴下使用全部信息的多行标签，在必要时有限增加画布宽度但不越过 2400 px。无法保证可读时以明确错误终止，而不是截字。

含真实 error 语义时即使没有系列图例，也为说明保留右侧区域。图例、注释、x/y 轴标题均保留 source-units，并做边界估计。数值 raw value 与 source_row 同时存在 SVG attrs 和 `mapping`，双向覆盖缺失直接失败。
