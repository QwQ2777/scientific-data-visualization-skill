# Scientific Visualization Design, Encoding, Accessibility & Export Guide

This reference supplements `SKILL.md` with exact decision rules for chart
selection, perceptual encoding, colorblind/grayscale safety, typography, and
journal-ready export.

---

## 1. Chart Selection Matrix (Data Type × Analytical Goal)

| Analytical Goal | Data Structure | Recommended Chart | Rejected Anti-Pattern (Why) |
|---|---|---|---|
| **Group Distribution & Comparison** | 1 categorical (2–8 levels) × 1 continuous | `group_distribution`: Box/violin + jittered raw points + mean & explicit 95% CI / SD | Bar-of-means-only ("dynamite plot") hides bimodality, skewness, and outliers |
| **Small Sample Comparison ($n < 5$/group)** | 1 categorical × 1 continuous | Individual raw dot strip + horizontal median/mean bar (no boxplot/violin) | Boxplots or KDE violins fabricate smooth density from 2–4 points |
| **Continuous Association / Regression** | 2 continuous (+ optional categorical hue) | `scatter_regression`: Double-encoded hue + marker shape, OLS line + 95% CI band | Binned bar chart destroys continuous scale and creates arbitrary cutoffs |
| **Multivariate Correlations** | $\ge 3$ continuous variables | `correlation_heatmap`: Symmetric `RdBu_r` centered at 0 `[-1, 1]` with numeric labels | Rainbow/jet colormap creates false luminance boundaries |
| **Temporal Trend** | Datetime/ordered numeric × continuous | `time_series`: Line + double-encoded markers/linestyles + shaded uncertainty band | Side-by-side grouped bars obscure slope and temporal spacing |
| **Categorical Composition** | 2 categorical variables | `stacked_composition`: 100% stacked or grouped proportion bar with exact $n$ | Multiple pie charts rely on inaccurate human angle/area comparisons |
| **Zero-Anchored Counts / Totals** | 1 categorical × count/positive sum | `bar_comparison`: Bar strictly anchored at `0` + explicit error bars + `n` | Truncated y-axis (`ymin > 0`) exaggerates relative differences |
| **Statistical Assumption Diagnostics** | Regression residuals / group distributions | `residual_qq_diagnostics`: Residuals vs. Fitted + Normal Q-Q plot | Reporting parametric stats without visual diagnostic verification |

---

## 2. Colorblind-Safe & Grayscale-Safe Visual Encoding

1. **Categorical Palettes (Max 8 Hues)**:
   - **Okabe-Ito** (default): `#0072B2` (blue), `#E69F00` (orange), `#009E73` (bluish green), `#CC79A7` (reddish purple), `#56B4E9` (sky blue), `#D55E00` (vermillion), `#F0E442` (yellow), `#000000` (black).
   - **Paul Tol Muted**: `#332288`, `#88CCEE`, `#44AA99`, `#117733`, `#999933`, `#DDCC77`, `#CC6677`, `#882255`.
2. **Sequential & Diverging Palettes**:
   - Sequential: `viridis`, `cividis` (optimized for red-green & blue-yellow deficiency).
   - Diverging (centered at 0): `RdBu_r`, `PuOr_r`.
   - **Strictly forbidden**: `jet`, `rainbow`, `hsv`, `gist_rainbow`.
3. **Mandatory Double Encoding**:
   - Pair every categorical color with a distinct **marker shape** (`o`, `s`, `^`, `D`, `v`, `P`, `X`, `*`) and/or **line style** (`-`, `--`, `-.`, `:`) so printed grayscale figures and CVD readers distinguish every series unambiguously.
4. **High-Cardinality Guard**:
   - Never map $> 8$ categories to distinct hues in one panel. Automatically aggregate tail categories into `"Other (k levels)"`, switch to sorted horizontal dot/bar charts, or split into small-multiple facets.

---

## 3. Typography, Journal Sizing & Export Checklist

- **Physical width**: Set `figsize` directly in inches from exact millimeter targets (`inches = mm / 25.4`): Nature single 89 mm / double 183 mm; Science single 85 mm / double 175 mm; IEEE single 88.9 mm / double 181.6 mm.
- **Minimum readable font**: $\ge 7.0\text{ pt}$ (default $8$–$9\text{ pt}$) at final published width; bold uppercase panel letters (`A`, `B`, `C`) at $10$–$11\text{ pt}$.
- **Vector font embedding**: Always configure `pdf.fonttype = 42` (TrueType), `ps.fonttype = 42`, `svg.fonttype = 'none'`, and `axes.unicode_minus = False`.
- **CJK / Chinese support**: Probe installed fonts via `inspect_viz_input.py` and prepend the discovered CJK font ahead of `DejaVu Sans` whenever Chinese characters appear in column names, categories, titles, or captions.
- **Standalone caption requirements**: Every caption must independently state (1) what each panel (`A`, `B`, ...) shows, (2) exact sample sizes `n` (and any missing/duplicate/outlier handling), (3) units and axis scale (linear/log), (4) exact error-bar or band definition (`mean ± 95% CI`, `mean ± SD`, `median [IQR]`), and (5) statistical test + multiple-comparison adjustment + effect size when annotated.
