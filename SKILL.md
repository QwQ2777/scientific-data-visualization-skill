---
name: scientific-data-visualization
description: >-
  Use this skill for publication-grade scientific data visualization from CSV,
  TSV, JSON, or read-only SQLite databases. Enforces data-first auditing
  (missingness, duplicates, outliers, wide/long structure, CJK/Unicode font
  discovery), principled chart-type selection with rejected anti-patterns,
  colorblind- and grayscale-safe double encoding (Okabe-Ito/Viridis/RdBu +
  marker/linestyle), explicit axis units and error-bar definitions (SD/SE/95%
  CI), journal column-width presets, vector PDF/SVG plus >=300 dpi PNG export,
  standalone publication captions, and independent 10-invariant figure-to-data
  and accessibility verification.
---

# Scientific Data Visualization & Publication-Grade Export Skill

Transform raw scientific tables and SQLite databases into **accurate,
accessible, submission-ready figures** with reproducible code, standalone
captions, and machine-verified figure-to-data consistency.

> **Core design principle**: A figure is a quantitative claim, not decoration.
> Never deliver prose like "use a bar chart" when real figures are required,
> never truncate bar baselines, never omit units or error-bar definitions,
> never rely on color alone (always double-encode for colorblind and grayscale
> readers), and verify every plotted summary, axis limit, DPI, and font against
> the source data before finalizing.

---

## 1. Scope & Non-Negotiable Visualization Guardrails

### In Scope
1. **Chart selection**: Recommend data- and goal-matched chart types
   (distribution, comparison, correlation/regression, trend, composition,
   diagnostics) with explicit rationale and rejected anti-patterns.
2. **Visual encoding**: Accurate position/length/color/shape/linestyle/faceting
   mappings; wide-to-long reshaping; high-cardinality protection (auto-group
   tail or facet); strict zero-baseline for bars; log-scale non-positive guards.
3. **Annotations & standalone captions**: Axis titles with exact units, sample
   sizes `n` per group/panel, explicit error-bar definition (`SD`, `SE`,
   `95% CI`, or `IQR`), statistical test + effect size + adjusted `p`, bold
   panel letters (`A`, `B`, `C`), colorbar titles/ranges, and self-contained
   captions readable without the main text.
4. **Readability & accessibility**: Journal column-width scaling (single-column
   85–89 mm, double-column 175–183 mm), minimum font size ≥ 7 pt, line width
   ≥ 0.6 pt, Okabe-Ito / Viridis / Cividis / RdBu_r palettes with marker/style
   double encoding, programmatic deuteranopia/protanopia/grayscale verification,
   and automatic CJK / Unicode font discovery (zero tofu `□□□` glyphs).
5. **Publication-grade export & provenance**: Simultaneous vector (`.pdf` with
   embedded TrueType `fonttype=42`, `.svg` editable text) + raster (`≥ 300 dpi`
   `.png`) + optional grayscale check preview, paired with `figure_manifest.json`,
   reproducible `viz_spec.json`, and 10-invariant verification.

### Out of Scope
- Experimental design, novel statistical method invention, full manuscript
  writing, or manual post-processing in Photoshop/Illustrator.

### Hard Integrity Rules
1. **Read-only `/input/`**: Snapshot raw inputs + SHA-256 to
   `/app/work/raw_snapshot/`; open SQLite files strictly via `?mode=ro`.
2. **Never fabricate data or silently alter source counts**: Audit missingness,
   exact duplicates, and outliers explicitly; log `n_raw` vs `n_plotted` in
   `figure_manifest.json` and the figure caption.
3. **Never emit unlabelled error bars or misleading axes**: Every error bar
   must explicitly state whether it shows `95% CI`, `SD`, `SE`, or `IQR`; bar
   charts must anchor at `0`; never use pie charts for unordered multi-group
   comparisons or bar-of-means-only ("dynamite plots") for continuous group
   distributions.
4. **Always verify binary outputs**: Run `scripts/verify_figure.py --strict` to
   independently validate PNG `IHDR`/`pHYs` DPI ≥ 300, PDF/SVG presence,
   figure-to-data numerical parity, colorblind/grayscale separation, and
   `result.json` `output_contract` compliance.

---

## 2. Runtime Paths & Bundled Toolkit

Locate `SKILL_DIR` at runtime (typically `/skills/weekly-skill`):

