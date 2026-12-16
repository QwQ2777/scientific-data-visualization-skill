# Scientific Data Visualization Skill (`scientific-data-visualization`)

A reproducible, publication-grade scientific visualization Skill for Agent
workflows supporting CSV/TSV/JSON and read-only SQLite databases (`?mode=ro`),
journal column-width presets, colorblind- and grayscale-safe double encoding,
CJK/Unicode font discovery, multi-format vector/raster export, standalone
captions, and independent 10-invariant figure-to-data & accessibility auditing.

## Directory Layout

```text
.
├── SKILL.md                                     # Agent skill entrypoint & 6-phase playbook
├── SUBMISSION.md                                # Challenge submission statement (好任务 / 好作品 / 好效果)
├── README.md                                    # Quick-start & maintenance guide
├── references/
│   └── visualization_design_guide.md            # Chart selection matrix, CVD palettes & typography guide
├── scripts/
│   ├── inspect_viz_input.py                     # Phase 0: SQLite/CSV forensics, font discovery & chart recs
│   ├── viz_engine.py                            # Phase 2: Journal-preset multi-panel renderer & captioner
│   ├── verify_figure.py                         # Phase 3: Independent 10-invariant figure/DPI/CVD auditor
│   └── run_self_test.py                         # Offline SQLite/CSV, edge-case & tamper regression suite
├── templates/
│   ├── journal_presets.json                     # Nature/Science/IEEE/ACS/Report mm width & typography specs
│   ├── viz_spec_template.json                   # Reusable declarative multi-panel visualization spec
│   └── result_contract_template.json            # Structured output_contract & provenance template
└── examples/
    └── synthetic_viz_case/                      # Minimal synthetic walkthrough (ILLUSTRATIVE ONLY)
        ├── build_synthetic_db.py
        ├── synthetic_viz_data.csv
        ├── viz_spec.json
        ├── example_command.md
        └── expected_output_preview.md
```

## Requirements & Installation

- **Runtime**: Python 3.8+ with `matplotlib` and `numpy` (and optional `scipy`
  for exact statistical annotations), matching the `scientific-python` +
  `SQLite` container environment.
- **SQLite**: Uses built-in `sqlite3` in read-only URI mode (`?mode=ro`).

## Quick Verification (Synthetic Example)

```bash
python3 scripts/run_self_test.py
```

## Scope & Boundaries

- **Best suited for**: Distribution/group comparisons, scatter & OLS regression,
  correlation heatmaps, time series with uncertainty bands, 100% stacked
  compositions, zero-baseline bar comparisons, and journal-ready PDF/SVG/PNG
  exports.
- **Out of scope**: Experimental design, novel statistical method creation,
  manuscript prose writing, or manual raster retouching.
