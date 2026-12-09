# Biological mechanism/pathway Skill

面向实际科研图稿的可复用 Skill：从论文、图稿工作单和数据中建立生物实体、方向、修饰、区室、跨膜与反馈关系，输出可分图层编辑的 SVG、真实 PDF/PNG 和来源映射。它是独立评测交付目录，不包括正式案例答案、平台对照或成绩。

## 调用

安装时将本目录作为 `/skills/weekly-skill`。触发语可明确说明：根据给定论文机制绘制通路、修正生物图的箭头/定位、在保留源关系的前提下改名并重导出。不要用于学术 PPT 或无来源统计结论。

1. 读 `SKILL.md` 的“固定评测环境中的执行顺序”。
2. 以实际 `/input/case.json`、`task.md`、figure workorder 和原始论文为事实来源，先初始化结果契约。
3. 索引来源，构建证据模型，验证后绘 SVG；局部编辑更新模型而非只改像素。
4. 实际导出并查看图面，最后汇总 `/app/output/result.json`。

公开最小示例完全合成：

```bash
cd biological-mechanism-pathway
python scripts/self_test.py
```

最小示例的手工步骤见 `examples/minimal/README.md`。脚本均显式接收输入/输出路径，失败返回非零退出码。核心功能使用 Python 标准库；可选 PDF/PNG 后端及字体工具见 `requirements.txt` 和 `SKILL.md`。

## 资源

- `scripts/model_check.py`：来源、命名、区室、定位与拓扑输入校验。
- `scripts/make_schematic.py`：分层 SVG、膜双线、分支/反馈曲线和原始证据属性。
- `scripts/verify_svg.py`：独立读取 SVG，检查关系端点、图例、包含和跨膜几何。
- `scripts/edit_svg.py`：有证据的本地标签/样式编辑与未触碰元素保留。
- `scripts/export_svg.py`：真实 PDF/PNG、字体和 300-dpi 检查，陈旧导出识别。
- `references/`：模型、输出契约和维护说明。
- `symbols/symbols.json`：可复用关系符号与配色。

## 依赖与异常

Python 3.10+；输入 PDF 文本使用 Poppler。导出优先 CairoSVG，其缺省时实际尝试 LibreOffice + `pdftoppm`。缺失软件、未知机制、未确定定位、证据 hash 变化或遮挡必须保留异常，不自行填补。

科学内容仍需 Agent 阅读原始论文；图稿生成/回读脚本是防错机制，不是统计或数据库注释工具。合成回归结果不是正式案例成绩。

## 开源位置

本作品位于同一公开仓库的独立子目录：

`https://github.com/bohrium-manager/zzu-bohrium-relationship-schematic/tree/main/biological-mechanism-pathway`

许可证见 `LICENSE`。