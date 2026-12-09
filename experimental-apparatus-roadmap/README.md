# Experimental apparatus / technical-route Skill

将论文方法、部件列表与图稿工作单组织成端口对齐、步骤可追溯的实验装置或技术路线图。输出分层 SVG、实际 PDF/PNG、原件版本和证据/编辑/导出报告。此目录是独立评测作品，不含正式案例答案、对照或成绩。

## 使用

题库安装目录为 `/skills/weekly-skill`。输入来自真实 `/input/case.json`、`task.md`、案例列出的 figure workorder、论文和表格。请先读 `SKILL.md` 的执行顺序：

1. 初始化 `/app/output/result.json`，索引来源并绑定文件 hash/locator。
2. 以实体—端口—步骤—流向构建 IR，进行模型校验。
3. 绘制 SVG 并从 SVG 独立回读，特别查找跨无关设备的连接。
4. 仅做来源支持的局部编辑，修改模型后同步验证。
5. 实际导出 PDF/PNG、比较新旧哈希、查看图面，再完成原输出契约。

这是 apparatus_and_technical_route 实现，不是学术 PPT 工作流，也不复制通用关系图或生物机制图的模型。

## 最小合成示例

```bash
cd experimental-apparatus-roadmap
python scripts/self_test.py
```

示例来源、模型和编辑步骤均提供于 `examples/minimal/`；所有设备、接口和步骤是 interface-only 虚构数据，不可用于真实装配。

## 资源说明

- `source_index.py`：文本文档/PDF 页行索引和 hash。
- `model_check.py`：参数、设备分类、步骤、端口、流向和证据校验。
- `make_schematic.py`：分层 SVG、端口尺寸换算、步骤标记和外侧回流/控制线路。
- `verify_svg.py`：端点与端口坐标、介质/路由、步骤可见性、设备穿越、图例和包含检查。
- `edit_svg.py`：有依据局部样式/标签修改，未触及元素保留。
- `export_svg.py`：真实转换、字体/300-dpi 检查，旧 PDF 与旧 PNG 双重防陈旧。
- `finalize_result.py`、`check_result.py`：实际结果契约和文件级完整性。
- `symbols/symbols.json`：可复用流程与连接规范；更改须同步校验和图例。

## 适用范围与错误处理

自动脚本验证显式提供的模型，不凭关键词推断连接、没有配件就能够接入，或方案安全/可行性。缺参数、接口冲突、未知介质、重复步骤、缺字体、转换失败、中文方框和画布裁切均须真实记录。

核心是 Python 标准库；可选 CairoSVG，以及需要时 Poppler、LibreOffice、fc-match/pdffonts。详见 `SKILL.md`、`requirements.txt`。

## 开源位置

该作品位于共享仓库的独立目录：

`https://github.com/bohrium-manager/zzu-bohrium-relationship-schematic/tree/main/experimental-apparatus-roadmap`

许可证见 `LICENSE`。