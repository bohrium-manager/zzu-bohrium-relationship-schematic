# source-value-chart/v1 规格

规格只声明数据引用、视觉映射和任务明确的标签，不保存另一份待绘数值答案。

## 顶层

```json
{
  "schema_version": "source-value-chart/v1",
  "case_id": "synthetic-minimal",
  "title": "Synthetic response",
  "chart_type": "grouped_bar",
  "source": {"path": "data.csv", "sha256": "actual-index-hash", "version": null},
  "filters": [],
  "encoding": {},
  "canvas": {"width": 1000, "height": 700},
  "style": {},
  "uncertainty": []
}
```

支持 `bar`、`grouped_bar`、`line`、`scatter`、`heatmap`。画布宽 600–2400、高 450–2000。当前单面板。

## encoding

x/y 均为对象：`field` 必填；`label`、`unit`、`type`、`domain`、`categories` 按图型使用。

- 柱图：x `type: category`，y 为数值字段；y 域默认包含 0。
- 折线/散点：x 可为 `number`（默认）或 `category`，y 为数值字段。数据顺序默认为源行顺序，不自动排序。
- 热图：x/y 为类别字段，`value.field` 为数值字段。值域决定离散色阶。

`domain` 使用 `[min,max]`，必须与任务一致并覆盖实际源值及误差端点。类别顺序由 `categories` 明确给出；缺省为源行首次出现顺序。顺序列表遗漏已选类别会报错。

可选系列：

```json
"series": {"field": "Genotype", "label": "Genotype", "order": ["WT", "KO"]}
```

可选误差：

```json
"error": {"field": "SEM_percent", "meaning": "SEM (provided in source; not recomputed)"}
```

误差字段必须含非负有限值。空误差值保留点但省略误差线并警告；负值报错。`meaning` 只能来自材料；缺失时标记不确定性。

热图另需：

```json
"value": {"field": "Response_percent", "label": "Response (%)", "unit": "%", "domain": [0, 30]}
```

## filters

只支持显式、可复核筛选：

```json
[
  {"field": "Batch", "op": "eq", "value": "B1"},
  {"field": "Group", "op": "in", "value": ["WT", "KO"]},
  {"field": "Response", "op": "not_empty"}
]
```

不支持隐含排序、聚合或任意表达式。类别与系列区分大小写，比较时仅归一化空白。

## style

`series_colors` 以真实系列字符串为键，值为十六进制颜色。其他可覆盖 `font_family`、`font_size`、`line_width`、`marker_radius`、`bar_opacity`。配色不能改变分类数量或隐藏系列。

## 安全局部编辑操作

`edits.json` 使用 `{"operations":[...]}`，每项必须有 `id`、`op`、`value`（系列颜色除外）和 `reason`。

- `set_series_color`：另给 `series`；只能修改现有系列颜色。
- `set_title`：修改规格标题与 SVG 标题。
- `set_axis_label`：另给 `axis: x|y`，同步规格和可见轴标签。
- `set_font_family`、`set_font_size`：同步样式与 SVG 文本；字体检查仍按实际环境执行。

任何源值、行筛选、字段、数值域、系列集合或数据类型变化都必须重建图。编辑检查只证明几何和源值未被局部样式操作改变，不替代重新验证与视觉预览。
