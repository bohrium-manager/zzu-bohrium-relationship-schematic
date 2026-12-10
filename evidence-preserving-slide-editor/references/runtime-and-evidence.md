# Runtime, input discovery, and evidence

## Scope and runtime layout

This reference describes the **current scripts** in the reusable Skill. Run commands from the installed Skill root (`/skills/weekly-skill`) so that examples remain installation-independent:

```bash
python3 scripts/<script>.py --help
```

Use the runtime roles below, not author-machine paths:

- `/input`: original, protected runtime input. Never write candidates, indexes, crops, reports, or derived OCR text here.
- `/app/work`: discovery, normalized plans, source indexes, native snapshots, candidates, immutable-version custody, renders, and other intermediates.
- `/app/output`: guarded final delivery. `finalize_delivery.py` defaults here; it is not a scratch directory.
- `scripts/`, `references/`, and `examples/`: Skill-relative resources. Examples and synthetic tests are not organizer answers or formal case results.

Python dependencies are pinned or bounded in `requirements.txt`: `python-pptx==1.0.2`, `openpyxl>=3.1,<4`, `Pillow>=10,<13`, `lxml>=3.1,<7`, and `XlsxWriter>=3.1,<4`. Native rendering additionally requires LibreOffice and the Poppler programs `pdftotext`, `pdftoppm`, `pdfinfo`, and `pdffonts`; font inspection/fitting uses `fc-match`. Discovery records observed package/executable availability without dumping credentials or environment variables. `dev-requirements.txt` is for synthetic development fixtures only.

Technical status is not scientific quality, scientific entailment, authorization/entitlement, a platform score, a formal evaluation, or an organizer-case comparison.

## Discover actual inputs before choosing a workflow

```bash
python3 scripts/prepare_case.py discover \
  --input-dir /input \
  --work /app/work/case \
  --out /app/work/case/context.json
```

The work directory must be new or empty and outside `/input`. If names differ from the defaults, pass the actual discovered paths with `--case`, `--task`, `--material`, `--workorder`, `--target-template`, or `--starting-deck`; do not manufacture replacements.

### Document roles

| Role | Default discovery name | What it authorizes |
|---|---|---|
| `case` | `case.json` | Actual `case_id` and the original `output_contract`, which must remain at the JSON root. Contract fields and types are read, never guessed. |
| `task` | `task.md` | Task prose to read in full. It is not a scientific source by default. |
| `material` | `material.json` | Material inventory/context to inspect. Its labels do not prove the role or content of a file. |
| `workorder` | `slide-workorder.json` | Requested operation, preservation, layout, and other constraints only after reading its actual contents. The public interface does not define its internal keys. |

The two default PPTX role hypotheses are `target-template.pptx` and `starting-deck.pptx`. Recursive discovery reports `unique_name_candidate`, `ambiguous`, or `not_found`; an ambiguous role requires explicit resolution after reading the work order. A starting deck's existence alone does **not** select edit/adapt mode. Explicit PPTX paths supplied by the agent must still name real, regular, non-symlink PPTX files inside the input root.

Discovery inventories regular files, rejects symlinked role documents, hashes the role documents and selected PPTX files, and marks other supported files as `candidate_only_agent_must_review`. Root JSON documents and selected PPTX roles are excluded from that candidate list by default. Record unresolved mode, slide-count, audience, language, timing, and preservation questions rather than filling them from assumed work-order fields.

## Scientific sources require reviewed allowlisting

After inspecting the actual material inventory and file contents, explicitly repeat `--path` for every accepted scientific document:

```bash
python3 scripts/prepare_case.py source-list \
  --context /app/work/case/context.json \
  --path "$REVIEWED_SOURCE_1" \
  --path "$REVIEWED_SOURCE_2" \
  --out /app/work/case/scientific-documents.json

python3 scripts/source_index.py \
  --materials /input \
  --documents /app/work/case/scientific-documents.json \
  --out /app/work/source-index.json
```

Each allowlist entry is hashed as `scientific_source_reviewed_by_agent`; indexing rejects changed bytes, paths outside the material root, symlinks, and unsupported types. Put the derived index outside the material root. `--allow-empty` records an explicitly empty source set; it is not permission to invent facts.

Omitting `--documents` selects a filtered directory scan, not reviewed science. Avoid it for authoritative work. The filtered scan excludes the declared case/task/material filenames and `slide-workorder.json` by basename in both root and nested locations; this is a provenance guard, not a scientific review. The explicit allowlist remains the authoritative boundary. `task.md`, `case.json`, `material.json`, work-order JSON, starting decks, and templates are not scientific citations by default. Reclassify one only after reviewing a real scientific document and recording that deliberate decision; never cite a task statement as support for a research claim.

## What the source index can and cannot establish

Supported suffixes are PDF, MD/TXT, CSV/TSV, JSON, XLSX, common raster images, and PPTX. Their evidence capabilities differ:

