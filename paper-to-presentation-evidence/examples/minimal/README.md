# 合成最小接口示例

这是一组软件接口测试输入，**不是研究论文例子、主办方固定案例或正式答案**。

- `case.json`：合成的软件测试工作单及示意输出字段；实际运行时以真实案例契约优先。
- `sources.txt`：专门编写的测试语句，不包含科研结论。
- `measurements.csv`：1.0/2.0、0.1/0.2 等界面测试值，`synthetic units` 不代表真实测量、剂量、效应或统计显著性。
- `chart_request.json`：从实际 CSV 选择与绑定测试值的请求。
- `evidence.json`：需要被真实源 Quote/位置/页码替换的引用请求示例。
- `model.template.json`：六页组合演示的结构示意，含必须由新文件替换的哈希占位符，不能直接作为正式案例答案。
- `requirements.txt`：仅为生成合成测试 PDF 的额外依赖。

测试生成器会在独立工作目录创建合成 PPTX 模板、一页 PDF 和一个 XLSX。工作簿 `InterfaceOnly` 的表头在物理行 2，测试值位于 B3/B4，误差幅值位于 C3/C4；B6 的 SUM 公式故意没有缓存，用来确认工具不会自行求值。

运行：

```bash
python3 /skills/weekly-skill/scripts/self_test.py \
  --examples /skills/weekly-skill/examples/minimal \
  --work /app/work/synthetic-check \
  --report /app/work/synthetic-check/report.json
```

示意输出包括实际可编辑的六页合成 PPTX、一页 XLSX 原生图、一份定点修改后的 PPTX、页级证据映射、讲稿、原生检查与真实 PDF/PNG。它们只证明合成接口行为，输出路径以报告返回的随机测试目录为准。所有运行生成的 PPTX/PDF/PNG/XLSX 都不在公共 Skill 资源中。
