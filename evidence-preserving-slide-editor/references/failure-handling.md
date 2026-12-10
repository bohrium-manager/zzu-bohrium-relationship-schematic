# Failure handling, partial results, and known source limits

## Fail closed, preserve evidence, and name the unresolved condition

A guarded workflow distinguishes these conditions instead of converting them into fabricated completion:

| Condition | Required handling |
|---|---|
| Missing/ambiguous case, task, material, work order, starting deck, or template | Stop role selection; retain discovery ambiguity/not-found state. Do not guess internal work-order keys or infer mode from a filename. |
| Missing scientific text/data or absent PDF text layer | Do not cite task/work-order prose by default. Record the empty page/data limit. Use a separately provenance-linked OCR index when genuinely available, or leave the claim unsupported. |
| Bitmap-only figure values | Preserve the bitmap and source/crop provenance; do not manufacture underlying data or call the figure an editable chart. |
| Uncached XLSX formula, ambiguous header, missing unit, or unknown error meaning | Do not recalculate, pick a near-match, turn missing values into zero, or infer uncertainty semantics. Request explicit source support or record the limit. |
| Missing font or `fc-match` substitution | Bind the template warning and inspect actual PDF/PNG output. Font metrics and PDF embedding flags do not prove fidelity. |
| Missing title/body slots or ambiguous layout | Choose a real audited layout only within authorization. Do not overlay a caption-sized substitute or silently alter the master. Record unsatisfied slot constraints if no allowed layout works. |
| Exact/min/max page-count violation or unsupported deletion/reorder | Reject the candidate; do not silently delete, merge, or add slides to satisfy count. Keep the last accepted version unchanged. |
| Unsupported rich text/groups/OLE/charts/tables/media edit | Preserve the native object and report the unsupported edit. Full graph adaptation preserves native content but does not make every object text-editable. |
| LibreOffice/Poppler absence, timeout, export failure, or PDF/PNG count mismatch | Do not assert a render or visual review. Preserve the native candidate/version and report the failed render stage. |
| Stale PPTX/PDF/PNG/template/source hash or incomplete visual review | Reinspect/re-render current bytes and repeat every page review. Never reuse observations from a previous revision. |
| Unknown output contract field/type/enum | Preserve the original contract, use `--unknown-contract` where appropriate, and mark the field unresolved rather than inventing a value or status alias. |

Technical completeness means the declared technical checks and current artifact bindings finished without unresolved completion limits. It does not cure missing research data, guarantee scientific correctness, or confer delivery entitlement. Partial/incomplete/failed status is not a scientific-quality judgment, formal evaluation, platform score, or organizer comparison.

## Rejections must not advance accepted history

`native_edit.py` checks base source hashes, exact text/notes preconditions, explicit slide/object scope, operation reasons, evidence/numeric guards, geometry bounds, and saved-candidate invariants before promoting a staging file. A rejected operation should leave the candidate absent and version head unchanged. `native_versions.py checkpoint` validates the current head before appending; `rollback` writes a new exact-byte candidate without moving head or promoting it.

Do not turn a rejection into a fake successful diff. Preserve the concrete error, affected `op_id`/stage, source hash, and reason in the run record. Continue only from a verified version with a fresh base hash and reviewed changeset.

Normal command failure conventions are operational, not scores:

- argument/input/contract failures generally exit 2;
- `verify_deck.py` writes a failed validation report and exits 3 after the PPTX has been opened and substantive validation failures are found;
- synthetic self-tests use their own pass/fail exit behavior and are not organizer evaluations;
- a zero exit from a builder is not proof of scientific entailment, visual quality, or delivery permission.

## Write an honest partial result when the normal workflow cannot finish

```bash
python3 scripts/failure_result.py \
  --case /input/case.json \
  --stage "$FAILED_STAGE" \
  --reason "$CONCRETE_OBSERVED_FAILURE_REASON" \
  --deck "$AVAILABLE_NATIVE_CANDIDATE" \
  --pdf "$AVAILABLE_ACTUAL_PDF" \
  --sources /app/work/source-index.json \
  --plan /app/work/current-plan.json \
  --values /app/work/reviewed-partial-values.json \
  --extra-exception /app/work/additional-exceptions.json \
  --output-dir /app/work/failure-files \
  --out /app/work/failure-files/result.partial.json
```

All optional artifact arguments should be omitted when no real corresponding artifact exists. The writer does not turn a nonexistent deck/PDF into a path-valued success. It hashes available regular artifacts and verifies indexed source files have not changed.

The failure result:

- preserves actual `case_id` and the original `output_contract`;
- measures status as partial/false or another contract-compatible non-success value, never a strengthened success;
- records a failing stage event, `incomplete_case_execution`, unresolved original fields, source records, and uncertainty;
- writes `plan.partial.json` and `time.json` in `--output-dir`;
- retains any additional explicit exceptions supplied by repeatable `--extra-exception`, each with a nonempty message/reason;
- states that complete native edit/render/visual/semantic review was not claimed.

