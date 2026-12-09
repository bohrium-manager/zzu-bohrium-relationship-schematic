# 输出契约与实际图稿记录

原 `/input/case.json` 的 `output_contract` 优先。先初始化 result，再在同一 `/app/output` 生成真实可编辑源和预览。

## 媒体与来源映射

典型 default 字段含义：

| 字段 | 实际记录 |
|---|---|
| editable_source | 当前 SVG、同版本 JSON、可用的 panel/entity/relation/legend 或 grid/axis/marks 图层；文字仍可编辑 |
| export_artifact(s) | 实际 PDF/PNG 路径、大小、hash、backend、页面/像素/DPI/字体检查 |
| rendered_preview | 已存在的真实 PNG，而非扩展名改写或空白占位 |
| content_map | panels 的角色/顺序/摘要/证据/ID 链接，以及 entities/relations/regions/groups |
| data_mapping | 图表字段/单位、类别/系列、逐个 mark 的 raw value/source_row/locator、值域与未绘制信息 |
| compliance_checks | 对应输入的 model/chart/SVG/edit/export 报告路径及真实 ok |
| sources | 所有实际材料路径、hash、读取状态、提取方式、已声明版本 |
| uncertainty/exceptions | 源缺、未判明含义、方向未知、未绘制行、字体/后端异常、未覆盖图形范围 |
| change_records | 本次生成和有理由局部编辑的实际记录 |

完整性和验真必须来自对应 final model、final SVG 和实际数据索引，而不是编辑前的模型或构造固定 `ok` 字段。

## 真实导出与预览

- `export_svg.py` 优先 CairoSVG。若不可用，记录 LibreOffice+Poppler 的实际 return code 和 PDF/PNG 路径。
- PNG 检查签名、像素宽高、pHYs 的 ppm 与 300dpi 换算；字体和页信息仅在实际工具返回时报告。
- SVG 新增内容更新后，PDF 要重建；如果 PNG 也需更新，绝不能仅因目标名存在而保留陈旧像素。
- 分别比对第二次生产的 PDF 文本/文件信息与 PNG hash。如果适用，不只是确认“程序运行没报错”。
- 图像检查是必要的前置工作：四面板叙事、尺寸、单位、图例、复杂箭头、文本范围必须通过实际 PNG/PDF 审阅。自动宽度估计不是字体嵌入或图像无遮挡的证明。

## complete/partial 判定

`complete` 需要原契约字段已有正确语义、依赖检查均通过、图形实际可用、没有空洞来源或未说明源行缺失。预览及可编辑源文件与 result 必须同目录，路径检查具有实际文件而不只检查是否填写。

`partial` 需要保留当前可用 SVG/PDF/PNG，清楚区分以下情况：

- 缺少真实源材料或图元证据；
- 数据列不明确、raw value 无效、无法判断统计/方向/条件；
- 字形、渲染器、字体或技术路线暂不可用；
- 输出字段仍缺、原始图重排无法复原、布局尚未解决；
- 真实源行未绘制且没有得到明确集合过滤与解释。

JSON 的标准“complete”不证明科学质量或基准成绩，由平台在固定原文与案例上另行评价。不能把合成 self-test 的记录当正式样本、白皮书或得分；多次重复的结构和哈希检查也只是开发证据。
