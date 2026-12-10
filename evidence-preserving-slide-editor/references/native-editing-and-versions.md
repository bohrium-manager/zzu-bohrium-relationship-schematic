# Native editing, lineage, adaptation, and versions

## Native identity is external, persistent, and hash-bound

Do not identify a slide by `slideN.xml`, its current ordinal alone, or a numeric ID guessed from order. `native_parts.py` reads this chain from the real OPC package:

1. ordered `p:presentation/p:sldIdLst/p:sldId` entries;
2. each persistent `p:sldId/@id` and its `r:id`;
3. the matching internal slide relationship in `ppt/_rels/presentation.xml.rels`;
4. the resolved slide partname and that part's relationships, shapes, and existing notes.

Order comes from `p:sldIdLst`; part filenames are inventory addresses, not identities. Snapshots also record raw SHA-256 and logical XML hashes (C14N with comments), relationship targets, native notes bodies, shape IDs, and geometry in EMU. Existing notes are read directly from notesSlide XML; the read-only snapshot never materializes absent notes.

```bash
python3 scripts/native_parts.py snapshot \
  --source /app/work/candidate/presentation.pptx \
  --out /app/work/audit/candidate.snapshot.json

python3 scripts/native_parts.py diff \
  --before /app/work/audit/before.snapshot.json \
  --after /app/work/audit/after.snapshot.json \
  --out /app/work/audit/change.diff.json
```

Optional `--lineage-map` takes a **bare JSON object**, keyed by `native:<persistent-id>` or its decimal ID, not an origins report containing a `lineage_map` member. Without a mapping, a UID is `native:<id>`. Lineage is metadata outside PPTX XML; it does not rewrite native presentation bytes.

Stable external UIDs preserve meaning through native-ID and partname changes:

- `native:<id>`: unrelined snapshot identity;
- `starting_deck:<source-id>`: a slide originating in the starting deck;
- `template:<source-id>`: a preexisting target-template slide;
- `compose:<model-slide-id>`: a composed slide associated with a meaningful model ID.

`compose_origins.py` is deliberately bounded: it requires `operation=compose`, an unadvanced `v000-source` baseline of kind `template`, a zero-slide template/model candidate relationship, and exact model order/count/hash agreement. It does not infer general lineage from arbitrary source decks.

A diff reports added/removed/reordered UIDs, text and notes changes, layout changes, native slide/relationship changes, all package-part additions/removals/logical changes, raw serialization changes, and `serialization_only`. ZIP timestamps and Python dictionary serialization are not compared. A serialization-only distinction is not a rendering certificate.

## Guarded incremental edits

```bash
python3 scripts/native_edit.py \
  --source "$CURRENT_DECK" \
  --case /input/case.json \
  --input-root /input \
  --changeset /app/work/edit.changeset.json \
  --sources /app/work/source-index.json \
  --out "$VERSIONS_ROOT/edited-candidate.pptx" \
  --origins /app/work/edit.origins.json \
  --report /app/work/edit.report.json
```

`--sources` is optional only when no operation introduces evidence. The changeset schema is `evidence-preserving-changeset/v1`; its `case_id`, `base_deck_sha256`, current optional lineage map, scope, constraints, and operations are all checked against actual inputs.

### Preconditions, reasons, and rejection behavior

Every operation needs a unique nonempty `op_id`, a supported `kind`, and a concrete nonempty `reason`. The main guards are:

- exact current source SHA-256; stale bases are rejected;
- explicit `scope.slide_ids`, with separate `allow_notes`, `allow_geometry`, `allow_reorder`, `allow_add`, and `allow_remove` authorization where applicable;
- native `target_slide_id` resolving exactly once, plus optional `source_ordinal` consistency;
- unique native `target_shape_id` on that slide;
- exact `expected_text` and its SHA-256 for text and geometry operations, or exact `expected_notes` for notes;
- no two edits to the same slide/shape target in one changeset;
- valid explicit slide-count constraints and verbatim `preserve_terms` after editing;
- literal, allowlisted evidence for newly introduced scientific numeric tokens, and current source hashes for every evidence object.

A rejection exits with an error rather than accepting a candidate. The candidate is saved to a temporary path, reopened and checked before promotion to the requested staging name. The source is never overwritten, the PPTX `--out` must be new and outside `/input`, and rejected operations do not advance the version registry. Origins and report JSON are written only after the guarded candidate succeeds.

All three destinations receive the same freshness and protection check before native operations: they must be distinct new non-symlink paths, outside the actual `--input-root`, and must not replace the case, changeset, source deck, source index, existing candidate, or existing history. The PPTX is serialized to a temporary file and reopened for checks before promotion. Origins and report JSON are written only after the guarded candidate succeeds; these are separate file operations, not a three-file transaction or an accepted-version registry advance.