`--values` may contain only actual original contract fields and cannot replace `case_id` or strengthen failure to success. Declared types, enums, and constants are checked where the helper supports them; incompatible/unreadable fields remain unresolved. Internal diagnostics use a collision-resistant `_workflow_diagnostics` name rather than overwriting an original field. If the case itself or its ID/contract is unreadable, even this writer can fail; preserve the original exception externally rather than inventing fallback JSON.

A failure record is not a reviewed final deck and does not satisfy normal `finalize_delivery.py` sidecar/visual guards. Do not route it into delivery by relabeling status or manufacturing missing metadata.

## Keep hard failures separate from completion limits

`workflow_result.py` diagnostics separate:

- `limitations.hard_validation_failures`: broken native/report/render/evidence/page-plan bindings or other hard guard failures;
- `limitations.exceptions`: explicit plan/run exceptions;
- `limitations.source_or_layout_limits`: missing source text, adaptation/template/font warnings, absent full visual review, and related conditions;
- `unresolved_output_contract_fields`: fields whose actual declaration could not be satisfied without guessing.

A readable current deck can therefore produce a partial result with empty hard failures but unresolved font/visual/slot/source limits. Final delivery rejects any hard failures and requires current, issue-free per-page visual confirmation even for a permitted partial delivery. It preserves a valid partial status; it never promotes it to complete.

## 已实现保护与仍需如实保留的边界

以下边界区分已在本地合成测试执行的保护和工具未承诺的能力。它们不是主办方结果或对所有 Office 文件的兼容保证。

1. **原生编辑/适配的三个输出有统一保护。** 它们必须是互不冲突的新非符号链接路径，位于实际受保护输入根目录之外，不能替代输入源或已有版本/报告。适配源和目标模板必须先通过声明哈希检查。拒绝不会推进版本历史。候选、origins 和 report的一套文件仍不是单个目录事务，后续文件系统失败需要真实失败记录和重新校验。
2. **来源扫描排除工作单，但不能代替审阅。** 根级及嵌套 `slide-workorder.json`、声明的案例/任务/材料文件名在过滤扫描中被排除。权威科研使用仍应来自 `prepare_case.py source-list --path` 的明确允许清单；根级文件清单并不能证明其中内容具有科学含义。
3. **视觉复核会检查完所有记录再返回问题状态。** 某一页列有 `issues` 时，工具仍检查后续页的路径、哈希和观察，最终返回不能确认交付。Agent 仍须实际查看所有当前页面并写入实质观察，工具本身不执行视觉语义判断。含任何未解决问题的记录不能用于 final delivery。
4. **交付包含可复核的证据而非只复制二进制。** 独立视觉复核 JSON 一并交付，原记录的路径/哈希作为出处保留；输出观察记录采用实际交付 PPTX/PNG 路径。有版本注册表或模板审计绑定时，它们在交付前再次校验并复制。生成型产物别名按实际交付路径映射，JSON 类型保持；原始版本父链和源定位仍属于历史证据。
5. **输出文件集必须明确。** 不存在于本次预期集合中的旧文件会被报告并阻止交付，工具不会自动清空目录。二进制按哈希逐文件临时复制，JSON 逐文件原子写入；一组文件不是一个全局事务。`--overwrite-output` 也只允许重新校验并覆盖预期普通文件，不解除源文件保护或允许清除不明文件。
6. **旧式 patch 核对有明确适用边界。** 未编辑源页按真实 OPC 部件名核查 XML 及相应关系文件，而不是按显示序号拼接 `slideN.xml`。这解决非连续部件名的误报，但不把局部旧式核对扩展为复杂原生图复制的全部保真保证。编辑/适配交付仍须使用按哈希连接的原生报告链。
7. **适配保存结构，不自动理解所有应用语义。** 未知关系类型产生警告；外部链接保留原样、不发起下载；源/目标页面尺寸差异不自动重排；非根布局依赖、多母版和不明确布局会被拒绝。复杂对象的复制也不是对其内容作普通文本或几何修改。
8. **版本保管不是签名或不可变远端账本。** 版本文件使用 `0444`，代际与哈希用于一致性检查；文件所有者和运行环境仍需被信任。回滚创建恢复节点，选择视图不会回写原全局头，两者都不能从哈希推断科学质量或投权验证。
9. **本工具没有自行定义其他宿主的输出合同。** `final_Result`/`resources` 等宿主名称若存在，只能由实际运行声明映射到 `/app/output` 的真实文件。不能为了填充未知协议而编造字段、文件、Attempt、预测成绩或状态。

本地 `native-proof-007` 回归为 39/39，`geometry-contract-proof-008` 为 6/6 技术检查，`guard-path-proof-008` 为 7/7 保护检查。它们只验证明确的合成行为；真实案件仍应按当前边界、输入和渲染结果重新判断。

## Minimum failure record checklist

Before stopping or delivering a partial result, confirm that the record answers all applicable items without guessing:

- which actual stage failed and what was observed;
- which original input/source/template hashes were current;
- which candidate/version remains accepted and which outputs were rejected;
- what artifacts genuinely exist, with their real formats and hashes;
- which scientific claims, fields, slots, fonts, pages, or renders remain unresolved;
- whether every current PNG was actually reviewed and which page issues remain;
- why status is partial/failed, without relabeling technical state as scientific quality or a platform score.