| Script / Resource | Purpose |
|---|---|
| `scripts/inspect_viz_input.py` | Phase 0: Inventories `/input/`, snapshots files + SHA-256, inspects CSV/TSV/JSON & read-only SQLite, detects wide/long tables, discovers installed CJK/Unicode fonts, and recommends chart types with rejected anti-patterns. |
| `scripts/viz_engine.py` | Phase 2: Renders single- or multi-panel publication figures (`group_distribution`, `scatter_regression`, `correlation_heatmap`, `time_series`, `bar_comparison`, `stacked_composition`, `residual_qq_diagnostics`) using journal presets, Okabe-Ito/Viridis/RdBu_r double-encoding, vector PDF/SVG + ≥300 dpi PNG + grayscale preview, `figure_manifest.json`, and `captions.md`. |
| `scripts/verify_figure.py` | Phase 3: Independently audits 10 hard invariants (`V1`–`V10`): source-to-figure `n` parity, recomputed stats parity, zero clipping & bar zero-baseline, annotation/caption completeness, simulated colorblind/grayscale legibility, PNG binary DPI ≥ 300 & vector PDF/SVG headers, typography/CJK compliance, non-blank image check, `result.json` contract, and reproducibility manifest. |
| `templates/journal_presets.json` | Physical column widths (mm), minimum font sizes, line widths, and DPI defaults for Nature, Science, IEEE, ACS, and General Report formats. |
| `templates/viz_spec_template.json` | Reusable declarative multi-panel visualization spec template. |
| `templates/result_contract_template.json` | Reference `/app/output/result.json` provenance & contract template. |
| `references/visualization_design_guide.md` | Chart selection matrix, encoding rules, colorblind/grayscale palettes, typography/CJK guidelines, and failure anti-patterns. |
| `examples/synthetic_viz_case/` | Minimal **synthetic** SQLite + CSV multi-panel walkthrough (illustrative only; never treat as formal test data). |

---

## 3. Budget-Aware 6-Phase Execution Playbook (64 Requests / 900s)

### Phase 0 — Input, SQLite, Schema & Font Forensics (Requests 1–4)
1. Read `/input/case.json` (`case_id`, `output_contract`), `task.md`, and
   `environment/resources.yaml`.
2. Run the visualization forensic inspector:
   ```bash
   python3 "${SKILL_DIR}/scripts/inspect_viz_input.py" \
     --input-dir /input \
     --work-dir /app/work \
     --case-json /input/case.json
   ```
3. Review `/app/work/inspection_report.json`: data types, SQLite tables & unit
   metadata, missing/duplicate/outlier counts, wide vs. long layout, available
   CJK/Latin fonts, and recommended chart families.

### Phase 1 — Declarative Figure Design (`viz_spec.json`) (Requests 5–14)
1. Consult `templates/journal_presets.json`, `templates/viz_spec_template.json`,
   and `references/visualization_design_guide.md`.
2. Author `/app/work/viz_spec.json` specifying:
   - `source` (CSV/TSV/JSON or read-only SQLite query) + optional `melt` if wide.
   - `journal_preset` (`nature_single`, `nature_double`, `science_double`,
     `ieee_single`, `report_wide`, etc.), `dpi` (≥ 300), `formats` (`["png", "pdf", "svg"]`), `emit_grayscale_preview: true`.
   - `units`: exact column units from dictionary/metadata.
   - `panels`: one or more panels (`panel_id: "A"`, `"B"`, ...), each declaring
     `chart_type`, mapped variables, `error_bar_type` (`"ci95"`, `"sd"`, `"se"`,
     or `"iqr"`), `annotate_stats`, `palette` (`"okabe_ito"`, `"tol_muted"`,
     `"viridis"`, `"cividis"`, `"rdbu_r"`), axis scales, and rationale (`selection_rationale`, `rejected_alternatives`).

### Phase 2 — Publication Rendering & Early Checkpoint (Requests 15–28)
1. Execute the rendering engine:
   ```bash
   python3 "${SKILL_DIR}/scripts/viz_engine.py" \
     --spec /app/work/viz_spec.json \
     --out-dir /app/output \
     --work-dir /app/work
   ```
   *(If a case requires custom domain-specific panels beyond the built-in panel
   types, import the theme, palette, font resolver, and export helpers from
   `viz_engine.py` into a clean `/app/work/plot_case.py` script and emit the
   same `figure_manifest.json` schema so `verify_figure.py` audits it!)*
