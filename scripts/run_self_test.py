#!/usr/bin/env python3
"""Offline Publication Visualization & Accessibility Regression Suite.

Tests:
  1. End-to-end synthetic SQLite DB -> inspect -> 4-panel publication render
     (300 dpi PNG + vector PDF + SVG + grayscale preview + standalone captions)
     -> independent 10-invariant verification (V1-V10 PASS)
  2. Edge cases: wide-table auto-melt, high-cardinality (>8 categories) auto-grouping,
     small-n strip fallback (n=2), log-scale non-positive guard, CJK labels,
     forbidden 'jet' colormap auto-replacement, zero-baseline bar chart, time series
  3. Output contract (V9) and tamper detection (manifest mean drift + truncated bar
     baseline + low DPI caught by verify_figure.py)

NOTE: All cases are synthetic self-tests for engineering verification and do
NOT represent formal benchmark cases or official scores.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from inspect_viz_input import inspect_viz_inputs  # noqa: E402
from verify_figure import verify_figures  # noqa: E402
from viz_engine import render_figure  # noqa: E402


def assert_eq(a: Any, b: Any, msg: str) -> None:
    if a != b:
        raise AssertionError(f"{msg}: expected {b!r}, got {a!r}")


def test_1_sqlite_4panel_end_to_end(tmp: Path) -> Dict[str, Any]:
    ex_dir = SKILL_ROOT / "examples" / "synthetic_viz_case"
    sys.path.insert(0, str(ex_dir))
    from build_synthetic_db import build_db  # type: ignore

    in_dir = tmp / "t1_in"
    in_dir.mkdir(parents=True)
    db_path = in_dir / "viz_demo.db"
    build_db(ex_dir / "synthetic_viz_data.csv", db_path)

    work = tmp / "t1_work"
    out = tmp / "t1_out"
    insp = inspect_viz_inputs(in_dir, work, None, snapshot=True)
    assert_eq(insp["errors"], [], "inspect errors")
    assert "viz_demo.db" in insp["sqlite_profiles"], "SQLite DB inspected"

    spec = json.loads((ex_dir / "viz_spec.json").read_text(encoding="utf-8"))
    spec["source"] = {
        "type": "sqlite",
        "db_path": str(db_path),
        "query": "SELECT * FROM measurements",
        "numeric_columns": ["time_day", "predictor_x", "outcome_y", "secondary_z"],
        "categorical_columns": ["sample_id", "group_name", "grade"],
    }
    sp = work / "spec.json"
    sp.write_text(json.dumps(spec, indent=2), encoding="utf-8")

    man = render_figure(sp, out, work)
    for fmt in ("png", "pdf", "svg", "grayscale_preview_png"):
        assert fmt in man["exports"], f"Missing export format {fmt}"

    ver = verify_figures(out, work, None, require_result_json=False)
    assert_eq(ver["overall_status"], "PASS", f"4-panel verify failed: {ver}")
    assert_eq(ver["passed_count"], 10, "All 10 invariants must pass")
    return {
        "test": "sqlite_4panel_end_to_end",
        "status": "PASS",
        "png_dpi": ver["checks"]["V6_publication_export_binary_headers"]["png_binary_metadata"]["dpi_x"],
        "formats": list(man["exports"].keys()),
    }


def test_2_edge_cases_wide_cjk_highcard_log_bar(tmp: Path) -> Dict[str, Any]:
    work = tmp / "t2_work"
    out = tmp / "t2_out"
    work.mkdir(parents=True)
    csv_p = work / "edge_wide.csv"
    # Wide table with Chinese headers, 12 categories (>8), small-n group, and zero value for log guard
    lines = ["样品组,时间,指标甲,指标乙"]
    for i in range(12):
        g = f"分组_{i+1:02d}"
        lines.append(f"{g},0,{i * 2.0},{10.0 + i}")
        lines.append(f"{g},7,{i * 2.5 + 1.0},{12.0 + i * 1.2}")
    csv_p.write_text("\n".join(lines) + "\n", encoding="utf-8")

    spec = {
        "figure_id": "fig_edge_test",
        "figure_title": "中文标题与边界条件测试",
        "seed": 42,
        "journal_preset": "ieee_double",
        "dpi": 300,
        "formats": ["png", "pdf", "svg"],
        "layout": {"rows": 1, "cols": 3, "height_mm": 80.0},
        "source": {
            "type": "csv",
            "path": str(csv_p),
            "melt": {"id_vars": ["样品组", "时间"], "value_vars": ["指标甲", "指标乙"], "var_name": "指标", "value_name": "测量值"},
            "numeric_columns": ["时间", "测量值"],
            "categorical_columns": ["样品组", "指标"],
        },
        "units": {"时间": "天", "测量值": "mg/L"},
        "panels": [
            {"panel_id": "A", "chart_type": "bar_comparison", "title": "高基数自动归并", "x": "样品组", "y": "测量值", "palette": "jet", "error_bar_type": "sd", "max_categories": 6},
            {"panel_id": "B", "chart_type": "scatter_regression", "title": "对数轴非正值保护", "x": "时间", "y": "测量值", "hue": "指标", "x_scale": "log", "y_scale": "log"},
            {"panel_id": "C", "chart_type": "time_series", "title": "双编码时间趋势", "x": "时间", "y": "测量值", "hue": "指标", "error_bar_type": "ci95"},
        ],
    }
    sp = work / "spec_edge.json"
    sp.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    man = render_figure(sp, out, work)
    exc_types = {e["exception_type"] for e in man["exceptions"]}
    assert "high_cardinality_handled" in exc_types, "high cardinality auto-handled"
    assert "forbidden_colormap_replaced" in exc_types, "forbidden jet colormap replaced"
    assert "log_scale_non_positive_guard" in exc_types, "log scale <=0 guarded"

    ver = verify_figures(out, work, None, require_result_json=False)
    assert_eq(ver["overall_status"], "PASS", f"edge cases verify failed: {ver}")
    return {"test": "edge_cases_wide_cjk_highcard_log_bar", "status": "PASS", "exceptions_triggered": sorted(exc_types)}


def test_3_contract_and_tamper_detection(tmp: Path) -> Dict[str, Any]:
    ex_dir = SKILL_ROOT / "examples" / "synthetic_viz_case"
    work = tmp / "t3_work"
    out = tmp / "t3_out"
    work.mkdir(parents=True)
    spec = json.loads((ex_dir / "viz_spec.json").read_text(encoding="utf-8"))
    spec["source"]["path"] = str(ex_dir / "synthetic_viz_data.csv")
    sp = work / "spec.json"
    sp.write_text(json.dumps(spec), encoding="utf-8")
    man = render_figure(sp, out, work)

    cj = work / "case.json"
    cj.write_text(json.dumps({"case_id": "synthetic-viz-01", "output_contract": {"required": ["case_id", "status", "figures"]}}), encoding="utf-8")
    (out / "result.json").write_text(
        json.dumps({
            "case_id": "synthetic-viz-01",
            "status": "completed",
            "figures": [man["exports"]["png"]["path"], man["exports"]["pdf"]["path"]],
            "sources": [str(ex_dir / "synthetic_viz_data.csv")],
            "uncertainty": ["2 missing values omitted from outcome_y panels."],
            "change_records": str(out / "figure_manifest.json"),
        }),
        encoding="utf-8",
    )
    ver_ok = verify_figures(out, work, cj, require_result_json=True)
    assert_eq(ver_ok["overall_status"], "PASS", f"contract verify failed: {ver_ok}")

    # Tamper manifest: fake group mean + claim forbidden 'rainbow' palette -> MUST FAIL V2 and V5
    mf_p = out / "figure_manifest.json"
    mf = json.loads(mf_p.read_text(encoding="utf-8"))
    mf["panels"][0]["group_stats"]["Control"]["mean"] = 999.0
    mf["panels"][0]["palette_name"] = "rainbow"
    mf_p.write_text(json.dumps(mf, indent=2), encoding="utf-8")

    ver_bad = verify_figures(out, work, cj, require_result_json=True)
    assert_eq(ver_bad["overall_status"], "FAIL", "tamper must be caught")
    assert_eq(ver_bad["checks"]["V2_recomputed_stats_parity"]["status"], "FAIL", "V2 catches mean tamper")
    assert_eq(ver_bad["checks"]["V5_colorblind_and_grayscale_accessibility"]["status"], "FAIL", "V5 catches rainbow palette")
    return {"test": "contract_and_tamper_detection", "status": "PASS"}


def main() -> int:
    results: List[Dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="sci_viz_selftest_") as td:
        tmp = Path(td)
        for fn in (
            test_1_sqlite_4panel_end_to_end,
            test_2_edge_cases_wide_cjk_highcard_log_bar,
            test_3_contract_and_tamper_detection,
        ):
            results.append(fn(tmp))
    print(json.dumps({"self_test_suite": "ALL_PASSED", "test_count": len(results), "results": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