| Material | Native locator and validation | Hard limit |
|---|---|---|
| PDF | `pdf_page` with a literal quote on an indexed 1-based `page`; an omitted page is accepted by the resolver only if the quote is unique across the PDF. `start_in_page`/`end_in_page` describe the selected extraction. | Uses `pdftotext -layout`; no OCR is inferred or run. Empty/scanned pages are listed as limits. Pixel appearance and semantic entailment are not established. |
| TXT/MD, or non-tabular JSON text | `text_span` with exact character offsets plus the literal quote. Whitespace and a small set of PDF ligatures are normalized; case, signs, and units are not. | A unique literal span is required. Do not manually select a convenient first occurrence. |
| CSV/TSV and flat-record JSON | `data_row` with physical `source_row` and exact `column`. CSV/TSV uses the parser's physical line number; flat JSON records are enumerated in array order. | JSON chart/tabular data must be a nonempty flat record array (or a top-level object with such a `records` array). Other JSON is only verbatim text. No aggregation or statistical interpretation is inferred. |
| XLSX | `worksheet_cell` with exact worksheet name and cell address; physical source row and column are retained. | No formula recalculation. A citation sees a cached result when present, otherwise the formula. Native charts require a numeric cached result, an explicit `worksheet`, and `header_row`; formula headers and missing caches are rejected. |
| PNG/JPEG/TIFF | Original file `source_id`, path, SHA-256, and a separately recorded crop/region. | There is no image-region quote validator, OCR layer, or semantic-evidence validator. A schematic is not a measurement. |
| PPTX | Native slide/shape/package identity through the PPTX audit tools. | It is a starting deck or template, not a paper text layer. |

For an image-only PDF, use the supplied OCR capability separately and create a provenance-linked, hash-bound text index for the derived OCR output. Preserve the distinction between original page pixels and derived text. Do not silently place OCR text into the original PDF's extracted-text record, and do not convert OCR confidence into scientific truth.

`check_evidence` proves only that the literal quote/value matches an allowlisted source locator. It does not prove that a slide claim follows from that quote. Numeric-token matching in `native_edit.py` is a conservation guard, likewise not semantic entailment.

## Resolve exact evidence instead of drafting citations

`resolve_evidence.py` takes a JSON object mapping reference IDs to actual quote/locator requests and substitutes those resolved objects into every model `evidence` list. Unknown IDs, unknown sources, empty quotes, ambiguous matches, and non-text image sources are rejected.

```bash
python3 scripts/resolve_evidence.py \
  --sources /app/work/source-index.json \
  --model /app/work/model.prepared.json \
  --requests /app/work/evidence-requests.json \
  --out /app/work/model.resolved.json
```

## Bitmap figures are not editable chart data

An original figure may remain a native, movable PowerPoint picture shape while its internal marks, labels, and data remain bitmap content. Do not describe that picture as a reconstructed editable chart.

Crop only an actual indexed PDF page, using normalized page coordinates `[x,y,width,height]`:

```bash
python3 scripts/figure_crop.py \
  --sources /app/work/source-index.json \
  --source-id "$PDF_SOURCE_ID" \
  --page "$REVIEWED_PAGE" \
  --crop "$REVIEWED_NORMALIZED_BOX" \
  --must-include-text "$REVIEWED_LITERAL_PAGE_TEXT" \
  --dpi 220 \
  --out /app/work/figures/reviewed-crop.png
```

The crop output is accompanied by `<output>.provenance.json`. `--must-include-text` uses unique contiguous PDF word bounding boxes from `pdftotext -bbox`, not OCR or interpretation. A crop is a pixel-selection operation only. Original indexed images can instead be inserted by their exact path/hash.

### Source-bound native chart requests

```bash
python3 scripts/source_data.py \
  --sources /app/work/source-index.json \
  --request /app/work/chart-request.json \
  --out /app/work/chart-data.json
```

A free/floating chart request has no implicit chart type or cells. Declare all of the following from reviewed source material:

- `source_id`; optionally unique physical `source_rows`, otherwise all indexed rows;
- explicit `type`: `bar`, `grouped_bar`, `line`, or `scatter` (a heatmap needs a separately reviewed native-table plan);
- exact `category_column` and one or more named series with exact source `column` values;
- explicit `unit_y`, and `unit_x` for scatter; optional `unit_column` must agree on every selected row;
- for XLSX, exact `worksheet` and positive `header_row`.

There is a one-source-row-to-one-category/point mapping. The converter does not aggregate, impute, normalize, recalculate formulas, infer significance, or turn blanks into zero. Native chart verification later checks chart caches and the embedded workbook against these selected source cells.

An error column contains **magnitudes**, not interchangeable lower/upper bounds. `error_column` is insufficient by itself: the series must explicitly provide nonempty `error_meaning` and an `error_unit` equal to `unit_y`; magnitudes must be finite and nonnegative. Standard deviation, standard error, confidence intervals, p-values, causality, and other meanings are never inferred. If meaning is absent, report the limitation rather than drawing explanatory error bars.

The chart builder reads validated chart-data dictionaries and constructs separate native series. A series without an error definition bypasses native error-bar XML; it is not assigned a statistical meaning from appearance. Existing charts can alternatively be preserved by complete OPC graph adaptation. The synthetic compose example exercises actual native chart/workbook readback; this is not an organizer-case or cross-renderer compatibility claim.

## Compose-model build and independent readback

The current build and verifier interfaces are:

```bash
python3 scripts/make_deck.py \
  --model /app/work/model.resolved.json \
  --sources /app/work/source-index.json \
  --out /app/work/candidate/presentation.pptx \
  --content-map /app/work/make-content-map.json

python3 scripts/verify_deck.py \
  --deck /app/work/candidate/presentation.pptx \
  --model /app/work/model.resolved.json \
  --sources /app/work/source-index.json \
  --content-map /app/work/make-content-map.json \
  --render-report /app/work/render/render_report.json \
  --out /app/work/validation/verify_deck.json
```

`--render-report` is optional. **`verify_deck.py` uses `--content-map` and `--out`; it has no `--report` argument.** Its output distinguishes `ok` (no hard failures) from `ready_for_complete_result` (no failures or warnings). Text/figure/chart metadata and literal locators, native chart workbook values, notes, counts, and render hashes are read back; this still is not a scientific-quality certificate.
