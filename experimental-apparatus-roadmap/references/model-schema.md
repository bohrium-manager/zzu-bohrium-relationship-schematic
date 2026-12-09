# experimental-apparatus-route/v1 模型

这一个是“部件—端口—步骤—流向”的中间表示，不是科学内容生成模型。最小完整实例见 `examples/minimal/model.json`。必需顶层字段 `case_id`、`title`、`sources`、`entities`、`relations`；视任务添加 `regions`、`localizations`、`groups`、`uncertainty`、`layout`。

## 来源和证据

```json
{"id":"S1","path":"paper.pdf","sha256":"实际文件 hash","version":null}
{"source":"S1","locator":"paper.pdf#page=4","quote":"原文中支持连接或部件的片段"}
```

文本用 `#line=N-M`，可有多个条件/证据。逐字按空白归一化核对引文存在范围。SHA-256 绑定读过的文件；不清楚版本时为 null，不能以合成型号或模板代替真实输入。

## 部件、数量和步骤

`entities[]` 的 `id` 是一致性主键；`label` 可含有来源中的型号、名称或限定说明；`kind` 选择 `tank`、`pump`、`reactor`、`valve`、`heat_exchanger`、`column`、`chamber`、`sensor`、`controller`、`instrument`、`separator`、`feed`、`waste`、`process_step`、`milestone`、`decision` 或其他材料中的明确类型。未涵盖可用 `other`，不能自动假设仪器结构。

同类多台设备用不同实体/端口 ID 表达，不能 label 相同就减少数量。`step` 是来源支持的正整数并逐个可见显示为 Step N；重复拒绝，缺号保留并说明，不按照布局排序自动重写。

颜色、线宽等需在图例或图注中定义；有数值则必须来自实际数据字段/单位定位。无来源表达量和压力/温度不能编入装饰性数据编码。

## 端口

每个设备的 `ports[]`：

```json
{"id":"out","label":"out","side":"east","offset":0.35,"direction":"out","evidence":[]}
```

- IDs 在单个设备内唯一；连接引用时必须已有。
- `side` 是绘图约定而非未经证明的物理接口朝向。`offset` 是 0<offset<1，防止默认放在角点或装备外面。
- `direction` 取 `in`、`out`、`bidirectional`、`signal`、`unknown`，为可选提示；原始资料不明时不要用强方向约束。
- 每个端口也要证据、可见名称，以及单独 SVG 坐标。把“还有一个出口”作为连接依据之前，必须材料确实存在。

实际装置图中无法从材料确认的简化端口元件必须标为 schematic 并说明边界；本模型不代替三维 CAD、法兰规格或安全安装图。

## 连接、流向与技术顺序

```json
{"id":"F1","source":"FT1","target":"P1","type":"transports","direction":"forward","source_port":"out","target_port":"in","medium":"liquid","label":"liquid feed","evidence":[]}
```

`transports` 与 `controls` 两端端口均必填，`medium` 必填。可为 `material`、`sample`、`gas`、`liquid`、`waste`、`recycle`、`energy`、`information`、材料中的适当名称或显式 unknown。`controls` 是虚线控制/信息箭头，不能与共用同颜色线型的物料管线混淆。类型还可用 `precedes`、`indirect`、`associated` 等，语义见符号表。

- 正向从有效 source 到 target；reverse 有效端点交换，`source_port/target_port` 也必须对应交换后的两端。
- 方向不知道时用 `unknown`，而不是画一条确定管线。双向有独立双向标记。
- 流程步骤的 `precedes` 不是装配管线，不要求物理端口；不得因为步骤 A 在 B 之前而推断 A 的出口直接接 B 的入口。
- 分流/合流需逐条建边；回流需有返回目标和回流证据，不用指向自己的含糊箭头替代。
- `route=outer_left/outer_right` 是排版绕线策略，不新增物料或设施，可经检查后避开装备。普通多层自由曲线无法完全自动检查，需真实预览。

回读包括 edge data 与 evidence、终点落在选定端口的圆点，以及任何直线是否与无关设备框相交。反向重排、端口交换或凭空补 connector 应直接失败。

## 阶段、区域和里程碑

`regions` 可定义 `stage` 或 `zone`，以 `order` 控制本图排布，并有来源证据。`localizations` 指定实体属于哪个区/阶段，不代表实际物理装置平面位置。对应关系同样要证据。`groups` 只用于来源已有的组件包含，不用于装饰性圈选；成员 ID 必须存在，非成员被框住是不合格。

阶段顺序、主序列和并行支路不强制使用同一 rank，重要是按正文逐条对照编号、条件和依赖。实际输入若没给阶段或区域，可保持缺省和未定位区，不能以常见实验装置外观补成分。

## 布局限制

`layout.node_gap` 与 `layout.rank_gap` 为像素值；组件多行宽时画布自动扩展。端口标签按方向错位减少线路交叉，但具体复杂图必须像素检查。任意立体设备、复杂遮挡控制、任意自由连线步骤和多页工业 CAD 是自动模型之外的限制，不能轻率保证正确复绘。