2. Immediately write an honest initial `/app/output/result.json` containing
   `case_id`, **every** `output_contract` field, `status`, `sources`,
   `uncertainty`, `change_records`, generated figure paths (PNG/PDF/SVG),
   standalone captions, and chart-selection rationale.

### Phase 3 — Independent 10-Invariant Verification (Requests 29–42)
1. Run the figure-to-data and accessibility auditor:
   ```bash
   python3 "${SKILL_DIR}/scripts/verify_figure.py" \
     --output-dir /app/output \
     --work-dir /app/work \
     --case-json /input/case.json \
     --require-result-json \
     --strict
   ```
2. Fix any flagged issue (DPI < 300, missing unit/error-bar label, clipped data,
   rainbow palette, insufficient colorblind/grayscale separation, missing CJK
   font, missing `output_contract` key) and re-run until `10/10 PASS`.

### Phase 4 — Visual Self-Inspection & Refinement (Requests 43–52)
1. Inspect the generated `.png` and `*_grayscale_preview.png` visually (if
   multimodal vision is available) or verify bounding-box/layout margins to
   ensure zero overlapping tick labels, zero legend collisions, clean panel
   alignment (`A`, `B`, `C`), and clear readability at target journal width.

### Phase 5 — Final Provenance & Handoff (Requests 53–58)
1. Confirm `/input/` is untouched, all requested figures (`.png`, `.pdf`,
   `.svg`), plotting script/spec, `captions.md`, `figure_manifest.json`,
   `verification_report.json`, and `result.json` exist in `/app/output/`.

---

## 4. Edge-Case & Failure-Handling Matrix

| Edge Case / Failure Mode | Required Detection & Handling |
|---|---|
| **Missing values / outliers / duplicates** | Audit explicitly before plotting; never coerce missing to `0`; report exact `n_plotted` & `n_missing` per group in labels and caption; retain outliers visibly on raw-point overlay rather than hiding behind bar charts. |
| **Small sample size ($n < 3$ per group)** | Skip boxplot/violin density distortion and plot individual raw data points with horizontal mean/median bar + explicit small-`n` warning in caption and `exceptions.json`. |
| **Too many categories (> 8 for hue / > 15 on x-axis)** | Never cram > 8 colors onto one legend. Auto-group tail categories into `"Other (k levels)"` or switch to horizontal sorted dot/bar layout or small-multiple facets and log `high_cardinality_handled`. |
| **Chinese / CJK labels or Unicode symbols (`μ`, `±`, `°C`, `−`)** | Auto-discover installed CJK fonts (`Noto Sans CJK`, `WenQuanYi`, `SimHei`, `Microsoft YaHei`, `PingFang`, `Source Han Sans`) via `matplotlib.font_manager`; set `axes.unicode_minus = False`. If no CJK font is installed, log `cjk_font_missing_fallback` in `exceptions.json` and `uncertainty`. |
| **Log-scale axis with $\le 0$ values** | Never silently drop or crash on `<= 0` under log transform. Detect non-positive values upfront, switch to linear or symlog scale with explicit tick note (or filter strictly per workorder and log exact count omitted). |
| **Font embedding / export / permission error** | Catch export errors per format (`png`, `pdf`, `svg`), record exact failure in `exceptions.json` and `result.json` (`status: "partial"`), never fabricate missing image artifacts. |
| **SQLite DB failure / mixed field types** | Connect strictly read-only (`?mode=ro`); catch `sqlite3.Error` cleanly; report exact SQL error and fall back to verified CSV snapshot if available. |

---

## 5. Additional Resources in This Skill

- Chart selection & accessibility guide: [references/visualization_design_guide.md](./references/visualization_design_guide.md)
- Journal column-width & typography presets: [templates/journal_presets.json](./templates/journal_presets.json)
- Declarative visualization spec template: [templates/viz_spec_template.json](./templates/viz_spec_template.json)
- Output contract template: [templates/result_contract_template.json](./templates/result_contract_template.json)
- Minimal synthetic walkthrough (example only): [examples/synthetic_viz_case/example_command.md](./examples/synthetic_viz_case/example_command.md)
