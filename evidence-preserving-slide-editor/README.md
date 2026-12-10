# Evidence-Preserving Slide Editor

面向学术演示的可编辑 PPTX 生成与增量编辑 Skill。核心交付不是截图式“伪编辑”或单靠整数统计的完成标志，而是**受权限约束的原生对象、来源定位、可回退版本和当前文件的真实导出复核**。

`SKILL.md` 是运行时入口；本页解释安装、适用范围和开发验证。公开包只包含 UTF-8 文本及脚本，不附带运行产生的 PPTX/PDF/PNG、虚拟环境、缓存、私有测试材料或凭据。

## 能力范围

| 需求 | 实现方式 | 明确边界 |
|---|---|---|
| 原生编辑 | 按原生 slide/shape ID、前置文本和哈希执行受控操作；候选保存后复核差异 | 组合、SmartArt、OLE、公式、图表、表格和媒体不能被普通本地编辑扁平化 |
| 模板适配 | 复制整页 OPC 依赖图，保留备注、图表、工作簿、媒体和原生外部关系 | 要求一个普通目标母版及唯一、已审计的版式；不宣称所有源主题继承都可安全重映射 |
| 证据定位 | 审阅后明确允许的来源，绑定文本片段、PDF 页与片段、表格行或 XLSX 单元格 | 定位一致不等于科研蕴含；没有通用的图片语义/OCR 验证器，XLSX 公式不自动重算 |
| 原图与原生图表 | 原图/裁剪保持位图；真实表格数据生成 PowerPoint 原生图表和工作簿 | 不从图形外观反推数值，不插补缺失数据，不自行命名误差统计含义 |
| 编辑历史 | 来源/候选哈希、变更理由、快照、差异、增量版本、回滚和非提升式选择视图 | 文件只读模式与哈希关联不构成密码学签名账本；历史保管不等于科学审查 |
| 真实交付 | LibreOffice 导出 PDF、Poppler 输出逐页 PNG；对所有当前预览作具体观察 | XML/ZIP 合法性、字体嵌入、单一布尔标记或空白问题列表都不能独立证明视觉质量 |
| 合同一致性 | 原样保留实际 `case_id`、原 `output_contract` 字段及类型，诊断命名空间防冲突 | 未知字段或状态类型不能靠示例补齐；部分结果必须保留原因和当前已复核产物 |

## 环境安装

在本目录运行：

```bash
python3 -m pip install -r requirements.txt
python3 scripts/prepare_case.py --help
```

主依赖为 `python-pptx==1.0.2`、`openpyxl`、`Pillow`、`lxml` 和 `XlsxWriter`。真实导出还需要：

- LibreOffice（`libreoffice`）；
- Poppler 的 `pdftoppm`、`pdfinfo`、`pdffonts`、`pdftotext`；
- 字体匹配时的 `fc-match`；
- 实际模板声明字体，或明确接受并记录替代字体。

运行生成的合成 PDF、图和模板才需要 `dev-requirements.txt` 中的 Matplotlib；它们不是用户材料的默认生成方式。

真实运行以安装后的 Skill 根目录为工作目录。标准工作布局为 `/input`、`/app/work`、`/app/output`。不要把 `/input` 同时指定为输出目录，也不要把工作目录当作可覆盖历史版本的暂存区。

## 最小运行顺序

1. 用 `prepare_case.py discover` 发现实际文件，阅读工作单并确定允许的 mode；不能仅根据 PPTX 是否存在推断任务模式。
2. 对真正审阅过的科研材料执行 `prepare_case.py source-list`，再用 `source_index.py` 固化索引和哈希。
3. 检查真实模板及版式、占位符、页数和字体：`audit_template.py`。若使用已有页面，保持真实原生部件和关系。
4. 用 `make_deck.py` 生成新页面，或用 `native_edit.py` 对明确范围内的对象作增量修改；需要模板适配时用 `native_adapt.py` 复制完整依赖图。
5. 用 `native_versions.py` 建立基线/检查点，保留 lineage、变更原因和差异。交付旧版本先建立 `view`，不要改写原全局头。
6. 用 `render_deck.py` 导出真实 PDF/PNG。实际查看每一页，将观察写入 `visual-review.json`，再用 `review_render.py` 绑定当前文件哈希。
7. 组合生成使用 `verify_deck.py`；编辑/适配使用按源与输出哈希衔接的原生报告。二者不能相互替代。
8. 用 `workflow_result.py` 填充原合同字段。若存在模板审计，成对传入 `--template` 和 `--template-audit`，字体替换作为限制保留。
9. 用 `finalize_delivery.py` 做最终预检和字节一致性复制，清单、视觉复核和必要侧车一起交付。

完整命令和操作约束见：

- [运行时、来源和原生图表](references/runtime-and-evidence.md)
- [原生编辑、适配与版本](references/native-editing-and-versions.md)
- [渲染、结果汇总与交付](references/rendering-and-delivery.md)
- [失败、部分结果和保护边界](references/failure-handling.md)

## 最小合成示例

```bash
bash examples/minimal-compose/run.sh /app/work/synthetic-example python3
```

第一个参数必须是**新的独立工作目录**，不是 `/input`、已接受版本目录或已有演示材料目录。第二个参数可选，用于指定已安装依赖的 Python。

示例建立合成来源并执行真实索引、裁剪、原生图表、版本、PDF/PNG 和结果绑定。它有意停在未经逐页人工/Agent 复核的 `partial` 状态；不把预览存在升级为最终确认。界面含有 `1.0`、`2.0` 及相应测试误差幅度，均是合成值，不是科研发现。错误裁剪保留有真实拒绝记录。

开发回归：

```bash
python3 scripts/self_test_native.py --work /app/work/native-regression
python3 scripts/self_test_contracts.py --work /app/work/contract-regression
```

两者都生成合成测试二进制，输出应留在公开 Skill 包之外。新生成示例、真实模板源数据和实际汇报效果应按各自案件重新审查，不由这些回归数组成绩。

## 交付与失败语义

`complete` 仅表示此工具链的适用检查通过且没有已知未完成限制：包括硬校验、当前逐页复核、原合同字段、版本链、PDF/PNG 绑定、模板字体和来源限制。它不证明论证正确、跨机器逐像素一致、科学质量或平台成绩。

允许的部分结果仍须带来具体、不可省略的限制原因，并具备当前已验证、已复核的二进制产物。没有当前真实预览时应保持技术验证中的部分状态。输入损坏、来源不足、工作单歧义或无法渲染时，使用 `failure_result.py` 记录失败及真实已存在产物，不能伪造路径或事后提升状态。

诊断放在 `_workflow_diagnostics`。若原合同已有同名字段，序列化会加下划线避让；内部读取使用 `get_diagnostics()`。`content_map` 等字段按实际类型绑定对象、数组或文件引用；数组不默认为字符串数组。交付时只重定位实际生成产物的路径，原历史源定位、版本父链和 `case_id` 不变。

## 公开版本的可追溯性

`SUBMISSION.md` 记载任务、实现及本地合成验证的范围。`GITHUB_URL.txt` 只应填写已匿名访问并验证实际文件的真实公开地址，而不是上传之前设想或从记忆补出的 URL。公开后还需保留正式提交返回的真实 Attempt ID 和状态；记录中不把先前、无关 Attempt 当作本作品成绩。
