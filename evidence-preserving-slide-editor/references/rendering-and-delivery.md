# Rendering, visual review, result assembly, and guarded delivery

## Render the exact current native PPTX

```bash
python3 scripts/render_deck.py \
  --deck "$CURRENT_DECK" \
  --outdir /app/work/render \
  --report /app/work/render/render_report.json \
  --input-root /input \
  --dpi 144
```

Only PPTX is passed to the Office renderer. DPI is bounded to 40–600 (default 144). The command requires actual LibreOffice plus Poppler `pdftoppm`, `pdfinfo`, `pdffonts`, and `pdftotext`; file existence is not treated as a render.

The current backend is:

1. LibreOffice headless conversion of the selected PPTX to PDF with an isolated temporary user profile;
2. `pdfinfo` for actual page count and page size;
3. `pdftoppm -png` at the requested DPI for every PDF page;
4. real PNG signature/IHDR geometry checks and PDF text extraction;
5. `pdffonts` inventory and embedding flags.

The report binds PPTX/PDF/PNG paths and SHA-256 values, actual backend version text, page count, page text, and fonts. A PDF/PNG count mismatch is a failure. PNGs are `<deck-stem>-slide-N.png` under `previews/`; the PDF is `<deck-stem>.pdf`. If `--report` is omitted, the report is `<outdir>/render_report.json`.

`manual_visual_review_confirmed` and `unconfirmed_visual_review` start as `null`: creating a render does not assert an Agent looked at it. `all_reported_fonts_embedded` is a Poppler observation, not proof of correct font selection or legibility. Geometric bounds and extracted text likewise do not prove overflow-free or scientifically correct slides.

## Review every current page and bind the observations

A visual-review JSON uses schema `evidence-preserving-visual-review/v1`, the exact current `presentation_sha256`, and one `previews` entry per actual current PNG. Each entry needs:

- integer `page` matching the render record;
- the actual resolved absolute runtime PNG `path` (required by the validator) and current `sha256`;
- `observed: true` only after the Agent has actually inspected that page;
- nonempty page-specific `observations` describing what was seen;
- `issues` as an array, empty only when no visual issue remains.

Review readable text, obvious truncation/clipping, overlap, figure placement, chart/label visibility, template/layout behavior, and visible font substitution. Do not write a blanket confirmation or infer scientific entailment from attractive pixels. If issues remain, record them precisely and keep the result partial; rerender and review new bytes after any edit.

Attach observations without rerendering or altering the original unreviewed report:

```bash
python3 scripts/review_render.py \
  --render-report /app/work/render/render_report.json \
  --visual-review /app/work/render/visual-review.json \
  --input-root /input \
  --out /app/work/render/render_report.reviewed.json
```

`review_render.py` rechecks current PPTX/PDF/PNG hashes and signatures. The new report retains `existing_render_bytes_reused_not_rerendered=true`. Alternatively, `render_deck.py --visual-review` can validate an already created review while producing the render. In both cases full confirmation requires exact deck binding, full page coverage, unique current PNG bindings, actual observations, and no listed issues.

The validator validates all page records even when one page lists issues, then returns false if unresolved issues remain. Delivery remains blocked until every current page has explicit observations and an empty `issues` array. This validation checks structure, bindings and recorded observations; it does not independently infer visual quality or scientific semantics.

## Compose validation and native-result evidence are different

For compose mode, first run `verify_deck.py` with `--content-map` and `--out`, then supply its report as `--legacy-validation`. For edit/adapt mode, supply actual native reports in hash-chain order with repeatable `--native-report`; compose validation cannot authorize native preservation.

```bash
python3 scripts/workflow_result.py \
  --case /input/case.json \
  --plan /app/work/final-plan.json \
  --kind compose \
  --deck "$CURRENT_DECK" \
  --model /app/work/model.resolved.json \
  --legacy-validation /app/work/validation/verify_deck.json \
  --sources /app/work/source-index.json \
  --render /app/work/render/render_report.reviewed.json \
  --visual-review /app/work/render/visual-review.json \
  --registry "$VERSIONS_ROOT/versions.json" \
  --context /app/work/case/context.json \
  --template /input/target-template.pptx \
  --template-audit /app/work/template-audit.json \
  --output-dir /app/work/result-files \
  --out /app/work/result-files/result.json
```

Substitute the real `--kind edit` or `--kind adapt` and its native reports where applicable. Add `--values` only for reviewed values whose keys already exist in the actual original output contract. Add `--template` together with `--template-audit` when a template audit was used. Use `--unknown-contract` rather than guessing an unreadable contract. No example value here is an organizer field declaration.

### Result-side roles and exact intermediate filenames

`workflow_result.py --output-dir` writes these intermediate sidecars:

| File | Role |
|---|---|
| `content_map.json` | Per-current-native-slide identity, title, narrative role/claim, source locators, native shape inventory, notes, change reasons, and constraints, bound by `deck_sha256`. |
| `claim-source.json` | Claim-to-source mapping with `numeric_match_is_not_semantic_entailment=true`. |
| `speaker_notes.json` | Native XML and python-pptx notes readback by native slide ID, bound to the deck. |
| `plan.json` | The actual normalized current plan, including its reviewed page records and exceptions. |
| `time.json` | Discovery-based wall clock when available, rough notes timing, and explicit platform-recorded model/token scope; not invented usage or measured speaking time. |
| `changes.json` | Version registry and native validation reports, bound to the final deck. |
| `source-to-final.diff.json` | Identity-aware baseline-to-current native diff when a registry exists; otherwise an explicit no-baseline record. |
| `result.json` (at `--out`) | Structured original-contract response plus typed workflow diagnostics and artifact bindings. |

