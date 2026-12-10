# 最小合成生成示例

本例只使用合成来源、合成模板和合成数据，执行真实源代码和生产接口；它不是主办方案例、正式答案、比较实验或平台得分。

## 前置条件

在主 Skill 根目录准备 `requirements.txt` 中的依赖、LibreOffice、Poppler 和字体工具。生成合成 PDF/图时使用 `dev-requirements.txt`，其中的 Matplotlib 仅用于开发夹具，不是读取真实图表数值的工具。

## 运行

```bash
bash examples/minimal-compose/run.sh /app/work/synthetic-example python3
```

首参数必须是新的独立根目录，第二个参数可选，指向已安装所需库的 Python。不要使用真实 `/input`、已接受版本目录、公开 Skill 目录或不可覆盖的已有材料目录。脚本将运行材料写入该独立根目录，并将实际只读输入放在其 `input/` 子目录。

依赖重试并不自动删除上次运行，失败目录保留用于定位；重试必须选择新的目录。

## 实际执行的环节

1. 生成合成来源 PDF、CSV 和模板，创建独立案件/任务/工作单/材料清单接口。
2. 显式允许 `sources.txt`、PDF 和 `measurements.csv` 进入科研来源索引，模板及工作单不作为科研证据。
3. 审计真实模板、占位符和主题字体，建立模板版本基线。
4. 从 PDF 裁剪原图。裁剪保留位图，使用 `[0.035,0.17,0.93,0.56]` 的页面归一化框及 160 dpi，并要求 PDF 原始文本中唯一的连续图注
   `Figure 1. Synthetic interface illustration, not a research result.`
   完整落在裁剪范围内。这是 PDF 文字框内嵌包络检查，不是 OCR、科研含义验证或最终可读性证书。
5. 将 CSV 数值和明确测试误差幅度传到原生 PowerPoint 图表及工作簿，不把像素图重绘为“来源数据”。数值 `1.0`、`2.0` 和误差幅度仅为接口测试值。
6. 解析证据，生成真实六页 PPTX、原生备注和内容映射，建立版本记录。
7. 调用 LibreOffice 和 Poppler 生成实际 PDF 与六张 PNG，回读文本、字体和原生图表值，绑定当前模型/PPTX 哈希。
8. 按原 `output_contract` 建立计划和中间结果，保留页面证据、来源、备注、版本和当前预览的绑定。

每一次外调命令的 argv、退出码、日志路径均写入 `<root>/logs/commands.jsonl`，最终汇总在 `<root>/report.json`。十八步命令全部成功并不自动意味着视觉复核或最终交付已通过；实现的完整技术检查还会在报告中单独计数。

## 为什么结果是 partial

脚本故意不提供视觉复核 JSON，因此 `workflow_result` 保持 `partial`，并不执行 `finalize_delivery.py`。Agent 必须实际查看六张 PNG，再为每张图记录路径、哈希、页号、具体观察和 `issues` 数组。生成另一份 PPTX 后，旧预览及旧观察不能代替当前版本的复核。

模板审计如果报告字体替换，例如当前环境的 Calibri→Carlito，即使 PDF 报告字体已嵌入，也会通过 `--template`/`--template-audit` 作为独立限制保留。空问题列表只说明观察记录未列出未解决视觉问题，不会消除模板字体限制。完成复核且有已知限制时，可以交付明确说明的部分结果；不可以把字体嵌入或工具返回码升级为完整模板保真结论。

## 合成输入文件

- `case.json`、`task.md`、`material.json`：接口和原合同夹具。
- `artifacts/slide-workorder.json`：工作单接口，不作科研依据。
- `sources.txt`、`measurements.csv`：明确审阅的合成来源。
- `chart_request.json`、`model.template.json`、`evidence.json`：原生图表、页面模型与定位请求接口。
- `prepare_model.py`、`compose_plan.py`：将经过校验的实际文件哈希和裁剪记录绑定到当前模型/计划的开发夹具。

相关定义与生产调用规则见 `references/runtime-and-evidence.md`、`references/rendering-and-delivery.md` 和 `references/failure-handling.md`（相对于 Skill 根目录）。
