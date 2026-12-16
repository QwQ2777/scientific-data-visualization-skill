# Minimal Invocation Example (SYNTHETIC EXAMPLE ONLY)

> **Important Notice**: Everything in `examples/synthetic_viz_case/` is a
> **synthetic minimal example** created solely to demonstrate the Skill
> interface, journal-grade multi-panel export, and 10-invariant audit. It is
> **NOT** a formal benchmark case or pre-computed formal answer.

## Step-by-Step Invocation (from Skill root `SKILL_DIR`)

```bash
# 1. Inspect input files, SQLite schemas, fonts, and chart recommendations
python3 scripts/inspect_viz_input.py \
  --input-dir examples/synthetic_viz_case \
  --work-dir /tmp/viz_demo_work

# 2. Render 4-panel Nature Double-Column figure (PNG 300 dpi + PDF + SVG + grayscale preview + captions)
python3 scripts/viz_engine.py \
  --spec examples/synthetic_viz_case/viz_spec.json \
  --out-dir /tmp/viz_demo_out \
  --work-dir /tmp/viz_demo_work

# 3. Independently verify all 10 figure-to-data, binary DPI & accessibility invariants
python3 scripts/verify_figure.py \
  --output-dir /tmp/viz_demo_out \
  --work-dir /tmp/viz_demo_work \
  --strict
```

## Full Automated Self-Test Suite

```bash
python3 scripts/run_self_test.py
```

See [expected_output_preview.md](./expected_output_preview.md) for an
illustrative output summary from this synthetic walkthrough.
