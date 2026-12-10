# Paper to Academic Presentation — Evidence-bound Skill

这是 `ppt-c7b80f0d`「论文转学术 PPT」的独立 Skill 资源目录，不是某个固定论文的预制答案，也不是此前赛题作品的修改或重提。入口为 [SKILL.md](SKILL.md)，完整提交说明见 [SUBMISSION.md](SUBMISSION.md)。

## 解决的问题

论文演示需要同时处理科学主线、模板继承、原生图表、来源定位和讲稿。把论文逐段贴到幻灯片，或把整页 PDF 变成背景图，都不足以支持后续学术修改与核查。此 Skill 把工作拆成来源索引、可审查的页面模型、原生 PPTX 生成、原图裁剪/原生图表、定点编辑、真实渲染和合同化交付。

## 核心能力

- 读取真实 `case.json`、`task.md` 和 `output_contract`，不根据领域名称猜论文内容。
- 使用源 PPTX 的实际母版、布局、主题、占位符和 shape ID；保存受保护部件哈希，非目标页面不得重建。
- 将页面元素和讲稿关联到 PDF 页/原文区间、真实文本、物理数据行或 XLSX 单元格，同时绑定来源文件 SHA-256。
- 只在没有可信结构化数据时退回到原图裁剪，并明确图片内部不是新生成的可编辑科学矢量对象；有数据时使用原生 PowerPoint 图表和内嵌工作簿。
- 原有 PPTX 定点编辑采用显式页序与目标 shape ID；原标题可按需保留，旧讲稿可保留并追加。
- 保持源公式不执行、缺失数值不插补、误差含义不推断、混合单位不混画、歧义引用不取首次出现。
- 回读原生对象、图表缓存和备注，导出真实 PDF/PNG 后逐页视觉检查，再按照真实合同输出 `result.json`。

## 目录

| 路径 | 用途 |
|---|---|
| `SKILL.md` | 运行入口：适用条件、顺序、命令、证据规则和异常处理 |
| `requirements.txt` | 运行所需 Python 包；系统工具另列于安装说明 |
| `scripts/audit_case.py` | 保留工作单标识、原输出契约和材料清单 |
| `scripts/source_index.py` | 索引实际 PDF/文本/表格/PPTX/图片/XLSX，不把任务说明当科研证据 |
| `scripts/audit_template.py` | 审核模板尺寸、版式、占位符、shape ID、主题和文件哈希 |
| `scripts/resolve_evidence.py` | 将引用 ID 绑定到实际原文或工作表单元格 |
| `scripts/figure_crop.py` | 对真实 PDF 页按明确范围裁剪，记录原文件及裁剪来源 |
| `scripts/source_data.py` | 从明确的源行生成图表数据，不计算原始公式或补造统计量 |
| `scripts/make_deck.py` | 使用真实模板生成可编辑文本、图片和原生图表 |
| `scripts/edit_deck.py` | 对已审核的现有 PPTX 进行明确定点修改 |
| `scripts/verify_deck.py` | 回读原生对象、备注、源数据及受保护部件 |
| `scripts/render_deck.py` | 通过 LibreOffice 与 Poppler 生成实际 PDF/PNG 和版本记录 |
| `scripts/finalize_result.py` | 保留原输出字段、case ID、状态、限制和变更记录 |
| `references/model-and-evidence.md` | 页面模型、来源类型、对象与编辑边界 |
| `references/maintenance-and-testing.md` | 版本、合成回归、维护和已知验证局限 |
| `examples/minimal/` | 明确合成、非论文答案的接口示例 |

## 部署和依赖

比赛环境的安装位置是 `/skills/weekly-skill`，原始材料位于 `/input`，工作目录为 `/app/work`，最终文件写入 `/app/output`。不把本目录的路径替换成作者本机路径。

```bash
python3 -m pip install --disable-pip-version-check --no-input \
  -r /skills/weekly-skill/requirements.txt
```

Python 侧固定 `python-pptx==1.0.2`，使用 `openpyxl>=3.1,<4` 和 `Pillow>=10,<13`。实际测试与大量排版仍依赖系统的 LibreOffice、`pdftotext`、`pdftoppm`、`pdfinfo`、`pdffonts` 和 `fc-match`。需有可用的中英文字体；只用 Pillow 估算排版并不能代替真实 Office 导出。软件缺失时，应停止依赖它的步骤并记录 partial，而不能填写或伪造版本、导出文件与预览。

只有生成合成 PDF 示例时才需要 `examples/minimal/requirements.txt` 中的 Matplotlib；正常读取用户 PDF、生成 PPTX 不需要把 Matplotlib 图作为最终原生图表。真实数据结构适用 `bar`、`grouped_bar`、`line`、`scatter`，复杂科学图仍可保留原图并说明限制。

## 最小使用方式

Agent 按 [SKILL.md](SKILL.md) 的顺序读取当前案例，依次完成工作单审计、材料索引、模板审计、页面模型、证据解析、对象生成、原生回读、真实预览和结果保存。关键产物为：

- 可编辑 PPTX；
- `content_map.json`：每页对象、来源、编辑方式和变更记录；
- `speaker_notes.json`：与 PPTX 内实存备注一致的讲稿；
- `validation.json`：原生包、源值和布局/保留约束的回读记录；
- 实际 PDF 与逐页 PNG，以及渲染后端、字体和 SHA-256 记录；
- `result.json`：原 `case_id`、全部原输出字段、完成状态与具体限制。

若要求修改已有演示，应另存新 PPTX，绝不覆盖原文件。定点文字路径目前仅支持一个已有的普通单段文本。复杂富文本、任意图表或图片替换、SmartArt/OLE/动画的可编辑重建没有自动完成承诺，必须明确报告限制，而不是把这些对象栅格化或删除后声称完全可编辑。

## 合成示例与效果边界

```bash
python3 /skills/weekly-skill/scripts/self_test.py \
  --examples /skills/weekly-skill/examples/minimal \
  --work /app/work/synthetic-check \
  --report /app/work/synthetic-check/report.json
```

示例会动态生成合成模板、PDF 和工作簿，完成真实 PPTX 生成和渲染；六页示例之外，还验证一个真实 XLSX 驱动的原生图页及定点修改。哈希占位符由测试程序按新文件替换。正式案例不应误用这套标题、文案、1.0/2.0/3.0/4.0 测试值或六页结构。

本地完整回归记录为 9 个测试组，最近一次实测耗时 97.462 秒。相关数据、模板和 PPTX 均为合成接口测试；该时间覆盖整轮开发自测，不是每个固定论文案例的运行时间，也不是平台对照结果。三组候选课件的原生结构检查与真实 PDF/PNG 导出已通过；逐页查看的 13 张预览与候选版本哈希一致。视觉确认只适用于这些已查看的合成预览，不构成真实论文科学含义或任意 Office 环境的通用保证。

所有 PPTX、PDF、PNG、XLSX、测试缓存、凭据和会话记录都不在该公开 Skill 目录中；只有运行必需的文本代码、示例、说明与许可文件。它们由真实运行在工作目录生成，不能放进本题只收文本的公共资源包。

GitHub 入口： [本作品的独立目录](https://github.com/bohrium-manager/zzu-bohrium-relationship-schematic/tree/main/paper-to-presentation-evidence)。本目录的增量发布不改变原仓库其他既有作品目录。
