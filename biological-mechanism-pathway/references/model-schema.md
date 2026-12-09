# biological-mechanism-pathway/v1 模型

模型是生成图稿前的原子清单；其 hash、locator、科学类型和布局各有作用。参考 `examples/minimal/model.json`。顶层必需 `case_id`、`title`、`sources`、`entities`、`relations`，可选 `groups`、`regions`、`localizations`、`uncertainty`、`layout`。

## 来源和证据

```json
{"id":"S1","path":"paper.pdf","sha256":"实际文件哈希","version":null}
```

`path` 对应 `source_index.py` 索引返回的逻辑路径。`version` 仅采用真实材料或权威记录给出的版本；未知可为 null。`sources` 可以包含论文、补充数据或实际下载的命名记录。

```json
{"source":"S1","locator":"paper.pdf#page=3","quote":"实际页内逐字文本"}
```

文本文件用 `#line=N-M`。证据列表允许多个条件，如细胞类型、剂量和时间。空格/换行归一化后核对引文；页码属于实际 PDF 而不是网页印刷页的猜测。Locator 和 quote 只能证明文字存在于某处，关系方向及实体消歧仍需语义判断。

## 生物实体与命名

```json
{"id":"EGFR_gene","label":"EGFR gene","kind":"gene","aliases":[],"evidence":[]}
```

- `kind` 枚举：`gene`、`protein`、`protein_family`、`complex`、`cell_type`、`small_molecule`、`ion`、`receptor`、`process`、`other`。
- 同名基因与蛋白使用不同 ID，不可自动合并；有视觉冲突时在来源支持下增补“gene/protein”等限定。
- `gene` 的可见名字用斜体，其他类型默认正体；物种前缀、上下标会作为标签的一部分来自材料，不凭规则大写。
- `aliases` 每项含 `name` 和 `evidence`。只有材料或真实权威命名记录支持时才归一旧名。
- `style.fill/stroke/font_size` 与简写 `color` 是视觉编码。若颜色代表数值或状态，应在图例/图注中用真实字段、单位和数据 locator 解释；没有来源数据就不要假装热图或显著性。

## 相互作用语义

`relations[]` 每项：

```json
{"id":"R1","source":"A","target":"B","type":"modifies","direction":"forward","label":"phosphorylates","mechanism":"phosphorylation","evidence":[]}
```

| type | 可见约定 | 不能由此推断的内容 |
|---|---|---|
| activates | 实线箭头 | 结合、直接作用、显著性 |
| inhibits | 实线 T 端 | 蛋白降解或完全无活性 |
| binds | 无箭头；一般 undirected | 激活方向 |
| modifies | 箭头；另写 mechanism 与标签 | 未指明的修饰残基或类型 |
| transports | 虚线箭头 | 未声明的细胞定位 |
| precedes | 时序箭头 | 直接调控 |
| indirect | 虚线箭头 | 无介质的直接结合 |
| associated | 点线无箭头 | 因果 |

`forward` 箭头从 source 到 target；`reverse` 改变有效方向但保留原字段；`bidirectional` 双端；`unknown` 用虚线问号并报告；修饰类型未确证时保持 generic，不能仅因“phosphorylation”一词出现就更换实体或方向。

同一对节点的多条关系用分离曲线，不能用一条重叠线代替激活和负反馈。自环允许但必须实际看图。

## 区室、膜和迁移

```json
{"id":"cytosol","label":"Cytosol","kind":"compartment","order":3,"evidence":[]}
{"entity":"K","region":"cytosol","placement":"inside","evidence":[]}
{"id":"pm","label":"Plasma membrane","kind":"membrane","order":2,"evidence":[]}
{"entity":"R","region":"pm","placement":"membrane","evidence":[]}
```

- `order` 只描述本图来源/任务规定的布局，不提供生物学默认顺序；重复 order 拒绝。
- 一个 SVG 实体最多一个定位；同一物在细胞质和细胞核的先/后状态使用独立 ID 与各自证据，再用 transports 边连接。
- compartment 的实体框必须完全在区域框内；未声明定位的节点不应被区域误包含。
- membrane 含一对横向膜线，跨膜实体框必须跨越两条线；膜区只允许一个纵向 rank，多个 rank 生成失败。
- 不自动补绘细胞、核膜或跨膜拓扑；材料没有定位时可以保留未定位区和不确定性。

## 复合物与布局

`groups[]` 的 `members` 必须均有依据且 ID 存在。每个实体当前只属于一个 containment group；嵌套、重叠或任意“装饰性圈选”应拒绝。独立回读会同时检查成员全部被包含、非成员不被完整误包围。

`layout.node_gap`、`layout.rank_gap` 是像素间距。宽度自动扩展以避免一行节点重叠。复杂分支允许人工调整后重新运行 `verify_svg.py` 和实际预览，而非以自动布局完成推断科学拓扑。超出当前能力的任意全细胞形态、动态动画或任意嵌套复合物应记录限制。