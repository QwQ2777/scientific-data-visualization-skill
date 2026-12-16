#!/usr/bin/env python3
"""Phase 0 Forensic Inspector for Scientific Data Visualization.

Inventories /input/, creates immutable raw snapshots with SHA-256 checksums,
inspects CSV/TSV/JSON and read-only SQLite databases (?mode=ro), detects wide
vs. long table layouts, discovers installed CJK and Latin fonts via matplotlib
or system directories, and recommends chart families with explicit rejected
anti-patterns.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import re
import shutil
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ENGINE_VERSION = "1.0.0"

MISSING_TOKENS = {
    "", "na", "n/a", "nan", "null", "none", "nr", "not reported",
    "not available", "missing", "-", "--", "—", "?", "nd", "n.d.",
}
DATE_RE = re.compile(r"^(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4})(?:[T\s]\d{1,2}:\d{2})?")
CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")

PREFERRED_CJK_FONTS = [
    "Noto Sans CJK SC", "Noto Sans SC", "Source Han Sans SC", "Source Han Sans CN",
    "WenQuanYi Zen Hei", "WenQuanYi Micro Hei", "Microsoft YaHei", "SimHei",
    "PingFang SC", "Hiragino Sans GB", "Droid Sans Fallback", "Arial Unicode MS",
]
PREFERRED_LATIN_FONTS = [
    "DejaVu Sans", "Liberation Sans", "Arial", "Helvetica", "Nimbus Sans", "Calibri",
]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def discover_fonts() -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "matplotlib_available": False,
        "recommended_latin_font": "DejaVu Sans",
        "recommended_cjk_font": None,
        "cjk_fonts_found": [],
        "latin_fonts_found": [],
    }
    try:
        import matplotlib.font_manager as fm  # type: ignore

        info["matplotlib_available"] = True
        installed = {f.name for f in fm.fontManager.ttflist}
        cjk_hits = [name for name in PREFERRED_CJK_FONTS if name in installed]
        if not cjk_hits:
            # Fuzzy fallback for CJK/Noto/WenQuanYi/SimSun/YaHei variants
            cjk_hits = sorted(
                n for n in installed
                if any(tok in n.lower() for tok in ("cjk", "han", "wenquanyi", "yahei", "simhei", "simsun", "pingfang", "heiti", "songti"))
            )[:10]
        latin_hits = [name for name in PREFERRED_LATIN_FONTS if name in installed]
        info["cjk_fonts_found"] = cjk_hits
        info["latin_fonts_found"] = latin_hits
        if cjk_hits:
            info["recommended_cjk_font"] = cjk_hits[0]
        if latin_hits:
            info["recommended_latin_font"] = latin_hits[0]
    except Exception as exc:
        info["font_discovery_note"] = str(exc)
    return info


def recommend_charts(columns: List[Dict[str, Any]], n_rows: int) -> List[Dict[str, Any]]:
    num_cols = [c["column"] for c in columns if c["inferred_type"] == "numeric"]
    cat_cols = [c["column"] for c in columns if c["inferred_type"] == "categorical"]
    date_cols = [c["column"] for c in columns if c["inferred_type"] == "datetime"]

    recs: List[Dict[str, Any]] = []
    if cat_cols and num_cols:
        recs.append({
            "goal": "Grouped distribution & statistical comparison",
            "recommended_chart": "group_distribution (box/violin + jittered raw points + mean & 95% CI)",
            "candidate_x": cat_cols[:4],
            "candidate_y": num_cols[:6],
            "rationale": "Displays full distribution, skewness, outliers, per-group n, and uncertainty simultaneously.",
            "rejected_anti_patterns": [
                "Bar-of-means-only ('dynamite plot') hides bimodality, skewness, and outliers",
                "Pie chart cannot encode continuous distributions",
            ],
        })
    if len(num_cols) >= 2:
        recs.append({
            "goal": "Continuous association, trend & linearity check",
            "recommended_chart": "scatter_regression (double-encoded hue+shape + OLS fit + 95% CI band)",
            "candidate_vars": num_cols[:6],
            "rationale": "Preserves continuous precision, reveals nonlinearity and leverage points, and pairs hue with marker shape.",
            "rejected_anti_patterns": ["Discretized bar chart (loses continuous variation and creates arbitrary bin boundaries)"],
        })
    if len(num_cols) >= 3:
        recs.append({
            "goal": "Multivariate pairwise correlation overview",
            "recommended_chart": "correlation_heatmap (symmetric RdBu_r [-1, 1] with numeric r/rho labels)",
            "candidate_vars": num_cols[:12],
            "rationale": "Perceptually uniform diverging colormap centered at 0 prevents false visual structure.",
            "rejected_anti_patterns": ["Rainbow/jet colormap (non-monotonic luminance distorts correlation magnitude)"],
        })
    if date_cols and num_cols:
        recs.append({
            "goal": "Temporal trend with uncertainty",
            "recommended_chart": "time_series (line + marker/linestyle double encoding + shaded uncertainty band)",
            "candidate_x": date_cols[:2],
            "candidate_y": num_cols[:4],
            "rationale": "Continuous x-axis preserves chronological spacing and trend slopes.",
            "rejected_anti_patterns": ["Side-by-side bar chart for dense time series (clutters trend perception)"],
        })
    if len(cat_cols) >= 2:
        recs.append({
            "goal": "Categorical composition & contingency comparison",
            "recommended_chart": "stacked_composition (100% stacked proportion bar with exact cell n)",
            "candidate_cols": cat_cols[:4],
            "rationale": "Length on aligned axes is perceived far more accurately than angles/areas.",
            "rejected_anti_patterns": ["Multiple pie charts (human angle/area estimation is inaccurate across panels)"],
        })
    if not recs and n_rows == 0:
        recs.append({"goal": "Empty dataset", "recommended_chart": "none_empty_data", "rationale": "No plottable rows."})
    return recs


def profile_table(headers: List[str], rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    n_rows = len(rows)
    sigs = [tuple("" if r.get(h) is None else str(r.get(h)) for h in headers) for r in rows]
    sig_counts = Counter(sigs)
    dup_extra = sum(c - 1 for c in sig_counts.values() if c > 1)
    has_cjk = any(CJK_RE.search(h) for h in headers)

    cols: List[Dict[str, Any]] = []
    for h in headers:
        non_miss: List[str] = []
        nums: List[float] = []
        date_hits = 0
        miss = 0
        for r in rows:
            v = r.get(h)
            if v is None:
                miss += 1
                continue
            s = str(v).strip()
            if s.lower() in MISSING_TOKENS:
                miss += 1
                continue
            if CJK_RE.search(s):
                has_cjk = True
            non_miss.append(s)
            if DATE_RE.match(s):
                date_hits += 1
            try:
                fv = float(s.replace(",", "")) if not isinstance(v, (int, float)) else float(v)
                if math.isfinite(fv):
                    nums.append(fv)
            except ValueError:
                pass

        n_val = len(non_miss)
        distinct = len(set(non_miss))
        if n_val == 0:
            itype = "all_null"
        elif date_hits / n_val >= 0.85:
            itype = "datetime"
        elif len(nums) / n_val >= 0.85:
            itype = "numeric"
        elif distinct <= 25:
            itype = "categorical"
        else:
            itype = "text_or_id"

        entry: Dict[str, Any] = {
            "column": h,
            "inferred_type": itype,
            "n_valid": n_val,
            "n_missing": miss,
            "missing_rate": round(miss / n_rows, 6) if n_rows > 0 else 0.0,
            "distinct_count": distinct,
            "high_cardinality_gt_8": itype == "categorical" and distinct > 8,
            "sample_values": list(dict.fromkeys(non_miss))[:6],
        }
        if itype == "numeric" and nums:
            lo, hi = min(nums), max(nums)
            non_pos = sum(1 for x in nums if x <= 0)
            entry["range"] = {"min": lo, "max": hi, "non_positive_count": non_pos, "dynamic_range_ratio": round(hi / lo, 3) if lo > 0 else None}
        elif itype == "categorical":
            entry["category_counts"] = dict(Counter(non_miss).most_common(15))
        cols.append(entry)

    # Wide-table heuristic: >= 4 numeric columns with no low-cardinality grouping column
    num_cnt = sum(1 for c in cols if c["inferred_type"] == "numeric")
    cat_cnt = sum(1 for c in cols if c["inferred_type"] == "categorical")
    layout_hint = "wide_candidate_may_benefit_from_melt_or_heatmap" if (num_cnt >= 4 and cat_cnt == 0) else "tidy_or_grouped"

    return {
        "row_count": n_rows,
        "column_count": len(headers),
        "headers": headers,
        "exact_duplicate_extra_rows": dup_extra,
        "contains_cjk_text": has_cjk,
        "layout_hint": layout_hint,
        "columns": cols,
        "chart_recommendations": recommend_charts(cols, n_rows),
    }


def inspect_sqlite_ro(db_path: Path) -> Dict[str, Any]:
    out: Dict[str, Any] = {"format": "sqlite", "db_path": str(db_path), "tables": {}, "errors": []}
    try:
        uri = f"file:{db_path.resolve().as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    except sqlite3.Error as exc:
        out["errors"].append(f"sqlite_connect_failed:{exc}")
        return out
    try:
        cur = conn.cursor()
        cur.execute("SELECT type, name FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%' ORDER BY name")
        for obj_type, name in cur.fetchall():
            safe = name.replace('"', '""')
            cur.execute(f'PRAGMA table_info("{safe}")')
            pcols = [{"name": r[1], "declared_type": r[2], "pk": r[5]} for r in cur.fetchall()]
            cur.execute(f'SELECT COUNT(*) FROM "{safe}"')
            tot = int(cur.fetchone()[0])
            cur.execute(f'SELECT * FROM "{safe}" LIMIT 20000')
            cnames = [d[0] for d in cur.description or []]
            rows = [{cnames[i]: row[i] for i in range(len(cnames))} for row in cur.fetchall()]
            prof = profile_table(cnames, rows)
            prof["exact_total_rows"] = tot
            out["tables"][name] = {"object_type": obj_type, "pragma_columns": pcols, "profile": prof}
    except sqlite3.Error as exc:
        out["errors"].append(f"sqlite_query_failed:{exc}")
    finally:
        conn.close()
    return out


def inspect_viz_inputs(input_dir: Path, work_dir: Path, case_json_path: Optional[Path], snapshot: bool) -> Dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    snap_dir = work_dir / "raw_snapshot"
    if snapshot:
        snap_dir.mkdir(parents=True, exist_ok=True)

    rep: Dict[str, Any] = {
        "engine_version": ENGINE_VERSION,
        "inspected_at_utc": datetime.now(timezone.utc).isoformat(),
        "input_dir": str(input_dir),
        "font_environment": discover_fonts(),
        "case_summary": {},
        "files": [],
        "tabular_profiles": {},
        "sqlite_profiles": {},
        "errors": [],
    }
    if not input_dir.exists():
        rep["errors"].append(f"input_dir_not_found:{input_dir}")
        return rep

    cj = case_json_path if case_json_path else (input_dir / "case.json")
    if cj.exists():
        try:
            co = json.loads(cj.read_text(encoding="utf-8-sig"))
            rep["case_summary"] = {
                "case_id": co.get("case_id") or co.get("id"),
                "top_level_keys": list(co.keys()),
                "output_contract": co.get("output_contract"),
            }
        except Exception as exc:
            rep["errors"].append(f"case_json_error:{exc}")

    for path in sorted(input_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(input_dir).as_posix()
        ext = path.suffix.lower()
        entry: Dict[str, Any] = {"relative_path": rel, "extension": ext}
        try:
            entry["size_bytes"] = path.stat().st_size
            entry["sha256"] = sha256_file(path)
            if snapshot:
                dest = snap_dir / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dest)
        except OSError as exc:
            rep["errors"].append(f"read_error:{rel}:{exc}")
            rep["files"].append(entry)
            continue

        if ext in (".db", ".sqlite", ".sqlite3"):
            sq = inspect_sqlite_ro(path)
            rep["sqlite_profiles"][rel] = sq
            rep["errors"].extend(sq["errors"])
        elif ext in (".csv", ".tsv", ".tab"):
            raw = path.read_bytes()
            text = ""
            enc_used = "utf-8"
            for enc in ("utf-8-sig", "utf-8", "gb18030", "cp1252", "latin-1"):
                try:
                    text = raw.decode(enc)
                    enc_used = enc
                    break
                except UnicodeDecodeError:
                    continue
            first = next((ln for ln in text.splitlines() if ln.strip()), "")
            delim = "\t" if ext in (".tsv", ".tab") else (max({d: first.count(d) for d in (",", "\t", ";", "|")}, key=lambda k: first.count(k)) if first else ",")
            reader = csv.DictReader(io.StringIO(text.replace("\x00", "")), delimiter=delim)
            headers = list(reader.fieldnames or [])
            rows = [dict(r) for r in reader if any((v or "").strip() for v in r.values())]
            rep["tabular_profiles"][rel] = {"encoding": enc_used, "profile": profile_table(headers, rows)}
        rep["files"].append(entry)

    (work_dir / "inspection_report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    return rep


def main() -> int:
    parser = argparse.ArgumentParser(description="Forensic inspector for scientific visualization cases.")
    parser.add_argument("--input-dir", type=Path, default=Path("/input"))
    parser.add_argument("--work-dir", type=Path, default=Path("/app/work"))
    parser.add_argument("--case-json", type=Path, default=None)
    parser.add_argument("--no-snapshot", action="store_true")
    args = parser.parse_args()

    rep = inspect_viz_inputs(args.input_dir, args.work_dir, args.case_json, snapshot=not args.no_snapshot)
    print(json.dumps({
        "case_id": rep["case_summary"].get("case_id"),
        "font_environment": rep["font_environment"],
        "tabular_files": list(rep["tabular_profiles"].keys()),
        "sqlite_databases": {k: list(v.get("tables", {}).keys()) for k, v in rep["sqlite_profiles"].items()},
        "errors": rep["errors"],
        "inspection_report_path": str(args.work_dir / "inspection_report.json"),
    }, ensure_ascii=False, indent=2))
    return 0 if not rep["errors"] else 1


if __name__ == "__main__":
    sys.exit(main())
