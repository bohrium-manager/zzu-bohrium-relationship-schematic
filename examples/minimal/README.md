# 最小调用示例：合成信号关系

> **示例声明**：以下实体、关系和文本全部为合成接口示例，不是科研结论、正式案例答案、对照结果、测试成绩或真实平台运行日志。

## 输入

- `case.json`：示例标识和输出契约。
- `task.md`：示意图要求。
- `source.txt`：五行合成材料。
- `model.json`：根据合成材料手写的语义模型；每条引文可回查指定行。

## 调用

从 Skill 根目录运行：

```bash
DEMO=/tmp/evidence-schematic-demo
mkdir -p "$DEMO"
python scripts/init_result.py --case examples/minimal/case.json --output "$DEMO/output"
python scripts/source_index.py --input examples/minimal/source.txt --out "$DEMO/source_index.json"
python scripts/model_check.py examples/minimal/model.json --index "$DEMO/source_index.json" --out "$DEMO/model_check.json"
python scripts/make_schematic.py examples/minimal/model.json --out "$DEMO/figure.svg" --report "$DEMO/layout.json"
python scripts/verify_svg.py examples/minimal/model.json --svg "$DEMO/figure.svg" --out "$DEMO/verification.json"
python scripts/export_svg.py --svg "$DEMO/figure.svg" --model examples/minimal/model.json --source-index "$DEMO/source_index.json" --verification "$DEMO/verification.json" --out "$DEMO/output" --name figure --png --pdf
```

导出后，以实际报告汇总标准字段；Agent 仍需处理任何未映射的原契约字段，再执行结果检查：

```bash
python scripts/finalize_result.py --case examples/minimal/case.json --result "$DEMO/output/result.json" --model "$DEMO/output/model.json" --source-index "$DEMO/output/source_index.json" --model-check "$DEMO/model_check.json" --verification "$DEMO/output/verification.json" --export-report "$DEMO/output/export_report.json" --editable-svg "$DEMO/output/figure.svg"
python scripts/check_result.py --case examples/minimal/case.json --result "$DEMO/output/result.json"
```

`init_result.py` 只生成 `running` 保底结果；必须依据真实生成文件填写路径、导出状态、来源、不确定性和修改记录后，才能使用 `complete`。

## 示意输出树

```text
output/                         # 示例路径，不是随 Skill 提交的正式输出
├── result.json                 # 含 case_id、原契约字段和真实状态
├── figure.svg                  # 分层可编辑源文件
├── model.json                  # 实体—关系—证据模型
├── figure_300dpi.png           # 实际渲染预览；带 300-dpi 元数据
├── figure.pdf                  # 实际 PDF 导出件
├── source_index.json           # 实际来源哈希和行定位
├── model_check.json            # 模型与证据检查结果
├── verification.json           # SVG 语义和几何回读结果
└── export_report.json          # 实际后端、文件检查与失败记录
```

结果为 `partial` 也是合法接口结果。例如无 PDF 后端时，应保留 SVG 和 PNG（若真实生成），将 PDF 对应字段或条目设为 `null` 并写明原因，而不是伪造 PDF。