Supported incremental operation kinds are `replace_text`, `replace_run_text`, `replace_paragraph`, `set_notes`, `set_shape_geometry`, `move_slide`, `add_slide`, and `delete_slide`. They are independent, typed operations—not wholesale slide reconstruction. Deletion additionally refuses unresolved internal slide links. New slides require a real audited layout, title/body slots, an explicit stable `new_slide_uid`, and source-bound numeric content when numbers are introduced.

### Supported text and notes

- `replace_text`: an audited plain, single-paragraph shape with at most one meaningful run; direct paragraph/run style is copied. Newlines intentionally create paragraphs with that copied style.
- `replace_run_text`: `old_text` must occur wholly and exactly once within one native run. Mixed runs are not flattened.
- `replace_paragraph`: explicit 1-based `paragraph_ordinal`; a mixed-run paragraph is preserved rather than rebuilt.
- All text replacements reject formulas, fields, alternate/embedded content, and non-text shapes through the plain-text guard.
- `set_notes`: explicit `expected_notes`, mode `append` or `replace`, and a nonempty new `body`; `allow_notes=true` is required. Multiple body placeholders are rejected. Omitting the operation preserves notes. Accessing `slide.notes_slide` here can create notes for an edit, unlike the read-only inventory.

Native diffs and edit reports retain before/after values, shapes, notes, operation IDs, kinds, reasons, and typed hashes. Literal quote agreement and numeric-token preservation do not establish scientific entailment.

### Normalized geometry

Geometry uses `box=[x,y,width,height]` in normalized slide coordinates, not `[left,top,right,bottom]`. Every number is in `[0,1]`, width/height are positive, and `x+width<=1`, `y+height<=1`. Native EMU conversion must still produce positive dimensions.

`set_shape_geometry` requires `allow_geometry=true` and supports only audited ordinary native `AUTO_SHAPE`, `TEXT_BOX`, `LINE`, `PICTURE`, and `PLACEHOLDER` shapes without complex embedded content. It changes position/extent, not scientific values or bitmap payloads.

Groups, OLE objects, charts, tables, media, formulas, SmartArt/diagram graphic data, controls, alternate content, and other complex objects are not general text/geometry edit targets. Preserve them through native graph copying or report an explicit unsupported-operation limit. Do not rasterize them merely to claim a successful edit.

### Preservation invariants

After saving, the edit path compares before/after native snapshots and rejects:

- logical slide XML, relationships, notes XML, or notes relationship changes on non-target slides;
- deletion or logical changes to preexisting slide masters, layouts, themes, or notes masters;
- changes to any preexisting binary/non-XML payload.

Raw XML serialization differences on otherwise preserved parts are listed separately. The invariants concern native package preservation, not scientific correctness or visual quality.

An integer layout must be a nonnegative, zero-based index within the real template bounds; negative numbers and Python-style negative indexing are rejected. A layout name must resolve to exactly one real target layout. The selected layout still needs adequate title/body slots for the requested new page.

## Audit the real template before adaptation

```bash
python3 scripts/audit_template.py \
  --template "$TARGET_TEMPLATE" \
  --out /app/work/audit/template-audit.json
```

The audit binds template path/SHA-256, dimensions, real layouts/placeholders, slide and notes inventory, protected master/theme hashes, and theme1 major/minor Latin font probes. `fc-match` family mismatches become `warnings`; missing title placeholders are recorded as `placeholder_limit_records`. Fonts, slot availability, and geometric bounds are not cross-machine fidelity guarantees.

Bind both the actual template and audit into `workflow_result.py` (not just one):

```bash
python3 scripts/workflow_result.py \
  --case /input/case.json \
  --plan /app/work/final-plan.json \
  --kind adapt \
  --deck "$CURRENT_DECK" \
  --native-report /app/work/adapt.report.json \
  --render /app/work/render/render_report.reviewed.json \
  --visual-review /app/work/render/visual-review.json \
  --template "$TARGET_TEMPLATE" \
  --template-audit /app/work/audit/template-audit.json \
  --output-dir /app/work/result-files \
  --out /app/work/result-files/result.json
```

Add the current sources, registry/context, all native reports in chain order, values, and other audits only when actually used. `--template` and `--template-audit` must occur together. Font warnings become explicit completion limits; the delivered audit is optional only when no such binding was supplied, and `finalize_delivery.py` then revalidates and copies it as `template-audit.json`.

## Full related-graph adaptation, with a bounded target master/layout

```bash
python3 scripts/native_adapt.py \
  --starting "$STARTING_DECK" \
  --starting-sha256 "$STARTING_SHA256" \
  --template "$TARGET_TEMPLATE" \
  --template-sha256 "$TARGET_TEMPLATE_SHA256" \
  --layout "$AUDITED_LAYOUT_INDEX_OR_UNIQUE_NAME" \
  --allow-template-slides \
  --out "$VERSIONS_ROOT/adapted-candidate.pptx" \
  --origins /app/work/adapt.origins.json \
  --report /app/work/adapt.report.json
```