The version root remains the authoritative custody for immutable-style PPTX copies, snapshots, per-version diffs, and lineage. The render directory remains authoritative for the original render and visual observation record. These intermediate roles are not interchangeable with final delivery files.

## Finalize only already verified bytes

```bash
python3 scripts/finalize_delivery.py \
  --case /input/case.json \
  --result /app/work/result-files/result.json \
  --deck "$CURRENT_DECK" \
  --reviewed-render-report /app/work/render/render_report.reviewed.json \
  --input-root /input \
  --output-dir /app/output
```

Add `--overwrite-output` only when replacing existing regular files is explicitly intended after revalidation. It is not permission to overwrite `/input`, a source result, or delivery history indiscriminately.

Delivery rejects results with native/render hard validation failures, missing typed diagnostics, stale deck/PDF/PNG/sidecar hashes, missing final agent visual confirmation, issues in visual review, PPTX/preview count mismatch, and missing artifact bindings. A partial result needs a specific limitation/unresolved reason and must still have valid reviewed artifacts to be copied.

### `/app/output` file roles

| Final file | Exact role |
|---|---|
| `presentation.pptx` | Selected editable native presentation, copied byte-identically from the deck bound by result and reviewed render. |
| `presentation.pdf` | LibreOffice export of that same deck, copied byte-identically after hash/signature checks. |
| `previews/slide-01.png`, `slide-02.png`, … | Current Poppler PNG pages renamed deterministically from the reviewed page records; internal figure bitmaps are not made editable by this copy. |
| `result.json` | Final structured result with original `case_id`/`output_contract`, measured status, source/uncertainty/change information, and typed diagnostics. |
| `render-report.json` | Reviewed render binding, including original review-source deck/PDF and original observation paths; it is not a rerender. |
| `delivery-manifest.json` | Case/status preservation and hashes of emitted result, render report, binaries, previews, and metadata; hash delivery verification only. |
| `content_map.json`, `claim-source.json`, `speaker_notes.json`, `plan.json`, `time.json`, `changes.json`, `source-to-final.diff.json` | Validated sidecar copies whose required deck/current-diff bindings were checked before delivery. |
| `visual-review.json` | The validated standalone observation record, remapped to delivered PPTX/PNG paths while retaining the original record path/hash. It does not modify the original review JSON. |
| `version-registry.json` | Present when artifact diagnostics bind a registry. The selected head must bind the delivered PPTX and equal the registry embedded in `changes.json`. Selection-view ancestry and the original global head are historical evidence, not a promotion. |
| `template-audit.json` | Present when diagnostics bind a template audit; its audit hash, template path/hash, schema, and PPTX suffix are rechecked and its font warnings remain limits. |

Binary copies are hash-checked and individual file/JSON replacements use temporary files. The overall delivery set is not a single transaction. Before writing, the finalizer compares existing output files against its expected exact set and refuses unknown/stale extras instead of deleting them. A late filesystem error therefore still needs inspection of the manifest and repeated preflight; a new work result may not be relabeled as a completed copy without these checks.

Generated artifact pointers—including supported editable/export aliases, render records, content-map/speaker-note file references and diagnostic artifact bindings—are remapped to concrete delivery files without changing their JSON types. The reviewed render report retains original source deck/PDF/PNG and visual-review locations alongside the new delivery pointers. Registry ancestry, original source locators, global-head selection metadata, and scientific source coordinates are preserved as **history**, not silently rewritten to look like delivered material. Original papers/data are not automatically republished as source files merely because their PPTX-embedded figures or workbooks are included.

### Host-level `final_Result` / `resources` names

The current Python scripts do **not** create paths literally named `final_Result` or `resources`, and they do not define host-specific fields. Their concrete final destination is `/app/output` as listed above. If a surrounding runtime additionally requests a `final_Result` result and a `resources` collection, treat them as host packaging only:

- `final_Result`: the final structured result payload/result JSON, retaining the original contract and measured status;
- `resources`: retained final resource artifacts such as the verified PPTX/PDF/PNGs and sidecars, not `/app/work` scratch, rejected candidates, token files, or an alternative answer layer.

Derive any such mapping from the actual host declaration, copy only finalized bytes, preserve hashes and roles, and do not invent or hardcode organizer fields/values. Do not claim that the current finalizer itself emitted those host-named paths.

## Completion semantics

`verify_deck.py` can report `ok=true` while warnings still prevent `ready_for_complete_result`. `workflow_result.py` measures `complete` only when native/render guards pass, every current preview is confirmed, no exceptions/source/layout/font limits or unknown-contract flag remain, and original fields are resolved; otherwise it weakens to an allowed partial/incomplete/failed status or leaves an unrepresentable status unresolved.

`finalize_delivery.py` preserves that status. Delivering a technically valid partial artifact set does not turn it into a complete scientific answer. No result, template audit, font flag, preview review, manifest, or delivered resource is a scientific-quality judgment, entitlement decision, organizer comparison, formal evaluation, or platform score.
