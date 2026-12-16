#!/usr/bin/env python3
"""Publication-Grade Scientific Data Visualization Engine.

Reads CSV/TSV/JSON or read-only SQLite (?mode=ro), optionally melts wide tables,
enforces journal column-width & typography presets, uses colorblind-safe and
grayscale-safe double encoding (Okabe-Ito / Tol / Viridis / Cividis / RdBu_r +
markers/linestyles/hatches), auto-resolves CJK fonts, exports vector PDF/SVG +
>=300 dpi PNG + Rec.709 grayscale preview, and writes element-level
figure_manifest.json + standalone captions.md for independent auditing.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import random
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ENGINE_VERSION = "1.0.0"
SKILL_ROOT = Path(__file__).resolve().parent.parent

PALETTES: Dict[str, List[str]] = {
    "okabe_ito": ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#000000"],
    "tol_muted": ["#332288", "#88CCEE", "#44AA99", "#117733", "#999933", "#DDCC77", "#CC6677", "#882255"],
}
FORBIDDEN_CMAPS = {"jet", "rainbow", "hsv", "gist_rainbow", "nipy_spectral"}
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "*"]
LINESTYLES = ["-", "--", "-.", ":", (0, (5, 2)), (0, (3, 1, 1, 1)), (0, (1, 1)), (0, (5, 1, 1, 1))]
HATCHES = ["", "//", "\\\\", "..", "xx", "++", "--", "oo"]

MISSING_TOKENS = {
    "", "na", "n/a", "nan", "null", "none", "nr", "not reported",
    "not available", "missing", "-", "--", "—", "?", "nd", "n.d.",
}
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
PREFERRED_CJK_FONTS = [
    "Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC", "Source Han Sans CN",
    "WenQuanYi Zen Hei", "WenQuanYi Micro Hei", "Microsoft YaHei", "SimHei",
    "PingFang SC", "Hiragino Sans GB", "Droid Sans Fallback", "Arial Unicode MS",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def percentile_lin(s: Sequence[float], q: float) -> float:
    n = len(s)
    if n == 0:
        return math.nan
    if n == 1:
        return float(s[0])
    pos = q * (n - 1)
    lo, hi = int(math.floor(pos)), int(math.ceil(pos))
    return float(s[lo] if lo == hi else s[lo] + (pos - lo) * (s[hi] - s[lo]))


def rankdata_avg(vals: Sequence[float]) -> List[float]:
    idx = sorted(range(len(vals)), key=lambda i: vals[i])
    ranks = [0.0] * len(vals)
    i = 0
    while i < len(vals):
        j = i
        while j + 1 < len(vals) and vals[idx[j + 1]] == vals[idx[i]]:
            j += 1
        r = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[idx[k]] = r
        i = j + 1
    return ranks


def compute_basic_stats(vals: Sequence[float], error_bar_type: str = "ci95") -> Dict[str, Any]:
    n = len(vals)
    if n == 0:
        return {"n": 0, "mean": None, "sd": None, "se": None, "median": None, "q1": None, "q3": None, "iqr": None, "err_lo": None, "err_hi": None}
    s = sorted(vals)
    m = sum(s) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in s) / (n - 1)) if n > 1 else 0.0
    se = sd / math.sqrt(n) if n > 1 else 0.0
    q1 = percentile_lin(s, 0.25)
    med = percentile_lin(s, 0.50)
    q3 = percentile_lin(s, 0.75)

    # Exact t critical via scipy if available, else accurate approximation
    t_crit = 1.959964
    if n > 1:
        try:
            from scipy import stats as sp_stats  # type: ignore
            t_crit = float(sp_stats.t.ppf(0.975, n - 1))
        except Exception:
            df = n - 1
            t_crit = 1.959964 + 2.372 / max(df, 1) + 2.82 / max(df * df, 1)

    eb = error_bar_type.lower()
    if eb == "sd":
        err_lo, err_hi = m - sd, m + sd
    elif eb == "se":
        err_lo, err_hi = m - se, m + se
    elif eb == "iqr":
        err_lo, err_hi = q1, q3
    else:
        err_lo, err_hi = m - t_crit * se, m + t_crit * se

    return {
        "n": n,
        "mean": round(m, 6),
        "sd": round(sd, 6),
        "se": round(se, 6),
        "median": round(med, 6),
        "q1": round(q1, 6),
        "q3": round(q3, 6),
        "iqr": round(q3 - q1, 6),
        "min": round(s[0], 6),
        "max": round(s[-1], 6),
        "error_bar_type": eb,
        "err_lo": round(err_lo, 6),
        "err_hi": round(err_hi, 6),
    }


def error_bar_label(eb_type: str) -> str:
    return {
        "ci95": "mean ± 95% CI",
        "sd": "mean ± SD",
        "se": "mean ± SE",
        "iqr": "median [IQR]",
    }.get(eb_type.lower(), eb_type)


def load_journal_preset(name: str) -> Dict[str, Any]:
    preset_file = SKILL_ROOT / "templates" / "journal_presets.json"
    if preset_file.exists():
        presets = json.loads(preset_file.read_text(encoding="utf-8")).get("presets", {})
        if name in presets:
            return dict(presets[name])
    return {
        "journal": "Default Scientific Figure",
        "width_mm": 175.0,
        "max_height_mm": 220.0,
        "default_aspect": 0.58,
        "min_font_pt": 7.0,
        "base_font_pt": 8.5,
        "title_font_pt": 9.5,
        "panel_label_pt": 11.0,
        "line_width_pt": 0.9,
        "axis_line_width_pt": 0.8,
        "dpi": 300,
    }


def load_source(source_cfg: Dict[str, Any], exceptions: List[Dict[str, Any]]) -> Tuple[List[str], List[Dict[str, Any]], Dict[str, Any]]:
    stype = source_cfg.get("type", "csv").lower()
    meta: Dict[str, Any] = {"source_type": stype}

    if stype == "sqlite":
        db_path = Path(source_cfg["db_path"])
        meta["db_path"] = str(db_path)
        meta["sha256"] = sha256_file(db_path)
        query = source_cfg.get("query") or f'SELECT * FROM "{source_cfg["table"].replace(chr(34), chr(34)*2)}"'
        meta["sql_query"] = query
        uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=10.0)
        try:
            cur = conn.cursor()
            cur.execute(query)
            headers = [d[0] for d in cur.description or []]
            raw_rows = [{headers[i]: row[i] for i in range(len(headers))} for row in cur.fetchall()]
        finally:
            conn.close()
    else:
        fpath = Path(source_cfg["path"])
        meta["path"] = str(fpath)
        meta["sha256"] = sha256_file(fpath)
        raw_bytes = fpath.read_bytes()
        text = ""
        for enc in ("utf-8-sig", "utf-8", "gb18030", "cp1252", "latin-1"):
            try:
                text = raw_bytes.decode(enc)
                meta["encoding"] = enc
                break
            except UnicodeDecodeError:
                continue
        if stype in ("json", "jsonl"):
            raw_rows = json.loads(text) if stype == "json" else [json.loads(ln) for ln in text.splitlines() if ln.strip()]
            headers = list(dict.fromkeys(k for r in raw_rows if isinstance(r, dict) for k in r.keys()))
        else:
            delim = source_cfg.get("delimiter") or ("\t" if stype == "tsv" or fpath.suffix.lower() in (".tsv", ".tab") else ",")
            reader = csv.DictReader(io.StringIO(text.replace("\x00", "")), delimiter=delim)
            headers = list(reader.fieldnames or [])
            raw_rows = [dict(r) for r in reader if any((v or "").strip() for v in r.values())]

    # Optional wide-to-long melt
    melt = source_cfg.get("melt")
    if melt:
        id_vars = list(melt.get("id_vars") or [])
        val_vars = list(melt["value_vars"])
        var_name = melt.get("var_name", "variable")
        val_name = melt.get("value_name", "value")
        melted = []
        for r in raw_rows:
            for vv in val_vars:
                nr = {iv: r.get(iv) for iv in id_vars}
                nr[var_name] = vv
                nr[val_name] = r.get(vv)
                melted.append(nr)
        raw_rows = melted
        headers = id_vars + [var_name, val_name]
        meta["melted_from_wide"] = {"value_vars": val_vars, "var_name": var_name, "value_name": val_name}

    num_cols = set(source_cfg.get("numeric_columns") or [])
    cat_cols = set(source_cfg.get("categorical_columns") or [])
    parsed: List[Dict[str, Any]] = []
    for r in raw_rows:
        out_r: Dict[str, Any] = {}
        for h in headers:
            v = r.get(h)
            if v is None:
                out_r[h] = None
                continue
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                out_r[h] = float(v) if math.isfinite(v) else None
                continue
            s = str(v).strip()
            if s.lower() in MISSING_TOKENS:
                out_r[h] = None
                continue
            if h in num_cols:
                try:
                    fv = float(s.replace(",", "").replace("−", "-"))
                    out_r[h] = fv if math.isfinite(fv) else None
                except ValueError:
                    out_r[h] = None
            elif h in cat_cols:
                out_r[h] = s
            else:
                try:
                    fv = float(s.replace(",", "").replace("−", "-"))
                    out_r[h] = fv if math.isfinite(fv) else s
                except ValueError:
                    out_r[h] = s
        parsed.append(out_r)
    return headers, parsed, meta


def configure_fonts(plt_mod, fm_mod, needs_cjk: bool, preset: Dict[str, Any], exceptions: List[Dict[str, Any]]) -> Dict[str, Any]:
    installed = {f.name for f in fm_mod.fontManager.ttflist}
    latin = next((n for n in ("DejaVu Sans", "Liberation Sans", "Arial", "Helvetica") if n in installed), "DejaVu Sans")
    cjk = next((n for n in PREFERRED_CJK_FONTS if n in installed), None)
    if cjk is None:
        cjk = next(
            (n for n in sorted(installed) if any(k in n.lower() for k in ("cjk", "han", "wenquanyi", "yahei", "simhei", "pingfang"))),
            None,
        )
    font_chain = [cjk, latin, "DejaVu Sans"] if (needs_cjk and cjk) else [latin, "DejaVu Sans"]
    font_chain = [f for f in dict.fromkeys(font_chain) if f]
    if needs_cjk and not cjk:
        exceptions.append({
            "exception_type": "cjk_font_missing_fallback",
            "severity": "warning",
            "detail": "CJK characters detected in figure labels/data, but no CJK font was found; falling back to Latin sans-serif.",
        })

    plt_mod.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": font_chain,
        "font.size": preset["base_font_pt"],
        "axes.titlesize": preset["title_font_pt"],
        "axes.labelsize": preset["base_font_pt"],
        "xtick.labelsize": max(preset["min_font_pt"], preset["base_font_pt"] - 0.5),
        "ytick.labelsize": max(preset["min_font_pt"], preset["base_font_pt"] - 0.5),
        "legend.fontsize": max(preset["min_font_pt"], preset["base_font_pt"] - 0.5),
        "axes.linewidth": preset["axis_line_width_pt"],
        "lines.linewidth": preset["line_width_pt"],
        "axes.unicode_minus": False,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "svg.fonttype": "none",
        "savefig.bbox": "tight",
        "savefig.pad_inches": 0.08,
    })
    return {"needs_cjk": needs_cjk, "cjk_font_bound": cjk, "font_chain": font_chain, "min_font_pt": preset["min_font_pt"]}


def collapse_high_cardinality(vals: List[str], max_cats: int, panel_id: str, field: str, exceptions: List[Dict[str, Any]]) -> Tuple[List[str], List[str]]:
    counts = Counter(vals)
    if len(counts) <= max_cats:
        return vals, sorted(counts.keys())
    top_k = [k for k, _ in counts.most_common(max_cats - 1)]
    other_cnt = len(counts) - (max_cats - 1)
    other_lbl = f"Other ({other_cnt})"
    mapped = [v if v in top_k else other_lbl for v in vals]
    exceptions.append({
        "exception_type": "high_cardinality_handled",
        "severity": "info",
        "panel_id": panel_id,
        "field": field,
        "original_levels": len(counts),
        "collapsed_to": max_cats,
        "detail": f"Field '{field}' had {len(counts)} levels (> {max_cats}); grouped tail into '{other_lbl}' for legibility.",
    })
    return mapped, top_k + [other_lbl]


def quick_group_stats_annotation(groups_data: List[List[float]]) -> Dict[str, Any]:
    """Compute non-parametric omnibus/2-group test annotation for figure display."""
    k = len(groups_data)
    if k < 2 or any(len(g) < 2 for g in groups_data):
        return {"test": "skipped_small_n", "label": "n < 2 in >=1 group"}
    try:
        from scipy import stats as sp_stats  # type: ignore
        if k == 2:
            u, p = sp_stats.mannwhitneyu(groups_data[0], groups_data[1], alternative="two-sided")
            p_str = f"{p:.2e}" if p < 1e-3 else f"{p:.4f}"
            return {"test": "mann_whitney_u", "statistic": round(float(u), 4), "p_value": float(p), "label": f"Mann-Whitney U, p = {p_str}"}
        h, p = sp_stats.kruskal(*groups_data)
        n_tot = sum(len(g) for g in groups_data)
        eta_h2 = max(0.0, (float(h) - k + 1.0) / max(1, n_tot - k))
        p_str = f"{p:.2e}" if p < 1e-3 else f"{p:.4f}"
        return {
            "test": "kruskal_wallis",
            "statistic_h": round(float(h), 4),
            "df": k - 1,
            "p_value": float(p),
            "eta_h_squared": round(eta_h2, 4),
            "label": f"Kruskal-Wallis H = {h:.2f}, p = {p_str}, " + r"$\eta^2_H$" + f" = {eta_h2:.2f}",
        }
    except Exception:
        return {"test": "descriptive_only", "label": f"k = {k} groups"}


def compute_corr_ols(xs: List[float], ys: List[float]) -> Dict[str, Any]:
    n = len(xs)
    if n < 3:
        return {"n": n, "status": "insufficient_n"}
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    if sxx <= 0 or syy <= 0:
        return {"n": n, "status": "zero_variance"}
    r = max(-1.0, min(1.0, sxy / math.sqrt(sxx * syy)))
    slope = sxy / sxx
    intercept = my - slope * mx
    rx, ry = rankdata_avg(xs), rankdata_avg(ys)
    mrx, mry = sum(rx) / n, sum(ry) / n
    rho_den = math.sqrt(sum((a - mrx) ** 2 for a in rx) * sum((b - mry) ** 2 for b in ry))
    rho = sum((a - mrx) * (b - mry) for a, b in zip(rx, ry)) / rho_den if rho_den > 0 else 0.0
    p_r = None
    try:
        from scipy import stats as sp_stats  # type: ignore
        _, p_r = sp_stats.pearsonr(xs, ys)
        p_r = float(p_r)
    except Exception:
        pass
    p_str = (f"{p_r:.2e}" if p_r < 1e-3 else f"{p_r:.4f}") if p_r is not None else "n/a"
    return {
        "n": n,
        "status": "ok",
        "slope": round(slope, 6),
        "intercept": round(intercept, 6),
        "pearson_r": round(r, 6),
        "r_squared": round(r * r, 6),
        "spearman_rho": round(rho, 6),
        "p_pearson": p_r,
        "label": f"r = {r:.2f} (R² = {r*r:.2f}), ρ = {rho:.2f}, p = {p_str}, n = {n}",
    }


def make_grayscale_preview(png_path: Path, out_gray_path: Path) -> bool:
    """Create a Rec.709 luminance grayscale preview PNG to verify print legibility."""
    try:
        import matplotlib.image as mpimg  # type: ignore
        import numpy as np  # type: ignore

        img = mpimg.imread(str(png_path))
        rgb = img[..., :3].astype(float)
        if rgb.max() > 1.0:
            rgb = rgb / 255.0
        lum = 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]
        gray_rgb = np.stack([lum, lum, lum], axis=-1)
        mpimg.imsave(str(out_gray_path), np.clip(gray_rgb, 0.0, 1.0))
        return True
    except Exception:
        return False


def render_figure(spec_path: Path, out_dir: Path, work_dir: Path) -> Dict[str, Any]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.font_manager as fm  # type: ignore
    import matplotlib.pyplot as plt  # type: ignore
    import numpy as np  # type: ignore

    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    fig_id = spec.get("figure_id", "fig1_main")
    seed = int(spec.get("seed", 42))
    rng = random.Random(seed)
    units: Dict[str, str] = spec.get("units") or {}
    exceptions: List[Dict[str, Any]] = []

    preset_name = spec.get("journal_preset", "nature_double")
    preset = load_journal_preset(preset_name)
    dpi = max(300, int(spec.get("dpi", preset.get("dpi", 300))))
    if int(spec.get("dpi", dpi)) < 300:
        exceptions.append({"exception_type": "dpi_enforced_to_300", "severity": "warning", "detail": "Requested DPI < 300; upgraded to 300 dpi for publication quality."})

    headers, rows, source_meta = load_source(spec["source"], exceptions)

    # Duplicate note
    sigs = [tuple(r.get(h) for h in headers) for r in rows]
    dup_extra = len(sigs) - len(set(sigs))
    dup_policy = (spec.get("preprocessing") or {}).get("duplicate_policy", "keep_all_with_note")
    if dup_policy == "deduplicate_exact" and dup_extra > 0:
        seen = set()
        deduped = []
        for r, sg in zip(rows, sigs):
            if sg not in seen:
                seen.add(sg)
                deduped.append(r)
        rows = deduped
        exceptions.append({"exception_type": "exact_duplicates_removed", "severity": "info", "count": dup_extra})
    elif dup_extra > 0:
        exceptions.append({"exception_type": "exact_duplicates_retained", "severity": "info", "count": dup_extra, "detail": f"Retained {dup_extra} exact duplicate row(s) per policy='{dup_policy}'."})

    # Save exact plotted dataset snapshot for independent verification
    plotted_csv = work_dir / "plotted_dataset.csv"
    with plotted_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=headers)
        w.writeheader()
        for r in rows:
            w.writerow({h: "" if r.get(h) is None else r.get(h) for h in headers})

    # Detect whether any CJK characters appear in spec or data
    spec_blob = json.dumps(spec, ensure_ascii=False)
    needs_cjk = bool(CJK_RE.search(spec_blob)) or any(CJK_RE.search(str(h)) for h in headers) or any(
        CJK_RE.search(str(r.get(h, ""))) for r in rows[:200] for h in headers
    )
    font_meta = configure_fonts(plt, fm, needs_cjk, preset, exceptions)

    panels_spec = spec.get("panels") or []
    layout = spec.get("layout") or {}
    n_panels = max(1, len(panels_spec))
    n_cols = int(layout.get("cols", min(2, n_panels)))
    n_rows = int(layout.get("rows", math.ceil(n_panels / n_cols)))
    width_mm = float(layout.get("width_mm", preset["width_mm"]))
    height_mm = float(layout.get("height_mm", min(preset["max_height_mm"], width_mm * preset["default_aspect"] * (n_rows / max(1, n_cols / 1.8)))))
    fig_w_in, fig_h_in = width_mm / 25.4, height_mm / 25.4

    fig, axes_grid = plt.subplots(n_rows, n_cols, figsize=(fig_w_in, fig_h_in), dpi=dpi, squeeze=False)
    axes_flat = [axes_grid[r][c] for r in range(n_rows) for c in range(n_cols)]

    panel_manifests: List[Dict[str, Any]] = []
    caption_parts: List[str] = []

    def axis_label(col: str, override: Optional[str] = None) -> str:
        if override:
            return override
        u = units.get(col)
        return f"{col} ({u})" if u else col

    for p_idx, pcfg in enumerate(panels_spec):
        ax = axes_flat[p_idx]
        pid = pcfg.get("panel_id", chr(ord("A") + p_idx))
        ctype = pcfg["chart_type"]
        pal_name = pcfg.get("palette", "okabe_ito")
        if pal_name.lower() in FORBIDDEN_CMAPS:
            exceptions.append({"exception_type": "forbidden_colormap_replaced", "severity": "warning", "panel_id": pid, "detail": f"Replaced '{pal_name}' with colorblind-safe 'okabe_ito'."})
            pal_name = "okabe_ito"
        colors = PALETTES.get(pal_name, PALETTES["okabe_ito"])

        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

        p_man: Dict[str, Any] = {
            "panel_id": pid,
            "chart_type": ctype,
            "title": pcfg.get("title", ""),
            "palette_name": pal_name,
            "colors_used": [],
            "markers_used": [],
            "linestyles_used": [],
            "double_encoded": False,
            "selection_rationale": pcfg.get("selection_rationale", ""),
            "rejected_alternatives": pcfg.get("rejected_alternatives", []),
        }

        if ctype == "group_distribution":
            x_col, y_col = pcfg["x"], pcfg["y"]
            eb_type = pcfg.get("error_bar_type", "ci95")
            raw_pairs = [(str(r[x_col]).strip(), float(r[y_col])) for r in rows if r.get(x_col) is not None and str(r[x_col]).strip() != "" and isinstance(r.get(y_col), (int, float))]
            n_missing = len(rows) - len(raw_pairs)
            xs_raw = [a for a, _ in raw_pairs]
            xs_mapped, grp_order = collapse_high_cardinality(xs_raw, int(pcfg.get("max_categories", 8)), pid, x_col, exceptions)
            if pcfg.get("order"):
                grp_order = [g for g in pcfg["order"] if g in set(xs_mapped)]
            by_g: Dict[str, List[float]] = defaultdict(list)
            for g, yv in zip(xs_mapped, [b for _, b in raw_pairs]):
                by_g[g].append(yv)

            g_stats = {}
            all_y = []
            for gi, g in enumerate(grp_order):
                vals = by_g[g]
                all_y.extend(vals)
                st = compute_basic_stats(vals, eb_type)
                g_stats[g] = st
                col_hex = colors[gi % len(colors)]
                mk = MARKERS[gi % len(MARKERS)]
                p_man["colors_used"].append(col_hex)
                p_man["markers_used"].append(mk)

                pos = gi + 1
                if len(vals) >= 4:
                    bp = ax.boxplot(
                        [vals], positions=[pos], widths=0.40, patch_artist=True, showfliers=False,
                        medianprops={"color": "#111111", "linewidth": 1.3},
                        boxprops={"facecolor": col_hex, "alpha": 0.25, "edgecolor": col_hex, "linewidth": 0.9},
                        whiskerprops={"color": col_hex, "linewidth": 0.9},
                        capprops={"color": col_hex, "linewidth": 0.9},
                    )
                else:
                    exceptions.append({"exception_type": "small_n_group_strip_mode", "severity": "info", "panel_id": pid, "group": g, "n": len(vals)})
                if pcfg.get("show_raw_points", True) or len(vals) < 4:
                    jx = [pos + rng.uniform(-0.13, 0.13) for _ in vals]
                    ax.scatter(jx, vals, color=col_hex, marker=mk, s=16, alpha=0.65, edgecolors="white", linewidths=0.3, zorder=3)
                if st["mean"] is not None and st["err_lo"] is not None and st["err_hi"] is not None:
                    center = st["median"] if eb_type == "iqr" else st["mean"]
                    ax.errorbar(
                        pos + 0.24, center,
                        yerr=[[max(0.0, center - st["err_lo"])], [max(0.0, st["err_hi"] - center)]],
                        fmt=mk, color=col_hex, markeredgecolor="#111111", markeredgewidth=0.6,
                        markersize=5, capsize=3, linewidth=1.1, zorder=4,
                    )

            ax.set_xticks(range(1, len(grp_order) + 1))
            ax.set_xticklabels([f"{g}\n(n={len(by_g[g])})" for g in grp_order])
            xl = axis_label(x_col, pcfg.get("x_label"))
            yl = axis_label(y_col, pcfg.get("y_label"))
            ax.set_xlabel(xl)
            ax.set_ylabel(yl)
            ax.grid(axis="y", alpha=0.25, linestyle="--", linewidth=0.5)

            stat_note = None
            if pcfg.get("annotate_stats", True):
                stat_note = quick_group_stats_annotation([by_g[g] for g in grp_order])
                ax.text(0.02, 0.97, stat_note["label"], transform=ax.transAxes, va="top", ha="left",
                        fontsize=max(preset["min_font_pt"], preset["base_font_pt"] - 0.8),
                        bbox={"boxstyle": "round,pad=0.25", "facecolor": "white", "alpha": 0.85, "edgecolor": "#cccccc"})

            # Pad y-limits cleanly to guarantee zero clipping
            if all_y:
                y_lo_data = min(all_y + [s["err_lo"] for s in g_stats.values() if s["err_lo"] is not None])
                y_hi_data = max(all_y + [s["err_hi"] for s in g_stats.values() if s["err_hi"] is not None])
                span = max(1e-6, y_hi_data - y_lo_data)
                ax.set_ylim(y_lo_data - 0.08 * span, y_hi_data + 0.18 * span)

            p_man.update({
                "x_col": x_col, "y_col": y_col, "x_label": xl, "y_label": yl,
                "y_unit": units.get(y_col), "error_bar_definition": error_bar_label(eb_type),
                "double_encoded": True,
                "plotted_n_total": len(raw_pairs), "missing_omitted": n_missing,
                "group_stats": g_stats, "stats_annotation": stat_note,
                "data_bounds": {"y_min": min(all_y) if all_y else None, "y_max": max(all_y) if all_y else None},
                "axis_limits": {"xlim": list(ax.get_xlim()), "ylim": list(ax.get_ylim())},
                "y_scale": "linear",
            })
            caption_parts.append(
                f"({pid}) Distribution of {yl} across {x_col} (total n={len(raw_pairs)}, missing omitted={n_missing}). "
                f"Boxes show IQR and median, overlaid with jittered individual observations and offset {error_bar_label(eb_type)} markers. "
                + (f"Statistical test: {stat_note['label']}." if stat_note else "")
            )

        elif ctype == "scatter_regression":
            x_col, y_col = pcfg["x"], pcfg["y"]
            hue_col = pcfg.get("hue")
            valid_rows = [r for r in rows if isinstance(r.get(x_col), (int, float)) and isinstance(r.get(y_col), (int, float))]
            n_missing = len(rows) - len(valid_rows)
            xs_all = [float(r[x_col]) for r in valid_rows]
            ys_all = [float(r[y_col]) for r in valid_rows]

            x_scale = pcfg.get("x_scale", "linear")
            y_scale = pcfg.get("y_scale", "linear")
            if x_scale == "log" and any(x <= 0 for x in xs_all):
                exceptions.append({"exception_type": "log_scale_non_positive_guard", "severity": "warning", "panel_id": pid, "axis": "x"})
                x_scale = "linear"
            if y_scale == "log" and any(y <= 0 for y in ys_all):
                exceptions.append({"exception_type": "log_scale_non_positive_guard", "severity": "warning", "panel_id": pid, "axis": "y"})
                y_scale = "linear"

            if hue_col:
                h_raw = [str(r.get(hue_col, "Missing")).strip() or "Missing" for r in valid_rows]
                h_mapped, h_order = collapse_high_cardinality(h_raw, int(pcfg.get("max_categories", 8)), pid, hue_col, exceptions)
                for hi, hv in enumerate(h_order):
                    sub_x = [xs_all[i] for i in range(len(valid_rows)) if h_mapped[i] == hv]
                    sub_y = [ys_all[i] for i in range(len(valid_rows)) if h_mapped[i] == hv]
                    col_hex = colors[hi % len(colors)]
                    mk = MARKERS[hi % len(MARKERS)]
                    p_man["colors_used"].append(col_hex)
                    p_man["markers_used"].append(mk)
                    ax.scatter(sub_x, sub_y, color=col_hex, marker=mk, s=22, alpha=0.72, edgecolors="white", linewidths=0.35, label=f"{hv} (n={len(sub_x)})")
                reg_preview = compute_corr_ols(xs_all, ys_all)
                leg_loc = "lower right" if (reg_preview.get("slope", 1.0) >= 0) else "lower left"
                ax.legend(frameon=True, framealpha=0.90, edgecolor="#cccccc", loc=leg_loc)
                p_man["double_encoded"] = True
            else:
                p_man["colors_used"].append(colors[0])
                p_man["markers_used"].append("o")
                p_man["double_encoded"] = True
                ax.scatter(xs_all, ys_all, color=colors[0], marker="o", s=22, alpha=0.70, edgecolors="white", linewidths=0.35)

            reg = compute_corr_ols(xs_all, ys_all)
            if pcfg.get("show_regression_line", True) and reg.get("status") == "ok" and x_scale == "linear" and y_scale == "linear":
                x_grid = np.linspace(min(xs_all), max(xs_all), 80)
                y_hat = reg["intercept"] + reg["slope"] * x_grid
                ax.plot(x_grid, y_hat, color="#222222", linestyle="--", linewidth=1.2, label="OLS fit")
                if pcfg.get("show_ci_band", True) and len(xs_all) > 3:
                    x_arr = np.asarray(xs_all)
                    y_arr = np.asarray(ys_all)
                    res = y_arr - (reg["intercept"] + reg["slope"] * x_arr)
                    s_err = math.sqrt(float(np.sum(res ** 2)) / (len(xs_all) - 2))
                    x_m = float(np.mean(x_arr))
                    sxx = float(np.sum((x_arr - x_m) ** 2))
                    se_line = s_err * np.sqrt(1.0 / len(xs_all) + ((x_grid - x_m) ** 2) / max(sxx, 1e-12))
                    ax.fill_between(x_grid, y_hat - 1.96 * se_line, y_hat + 1.96 * se_line, color="#888888", alpha=0.18)

            if pcfg.get("annotate_stats", True) and reg.get("status") == "ok":
                ax.text(0.02, 0.97, reg["label"], transform=ax.transAxes, va="top", ha="left",
                        fontsize=max(preset["min_font_pt"], preset["base_font_pt"] - 0.8),
                        bbox={"boxstyle": "round,pad=0.25", "facecolor": "white", "alpha": 0.85, "edgecolor": "#cccccc"})

            ax.set_xscale(x_scale)
            ax.set_yscale(y_scale)
            xl = axis_label(x_col, pcfg.get("x_label"))
            yl = axis_label(y_col, pcfg.get("y_label"))
            ax.set_xlabel(xl)
            ax.set_ylabel(yl)
            ax.grid(alpha=0.25, linestyle="--", linewidth=0.5)
            if xs_all and ys_all and y_scale == "linear":
                yspan = max(1e-6, max(ys_all) - min(ys_all))
                ax.set_ylim(min(ys_all) - 0.08 * yspan, max(ys_all) + 0.16 * yspan)

            p_man.update({
                "x_col": x_col, "y_col": y_col, "hue_col": hue_col, "x_label": xl, "y_label": yl,
                "x_unit": units.get(x_col), "y_unit": units.get(y_col),
                "error_bar_definition": "95% CI band of OLS mean fit" if pcfg.get("show_ci_band", True) else None,
                "plotted_n_total": len(valid_rows), "missing_omitted": n_missing,
                "correlation_regression": reg,
                "data_bounds": {"x_min": min(xs_all) if xs_all else None, "x_max": max(xs_all) if xs_all else None, "y_min": min(ys_all) if ys_all else None, "y_max": max(ys_all) if ys_all else None},
                "axis_limits": {"xlim": list(ax.get_xlim()), "ylim": list(ax.get_ylim())},
                "x_scale": x_scale, "y_scale": y_scale,
            })
            caption_parts.append(
                f"({pid}) Scatter plot of {yl} versus {xl} (n={len(valid_rows)}, missing omitted={n_missing})"
                + (f", double-encoded by color and marker shape for {hue_col}" if hue_col else "")
                + (f"; dashed line and shading denote OLS fit ± 95% CI ({reg['label']})." if reg.get("status") == "ok" else ".")
            )

        elif ctype == "correlation_heatmap":
            cols_hm = pcfg["columns"]
            method = pcfg.get("method", "spearman").lower()
            cmap_name = pcfg.get("cmap", "RdBu_r")
            if cmap_name.lower() in FORBIDDEN_CMAPS:
                cmap_name = "RdBu_r"
            m = len(cols_hm)
            mat = np.full((m, m), np.nan)
            for i in range(m):
                for j in range(m):
                    pairs = [(float(r[cols_hm[i]]), float(r[cols_hm[j]])) for r in rows if isinstance(r.get(cols_hm[i]), (int, float)) and isinstance(r.get(cols_hm[j]), (int, float))]
                    if len(pairs) >= 3:
                        cr = compute_corr_ols([a for a, _ in pairs], [b for _, b in pairs])
                        if cr.get("status") == "ok":
                            mat[i, j] = cr["spearman_rho"] if method == "spearman" else cr["pearson_r"]
            im = ax.imshow(mat, cmap=cmap_name, vmin=-1.0, vmax=1.0, aspect="auto")
            cb = fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)
            cb_lbl = f"{method.capitalize()} correlation ({'ρ' if method == 'spearman' else 'r'})"
            cb.set_label(cb_lbl)
            ax.set_xticks(range(m))
            ax.set_yticks(range(m))
            ax.set_xticklabels(cols_hm, rotation=35, ha="right")
            ax.set_yticklabels(cols_hm)
            for i in range(m):
                for j in range(m):
                    if not math.isnan(mat[i, j]):
                        val = mat[i, j]
                        txt_col = "white" if abs(val) > 0.55 else "#111111"
                        ax.text(j, i, f"{val:.2f}", ha="center", va="center", color=txt_col, fontsize=max(preset["min_font_pt"], preset["base_font_pt"] - 1.0))
            p_man.update({
                "columns": cols_hm, "method": method, "cmap": cmap_name,
                "colorbar_label": cb_lbl, "colorbar_range": [-1.0, 1.0],
                "double_encoded": True, "x_label": "Variables", "y_label": "Variables",
                "matrix": [[None if math.isnan(mat[i, j]) else round(float(mat[i, j]), 4) for j in range(m)] for i in range(m)],
                "plotted_n_total": len(rows),
                "axis_limits": {"xlim": list(ax.get_xlim()), "ylim": list(ax.get_ylim())},
            })
            caption_parts.append(
                f"({pid}) Pairwise {method} correlation heatmap across {m} continuous variables (n={len(rows)}), "
                f"encoded with symmetric perceptually uniform {cmap_name} scale [-1, 1] and numeric cell values."
            )

        elif ctype == "bar_comparison":
            x_col, y_col = pcfg["x"], pcfg["y"]
            eb_type = pcfg.get("error_bar_type", "ci95")
            raw_pairs = [(str(r[x_col]).strip(), float(r[y_col])) for r in rows if r.get(x_col) is not None and str(r[x_col]).strip() != "" and isinstance(r.get(y_col), (int, float))]
            xs_mapped, grp_order = collapse_high_cardinality([a for a, _ in raw_pairs], int(pcfg.get("max_categories", 8)), pid, x_col, exceptions)
            by_g = defaultdict(list)
            for g, yv in zip(xs_mapped, [b for _, b in raw_pairs]):
                by_g[g].append(yv)
            g_stats = {}
            all_y = []
            for gi, g in enumerate(grp_order):
                vals = by_g[g]
                all_y.extend(vals)
                st = compute_basic_stats(vals, eb_type)
                g_stats[g] = st
                col_hex = colors[gi % len(colors)]
                ht = HATCHES[gi % len(HATCHES)]
                p_man["colors_used"].append(col_hex)
                p_man["markers_used"].append(ht or "solid")
                ax.bar(gi, st["mean"], width=0.58, color=col_hex, alpha=0.80, edgecolor="#222222", linewidth=0.8, hatch=ht)
                if st["err_lo"] is not None and st["err_hi"] is not None:
                    ax.errorbar(gi, st["mean"], yerr=[[max(0.0, st["mean"] - st["err_lo"])], [max(0.0, st["err_hi"] - st["mean"])]], fmt="none", ecolor="#111111", capsize=3.5, linewidth=1.1, zorder=4)
            ax.set_xticks(range(len(grp_order)))
            ax.set_xticklabels([f"{g}\n(n={len(by_g[g])})" for g in grp_order])
            # Strictly enforce zero baseline on non-negative bar charts without clipping raw max or error bars
            if all_y and min(all_y) >= 0:
                hi_y = max(max(all_y), max(s["err_hi"] for s in g_stats.values() if s["err_hi"] is not None))
                ax.set_ylim(0.0, hi_y * 1.18 if hi_y > 0 else 1.0)
            xl, yl = axis_label(x_col, pcfg.get("x_label")), axis_label(y_col, pcfg.get("y_label"))
            ax.set_xlabel(xl)
            ax.set_ylabel(yl)
            ax.grid(axis="y", alpha=0.25, linestyle="--", linewidth=0.5)
            p_man.update({
                "x_col": x_col, "y_col": y_col, "x_label": xl, "y_label": yl,
                "error_bar_definition": error_bar_label(eb_type), "double_encoded": True,
                "plotted_n_total": len(raw_pairs), "group_stats": g_stats,
                "zero_baseline_enforced": bool(all_y and min(all_y) >= 0),
                "data_bounds": {"y_min": min(all_y) if all_y else None, "y_max": max(all_y) if all_y else None},
                "axis_limits": {"xlim": list(ax.get_xlim()), "ylim": list(ax.get_ylim())},
            })
            caption_parts.append(f"({pid}) Zero-baseline bar comparison of {yl} by {x_col} (n={len(raw_pairs)}); error bars denote {error_bar_label(eb_type)}.")

        elif ctype == "stacked_composition":
            x_col, stack_col = pcfg["x"], pcfg["stack"]
            valid = [(str(r[x_col]).strip(), str(r[stack_col]).strip()) for r in rows if r.get(x_col) is not None and r.get(stack_col) is not None and str(r[x_col]).strip() and str(r[stack_col]).strip()]
            xs_m, x_order = collapse_high_cardinality([a for a, _ in valid], int(pcfg.get("max_categories", 8)), pid, x_col, exceptions)
            st_m, st_order = collapse_high_cardinality([b for _, b in valid], int(pcfg.get("max_stack", 6)), pid, stack_col, exceptions)
            counts = Counter(zip(xs_m, st_m))
            totals = {x: sum(counts[(x, s)] for s in st_order) for x in x_order}
            bottoms = np.zeros(len(x_order))
            for si, sv in enumerate(st_order):
                props = np.array([100.0 * counts[(x, sv)] / max(1, totals[x]) for x in x_order])
                col_hex = colors[si % len(colors)]
                ht = HATCHES[si % len(HATCHES)]
                p_man["colors_used"].append(col_hex)
                p_man["markers_used"].append(ht or "solid")
                ax.bar(range(len(x_order)), props, bottom=bottoms, width=0.58, color=col_hex, alpha=0.85, edgecolor="#222222", linewidth=0.7, hatch=ht, label=sv)
                bottoms += props
            ax.set_xticks(range(len(x_order)))
            ax.set_xticklabels([f"{x}\n(n={totals[x]})" for x in x_order])
            ax.set_ylim(0.0, 104.0)
            xl = axis_label(x_col, pcfg.get("x_label"))
            yl = pcfg.get("y_label", f"Proportion of {stack_col} (%)")
            ax.set_xlabel(xl)
            ax.set_ylabel(yl)
            ax.legend(title=stack_col, frameon=True, framealpha=0.92, edgecolor="#cccccc", bbox_to_anchor=(1.02, 1.0), loc="upper left", borderaxespad=0.0)
            ax.grid(axis="y", alpha=0.25, linestyle="--", linewidth=0.5)
            p_man.update({
                "x_col": x_col, "stack_col": stack_col, "x_label": xl, "y_label": yl,
                "double_encoded": True, "zero_baseline_enforced": True, "plotted_n_total": len(valid),
                "group_totals": totals,
                "axis_limits": {"xlim": list(ax.get_xlim()), "ylim": list(ax.get_ylim())},
            })
            caption_parts.append(f"({pid}) 100% stacked composition of {stack_col} across {x_col} (total n={len(valid)}), double-encoded by color and hatch pattern.")

        elif ctype == "time_series":
            x_col, y_col = pcfg["x"], pcfg["y"]
            hue_col = pcfg.get("hue")
            eb_type = pcfg.get("error_bar_type", "ci95")
            valid = [r for r in rows if r.get(x_col) is not None and isinstance(r.get(y_col), (int, float))]
            series_keys = sorted({str(r[hue_col]).strip() for r in valid if r.get(hue_col) is not None}) if hue_col else ["Series"]
            all_y = []
            for si, sk in enumerate(series_keys[:8]):
                sub = [r for r in valid if (not hue_col or str(r.get(hue_col)).strip() == sk)]
                by_t: Dict[Any, List[float]] = defaultdict(list)
                for r in sub:
                    by_t[r[x_col]].append(float(r[y_col]))
                t_sorted = sorted(by_t.keys())
                means = [compute_basic_stats(by_t[t], eb_type)["mean"] for t in t_sorted]
                los = [compute_basic_stats(by_t[t], eb_type)["err_lo"] for t in t_sorted]
                his = [compute_basic_stats(by_t[t], eb_type)["err_hi"] for t in t_sorted]
                all_y.extend(v for v in los + his if v is not None)
                col_hex = colors[si % len(colors)]
                mk = MARKERS[si % len(MARKERS)]
                ls = LINESTYLES[si % len(LINESTYLES)]
                p_man["colors_used"].append(col_hex)
                p_man["markers_used"].append(mk)
                p_man["linestyles_used"].append(str(ls))
                ax.plot(t_sorted, means, color=col_hex, marker=mk, linestyle=ls, markersize=4.5, label=f"{sk} (n={len(sub)})")
                if any(lo != hi for lo, hi in zip(los, his)):
                    ax.fill_between(t_sorted, los, his, color=col_hex, alpha=0.15)
            xl, yl = axis_label(x_col, pcfg.get("x_label")), axis_label(y_col, pcfg.get("y_label"))
            ax.set_xlabel(xl)
            ax.set_ylabel(yl)
            if hue_col:
                ax.legend(frameon=True, framealpha=0.88, loc="best")
            ax.grid(alpha=0.25, linestyle="--", linewidth=0.5)
            p_man.update({
                "x_col": x_col, "y_col": y_col, "x_label": xl, "y_label": yl,
                "error_bar_definition": error_bar_label(eb_type), "double_encoded": True,
                "plotted_n_total": len(valid),
                "data_bounds": {"y_min": min(all_y) if all_y else None, "y_max": max(all_y) if all_y else None},
                "axis_limits": {"xlim": list(ax.get_xlim()), "ylim": list(ax.get_ylim())},
            })
            caption_parts.append(f"({pid}) Trend of {yl} across {xl} (n={len(valid)}); shaded bands show {error_bar_label(eb_type)}.")

        if pcfg.get("title"):
            ax.set_title(pcfg["title"], loc="left", pad=8)
        if n_panels > 1 or pcfg.get("show_panel_label", True):
            ax.text(-0.04, 1.03, pid, transform=ax.transAxes, fontsize=preset["panel_label_pt"], fontweight="bold", va="bottom", ha="right")
        panel_manifests.append(p_man)

    # Hide any unused subplot slots
    for extra_ax in axes_flat[len(panels_spec):]:
        extra_ax.set_visible(False)

    if spec.get("figure_title"):
        fig.suptitle(spec["figure_title"], fontsize=preset["title_font_pt"] + 1.0, fontweight="bold", y=1.02)
    fig.tight_layout()

    formats = [f.lower() for f in (spec.get("formats") or ["png", "pdf", "svg"])]
    exports: Dict[str, Any] = {}
    for fmt in formats:
        dest = out_dir / f"{fig_id}.{fmt}"
        try:
            fig.savefig(dest, format=fmt, dpi=dpi)
            exports[fmt] = {"path": str(dest), "size_bytes": dest.stat().st_size, "sha256": sha256_file(dest)}
        except Exception as exc:
            exceptions.append({"exception_type": f"export_failed_{fmt}", "severity": "error", "detail": str(exc)})
    plt.close(fig)

    if spec.get("emit_grayscale_preview", True) and "png" in exports:
        gray_path = out_dir / f"{fig_id}_grayscale_preview.png"
        if make_grayscale_preview(Path(exports["png"]["path"]), gray_path):
            exports["grayscale_preview_png"] = {"path": str(gray_path), "size_bytes": gray_path.stat().st_size, "sha256": sha256_file(gray_path)}

    # Standalone publication caption
    full_caption = (
        f"**Figure ({fig_id}). {spec.get('figure_title', 'Scientific Data Visualization')}.** "
        + " ".join(caption_parts)
        + f" Source: `{source_meta.get('db_path') or source_meta.get('path')}` (total loaded rows={len(rows)}, exact duplicates={dup_extra}, policy=`{dup_policy}`). "
        + f"Layout preset: {preset['journal']} ({width_mm:.1f} × {height_mm:.1f} mm, {dpi} dpi); colorblind- and grayscale-safe double encoding."
    )
    captions_path = out_dir / "captions.md"
    captions_path.write_text(f"# Standalone Publication Figure Caption\n\n{full_caption}\n", encoding="utf-8")

    manifest = {
        "engine_version": ENGINE_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "figure_id": fig_id,
        "seed": seed,
        "python_version": sys.version.split()[0],
        "matplotlib_version": matplotlib.__version__,
        "journal_preset": preset_name,
        "journal_name": preset["journal"],
        "width_mm": width_mm,
        "height_mm": height_mm,
        "dpi": dpi,
        "line_width_pt": preset["line_width_pt"],
        "font_metadata": font_meta,
        "source": source_meta,
        "spec_file": str(spec_path),
        "spec_sha256": sha256_file(spec_path),
        "plotted_dataset_csv": str(plotted_csv),
        "n_rows_loaded": len(rows),
        "exact_duplicates_count": dup_extra,
        "panels": panel_manifests,
        "caption": full_caption,
        "captions_md": str(captions_path),
        "exports": exports,
        "exceptions_count": len(exceptions),
        "exceptions": exceptions,
    }
    (out_dir / "figure_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "exceptions.json").write_text(json.dumps(exceptions, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Publication-grade scientific data visualization engine.")
    parser.add_argument("--spec", type=Path, required=True, help="Path to viz_spec.json.")
    parser.add_argument("--out-dir", type=Path, default=Path("/app/output"))
    parser.add_argument("--work-dir", type=Path, default=Path("/app/work"))
    args = parser.parse_args()

    man = render_figure(args.spec, args.out_dir, args.work_dir)
    print(json.dumps({
        "status": "rendered",
        "figure_id": man["figure_id"],
        "dpi": man["dpi"],
        "exports": {k: v["path"] for k, v in man["exports"].items()},
        "exceptions_count": man["exceptions_count"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