Omit `--allow-template-slides` for a slide-free template. If the target already contains slides, omission is a hard rejection. Supplying it is explicit authorization to **preserve every preexisting target slide and append after it**, never authorization to delete or overwrite those slides.

Adaptation copies every real source slide in persisted `p:sldIdLst` order and recursively copies the reachable related OPC graph: slide XML and relationships, notes and backlinks, charts and embedded workbooks, images, media, OLE, diagrams, and other related parts. It is not a shape-tree deepcopy. Internal relationship IDs are remapped, including legacy `o:relid`; internal slide links follow copied parts. External targets remain literal and are never fetched. Binary payloads are checked byte-for-byte. Existing text runs, formulas, chart caches, and workbooks are not globally restyled.

The only inheritance substitutions are the explicitly selected target slide layout and target notes master. A source layout/master part is not copied as a substitute global master. The adapter deliberately requires one ordinary target slide-master relationship, an auditable layout mapping, and exactly one selected target layout (zero-based integer or exact unique audited name). Other multi-master/ambiguous mappings are rejected rather than globally guessed. Source notes can cause creation of one real target notes master when absent.

The verifier reloads the candidate, checks internal relationships and relationship attributes, compares text/notes/shape inventories, validates chart-workbook links and binary hashes, verifies notes backlinks/master inheritance, and confirms the selected target layout/master/theme identity. Unknown application-specific relationship types are copied and warned about, not claimed semantically validated.

Source and target dimensions may differ. Geometry is preserved rather than silently rescaled or reflowed, and that condition is a warning requiring rendered review. Preexisting target presentation XML, presentation relationships, and content types necessarily change to append copies; unrelated target parts are checked for preservation.

`--input-root` defaults to `/input`; pass the actual protected root if the runtime uses another layout. Starting deck and template hashes, real `.pptx`/`.json` extensions, three distinct destinations, non-symlink new paths, and exclusion of the protected root are checked before adaptation. Existing candidate/origin/report files are never silently replaced. Use fresh staging paths under `/app/work`. Candidate, origins and report are promoted separately rather than in one three-file transaction; a late filesystem failure therefore requires retaining the real failure record and rechecking hashes instead of asserting a completed set.

## Immutable-style version custody and rollback

Create the baseline in a path that does not yet exist:

```bash
python3 scripts/native_versions.py baseline \
  --source "$BASELINE_DECK" \
  --kind starting_deck \
  --versions-root "$VERSIONS_ROOT" \
  --out /app/work/audit/baseline.json
```

Use `--kind template` when the actual baseline is the target template. `v000-source/presentation.pptx` is an exact hash-verified copy, made mode `0444`; the original stays unchanged. Baseline UIDs become `starting_deck:<id>` or `template:<id>`.

Checkpoint each accepted candidate from inside that versions root:

```bash
python3 scripts/native_versions.py checkpoint \
  --versions-root "$VERSIONS_ROOT" \
  --candidate "$VERSIONS_ROOT/edited-candidate.pptx" \
  --reason "$CONCRETE_REVIEWED_CHANGE_REASON" \
  --origins-json /app/work/edit.origins.json \
  --report /app/work/audit/edit.checkpoint.json
```

The checkpoint verifies the current head deck and fresh snapshot before appending `vNNN-change/presentation.pptx`, `snapshot.json`, `diff.json`, and `record.json`, then advances `versions.json`. Equal bytes require the literal reason `no_change`; otherwise they are rejected. A record binds its `parent_version_id`, candidate/source and copied deck SHA-256, snapshot/diff paths, lineage, origins, reason, and time. Native edit/adapt reports additionally form a hash chain: an adaptation, if present, is first; each following edit's `source_sha256` must equal the previous candidate/output hash, and the last report must bind the current deck.

This is hash-linked ancestry and exact-byte custody, not a signed ledger. Mode `0444`, parent IDs, and hashes do not make a writable registry or filesystem cryptographically immutable against its owner. Retain the work root and verify records/snapshots rather than claiming tamper-proof storage.

### Rollback and view do not promote

```bash
python3 scripts/native_versions.py rollback \
  --registry "$VERSIONS_ROOT/versions.json" \
  --to-version v000-source \
  --out "$VERSIONS_ROOT/restored-candidate.pptx" \
  --report /app/work/audit/rollback.json

python3 scripts/native_versions.py view \
  --registry "$VERSIONS_ROOT/versions.json" \
  --version-id "$REVIEWED_VERSION_ID" \
  --input-root /input \
  --out /app/work/audit/selected-version-view.json
```

Rollback verifies the selected stored version, writes its exact bytes to a new PPTX candidate, and verifies the restored native snapshot. It does not reverse-edit XML, change registry head, or promote to delivery. To continue from restored bytes, explicitly checkpoint that candidate with a new reason and lineage. `view` validates the selected version and ancestry into a separate JSON selection view; it neither changes the original registry/head nor copies/promotes a PPTX. Neither operation certifies scientific content, visual quality, or delivery entitlement.
