# 维护、验证和复用边界

本作品使用已测试的索引、SVG 基础布局、来源保留编辑、导出和结果契约核心，新增了面向工程图的不同 IR 与回读层。并非通用关系示意图或生物通路目录的复制：`experimental-apparatus-route/v1` 重点是有证据的 equipment ports、步骤显示、介质和无关设备穿越拒绝。

## 六项合成回归

`python scripts/self_test.py`：

1. 5 个设备/步骤、10 个端口和介质/模型的完整通过。
2. 篡改引文和源文件 hash 分别拒绝。
3. 重复步骤、缺少连接端口的模型拒绝。
4. 移动端口标记、错位连接端点分别被独立 SVG 回读识别。
5. 局部标签/颜色编辑、两次真实导出；新图题进入 PDF，前后 PNG hash 也必须变化；在同一交付目录验证契约。
6. 删除控制线外侧路由，检测连接穿越非端点部件。

合成接口例子只运行于开发/测试，无固定论文、真实设备或评分结果。`self_test.py` 每次自动清理临时资源，不能把旧截图固定为“预期成功产物”而忽略重新看图。

## 维护约定

- 新增设备类型时更新 kind 文档、SVG attrs、几何回读和故障用例，不按 dictionary 中的既有标签猜其端口。
- 新增介质时同步符号图例、可见说明和 data-medium；不要说箭头颜色本身代表统计量。
- 新增线路样式需提供 independent geometry/border/nonmember intersection 检查及实际 PDF/PNG 查看；复合自由曲线当前需要显式视觉复核。
- `side/offset` 只属于图面布局，除非输入明确描述，不宣称真实接管方向、标准安装尺寸或装置安全。
- 更换导出器保留真实 backend/return code/pdf fonts 和 DPI 相关信息。必须同时测试 PDF 文本变化和 PNG 像素产物 hash，不是只覆盖其中一个文件。
- 资源变更后移除旧 biology/PPT 示例和__pycache__，测试一遍最小运行；UTF-8 文本文件数上限 50，单文件 ≤500KB、总 ≤2MB、无 symlink，GitHub 目录与本地提交逐字节一致。

## 运行与复用

Python 3.10+，推荐官方 Python 3.12 环境。`requirements.txt` 只列可选 CairoSVG，系统工具按需检测。核心由标准库提供，PDF/Office 工具缺失时必须真实记录。资源均为文本，SVG/PDF/PNG 等二进制由运行时生成而非提交。

公开开源版本应指向本作品子目录、根 `SKILL.md`，不在此仓库的根目录改写其他作品链接。提交前用户将本目录上传到 GitHub，匿名取得公开提交与归档后逐文件比对；有任何未解决开源或公开内容不一致问题则不能先提交。正式结果应查询平台 Attempt 返回状态/scorecard，不根据本地 self_test 推断成绩。

## 日志与证据

保留真实用户确认、下载状态、工具错误、渲染检视与修复过程。设备授权、Access Key、Playground Token不得进入提交资源或公开 archive。不能伪造原生 agent trace 或 benefit 数据；资源的有效 JSONL 属于脱敏 conversation record，实际平台评测 trace 持独立状态。