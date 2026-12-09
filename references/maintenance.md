# 版本、来源与维护

- Skill 名称：`evidence-schematic`
- 模型协议：`evidence-schematic/v1`
- 符号协议：`evidence-schematic-symbols/v1`
- 初始提交版本：`0.1.0`
- 实现语言：Python 3（核心仅标准库）
- 许可证：MIT，见 `LICENSE`

## 资源来源

`symbols/symbols.json` 为本作品定义的关系语义与配色，不来自平台正式案例。最小示例中的实体、关系和文本均为合成内容，仅说明接口，不构成科学主张或正式案例结果。

## 维护原则

模型或符号协议发生不兼容变化时更新协议版本，并同步修改解析、渲染、回读和最小示例。修改布局不改变科学模型；修改科学关系必须同时保留新证据、不确定性和修改记录。

发布前至少执行：

```bash
python scripts/model_check.py examples/minimal/model.json --index /path/to/generated/source_index.json
python scripts/make_schematic.py examples/minimal/model.json --out /tmp/figure.svg --report /tmp/layout.json
python scripts/verify_svg.py examples/minimal/model.json --svg /tmp/figure.svg --out /tmp/verification.json
```

这些命令只验证合成接口示例，不是平台正式测试成绩。公开仓库中不保存访问令牌、平台凭据、正式案例输入或平台生成的正式答案。
