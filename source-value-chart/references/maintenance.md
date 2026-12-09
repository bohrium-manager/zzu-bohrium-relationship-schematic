# 版本与维护

- Skill：`source-value-chart`
- 规格：`source-value-chart/v1`
- 样式：`source-value-chart-style/v1`
- 初始版本：`0.1.0`
- 许可证：MIT

## 资源来源

`styles/journal.json` 为本作品定义的通用样式。最小示例的数据与文本完全合成，仅用于接口和防错回归，不构成科学结论、正式案例答案、对照或成绩。

核心实现复用通用、确定性的 JSON/CSV/SVG 处理方法，并按本题增加源表解析、图元映射和数值回读。图表规格协议发生不兼容变更时，应同时更新解析、生成、验证、编辑、示例和版本号。

## 发布检查

```bash
PYTHONDONTWRITEBYTECODE=1 python scripts/self_test.py
python scripts/source_data.py --check-env
```

自检只使用合成最小输入，不运行平台固定案例，也不产生平台成绩。公开版本不包含平台凭据、个人文件、正式案例数据或平台生成的正式输出。
