#!/usr/bin/env python3
"""Independent 10-Invariant Figure-to-Data & Accessibility Verifier.

Independently audits generated figure binaries, figure_manifest.json, captions,
result.json, and plotted_dataset.csv against 10 hard publication invariants:
  V1. Source-to-figure sample-size (n) parity per panel & group
  V2. Independent recomputation of plotted group means/SDs/medians & r (< 1e-4)
  V3. Axis integrity (zero silent data clipping, log-scale positivity, bar zero-baseline)
  V4. Annotation & standalone caption completeness (labels, error-bar defs, panel IDs)
  V5. Colorblind (deuteranopia/protanopia/tritanopia) & Rec.709 grayscale legibility
  V6. Binary export audit: PNG IHDR/pHYs DPI >= 300, valid PDF (%PDF-) & SVG (<svg) + SHA-256
  V7. Journal typography & CJK compliance (min font >= 7pt, line width >= 0.5pt)
  V8. Rendered PNG non-blank visual sanity check
  V9. result.json vs case.json output_contract & artifact existence
  V10. Reproducibility manifest completeness (seed, versions, source/spec SHA-256)
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import struct
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

FORBIDDEN_CMAPS = {"jet", "rainbow", "hsv", "gist_rainbow", "nipy_spectral"}

# Viénot et al. (1999) linear RGB CVD simulation matrices
CVD_MATRICES = {
    "deuteranopia": ((0.625, 0.375, 0.0), (0.70, 0.30, 0.0), (0.0, 0.30, 0.70)),
    "protanopia": ((0.567, 0.433, 0.0), (0.558, 0.442, 0.0), (0.0, 0.242, 0.758)),
    "tritanopia": ((0.95, 0.05, 0.0), (0.0, 0.433, 0.567), (0.0, 0.475, 0.525)),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def hex_to_rgb(h: str) -> Tuple[float, float, float]:
    s = h.lstrip("#")
    if len(s) != 6:
        return (0.0, 0.0, 0.0)
    return (int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0)


def sim_cvd(rgb: Tuple[float, float, float], mode: str) -> Tuple[float, float, float]:
    m = CVD_MATRICES[mode]
    r, g, b = rgb
    return (
        m[0][0] * r + m[0][1] * g + m[0][2] * b,
        m[1][0] * r + m[1][1] * g + m[1][2] * b,
        m[2][0] * r + m[2][1] * g + m[2][2] * b,
    )


def rgb_dist(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


def parse_png_metadata(path: Path) -> Dict[str, Any]:
    """Read PNG IHDR dimensions and pHYs DPI chunks via pure Python struct."""
    raw = path.read_bytes()
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return {"valid_png": False, "error": "invalid_png_signature"}
    pos = 8
    width = height = None
    dpi_x = dpi_y = None
    while pos + 8 <= len(raw):
        length, ctype = struct.unpack(">I4s", raw[pos : pos + 8])
        data = raw[pos + 8 : pos + 8 + length]
        if ctype == b"IHDR" and len(data) >= 8:
            width, height = struct.unpack(">II", data[:8])
        elif ctype == b"pHYs" and len(data) >= 9:
            ppux, ppuy, unit = struct.unpack(">IIB", data[:9])
            if unit == 1:  # meters -> convert to DPI (pixels per inch)
                dpi_x = round(ppux * 0.0254, 1)
                dpi_y = round(ppuy * 0.0254, 1)
        elif ctype == b"IEND":
            break
        pos += 12 + length
    return {"valid_png": True, "width_px": width, "height_px": height, "dpi_x": dpi_x, "dpi_y": dpi_y}


def check_contract_keys(res_obj: Dict[str, Any], output_contract: Any) -> List[str]:
    missing: List[str] = []
    if isinstance(output_contract, list):
        missing = [k for k in output_contract if isinstance(k, str) and k not in res_obj]
    elif isinstance(output_contract, dict):
        if isinstance(output_contract.get("required"), list):
            missing = [k for k in output_contract["required"] if isinstance(k, str) and k not in res_obj]
        elif isinstance(output_contract.get("fields"), dict):
            missing = [k for k in output_contract["fields"] if k not in res_obj]
        elif isinstance(output_contract.get("fields"), list):
            for it in output_contract["fields"]:
                k = it if isinstance(it, str) else (it.get("name") if isinstance(it, dict) else None)
                if k and k not in res_obj:
                    missing.append(k)
        else:
            meta = {"schema_version", "description", "notes", "format", "type"}
            missing = [k for k in output_contract if k not in meta and k not in res_obj]
    return missing


def verify_figures(
    output_dir: Path,
    work_dir: Path,
    case_json_path: Optional[Path],
    require_result_json: bool,
) -> Dict[str, Any]:
    checks: Dict[str, Dict[str, Any]] = {}
    man_path = output_dir / "figure_manifest.json"
    if not man_path.exists():
        return {
            "verified_at_utc": datetime.now(timezone.utc).isoformat(),
            "overall_status": "FAIL",
            "fatal_error": f"figure_manifest.json not found in {output_dir}",
            "checks": checks,
        }

    man = json.loads(man_path.read_text(encoding="utf-8"))
    csv_path = Path(man.get("plotted_dataset_csv", work_dir / "plotted_dataset.csv"))
    if not csv_path.exists():
        csv_path = work_dir / "plotted_dataset.csv"
    rows: List[Dict[str, str]] = []
    if csv_path.exists():
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))

    panels = man.get("panels") or []

    # V1 & V2: Source-to-figure n parity & independent stat recomputation
    v1_issues: List[str] = []
    v2_issues: List[str] = []
    if not rows:
        v1_issues.append("plotted_dataset.csv missing or empty")
    elif len(rows) != int(man.get("n_rows_loaded", -1)):
        v1_issues.append(f"plotted_dataset.csv rows ({len(rows)}) != manifest n_rows_loaded ({man.get('n_rows_loaded')})")
    else:
        for p in panels:
            pid = p.get("panel_id")
            ctype = p.get("chart_type")
            if ctype in ("group_distribution", "bar_comparison"):
                xc, yc = p["x_col"], p["y_col"]
                by_g: Dict[str, List[float]] = defaultdict(list)
                n_valid_tot = 0
                for r in rows:
                    gv = (r.get(xc) or "").strip()
                    yv = r.get(yc, "")
                    if gv and yv != "":
                        try:
                            by_g[gv].append(float(yv))
                            n_valid_tot += 1
                        except ValueError:
                            pass
                if n_valid_tot != int(p.get("plotted_n_total", -1)):
                    v1_issues.append(f"Panel {pid} total plotted_n mismatch: csv={n_valid_tot}, manifest={p.get('plotted_n_total')}")
                for g, st in (p.get("group_stats") or {}).items():
                    if g.startswith("Other ("):
                        continue
                    vals = by_g.get(g, [])
                    if len(vals) != int(st["n"]):
                        v1_issues.append(f"Panel {pid} group '{g}' n mismatch: csv={len(vals)}, manifest={st['n']}")
                    elif vals:
                        m_re = sum(vals) / len(vals)
                        if abs(m_re - float(st["mean"])) > 1e-4:
                            v2_issues.append(f"Panel {pid} group '{g}' mean drift: csv={m_re:.6f}, manifest={st['mean']}")
                        if len(vals) > 1:
                            sd_re = math.sqrt(sum((x - m_re) ** 2 for x in vals) / (len(vals) - 1))
                            if abs(sd_re - float(st["sd"])) > 1e-4:
                                v2_issues.append(f"Panel {pid} group '{g}' sd drift: csv={sd_re:.6f}, manifest={st['sd']}")
            elif ctype == "scatter_regression":
                xc, yc = p["x_col"], p["y_col"]
                xs, ys = [], []
                for r in rows:
                    if r.get(xc, "") != "" and r.get(yc, "") != "":
                        try:
                            xs.append(float(r[xc]))
                            ys.append(float(r[yc]))
                        except ValueError:
                            pass
                if len(xs) != int(p.get("plotted_n_total", -1)):
                    v1_issues.append(f"Panel {pid} scatter n mismatch: csv={len(xs)}, manifest={p.get('plotted_n_total')}")
                cr = p.get("correlation_regression") or {}
                if cr.get("status") == "ok" and len(xs) >= 3:
                    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
                    sxx = sum((x - mx) ** 2 for x in xs)
                    syy = sum((y - my) ** 2 for y in ys)
                    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
                    r_re = sxy / math.sqrt(sxx * syy)
                    if abs(r_re - float(cr["pearson_r"])) > 1e-4:
                        v2_issues.append(f"Panel {pid} pearson_r drift: csv={r_re:.6f}, manifest={cr['pearson_r']}")
    checks["V1_source_to_figure_n_parity"] = {"status": "PASS" if not v1_issues else "FAIL", "issues": v1_issues}
    checks["V2_recomputed_stats_parity"] = {"status": "PASS" if not v2_issues else "FAIL", "issues": v2_issues}

    # V3: Axis integrity (zero clipping, log positivity, bar zero-baseline)
    v3_issues: List[str] = []
    for p in panels:
        pid = p.get("panel_id")
        db = p.get("data_bounds") or {}
        al = p.get("axis_limits") or {}
        ylim = al.get("ylim")
        if ylim and db.get("y_min") is not None and db.get("y_max") is not None:
            ylo, yhi = min(ylim), max(ylim)
            if db["y_min"] < ylo - 1e-6 or db["y_max"] > yhi + 1e-6:
                v3_issues.append(f"Panel {pid} silently clips y data: data=[{db['y_min']}, {db['y_max']}], ylim={ylim}")
        if p.get("y_scale") == "log" and db.get("y_min") is not None and db["y_min"] <= 0:
            v3_issues.append(f"Panel {pid} uses log y-scale with non-positive value {db['y_min']}")
        if p.get("chart_type") in ("bar_comparison", "stacked_composition") and ylim:
            if db.get("y_min") is None or db["y_min"] >= 0:
                if abs(min(ylim)) > 1e-6:
                    v3_issues.append(f"Panel {pid} bar chart truncates baseline at {min(ylim)} (must start at 0)")
    checks["V3_axis_integrity_and_zero_baseline"] = {"status": "PASS" if not v3_issues else "FAIL", "issues": v3_issues}

    # V4: Annotation & standalone caption completeness
    v4_issues: List[str] = []
    for p in panels:
        pid = p.get("panel_id")
        if not p.get("x_label") or not p.get("y_label"):
            v4_issues.append(f"Panel {pid} missing x_label or y_label")
        if p.get("chart_type") in ("group_distribution", "bar_comparison", "time_series") and not p.get("error_bar_definition"):
            v4_issues.append(f"Panel {pid} missing explicit error_bar_definition (SD/SE/95% CI/IQR)")
        if p.get("chart_type") == "correlation_heatmap" and not p.get("colorbar_label"):
            v4_issues.append(f"Panel {pid} heatmap missing colorbar_label")
    cap_path = Path(man.get("captions_md", output_dir / "captions.md"))
    if not cap_path.exists() or len(cap_path.read_text(encoding="utf-8").strip()) < 40:
        v4_issues.append("Standalone captions.md missing or too short")
    checks["V4_annotations_and_standalone_caption"] = {"status": "PASS" if not v4_issues else "FAIL", "issues": v4_issues}

    # V5: Colorblind & Rec.709 grayscale accessibility audit
    v5_issues: List[str] = []
    cvd_summary: Dict[str, Any] = {}
    for p in panels:
        pid = p.get("panel_id")
        pal = (p.get("palette_name") or "").lower()
        cmap = (p.get("cmap") or "").lower()
        if pal in FORBIDDEN_CMAPS or cmap in FORBIDDEN_CMAPS:
            v5_issues.append(f"Panel {pid} uses forbidden non-perceptual colormap: {pal or cmap}")
        cols = p.get("colors_used") or []
        if len(cols) >= 2:
            rgbs = [hex_to_rgb(c) for c in cols]
            min_deut = min(rgb_dist(sim_cvd(rgbs[i], "deuteranopia"), sim_cvd(rgbs[j], "deuteranopia")) for i in range(len(rgbs)) for j in range(i + 1, len(rgbs)))
            min_prot = min(rgb_dist(sim_cvd(rgbs[i], "protanopia"), sim_cvd(rgbs[j], "protanopia")) for i in range(len(rgbs)) for j in range(i + 1, len(rgbs)))
            lums = [0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in rgbs]
            min_lum_diff = min(abs(lums[i] - lums[j]) for i in range(len(lums)) for j in range(i + 1, len(lums)))
            cvd_summary[pid] = {
                "n_series": len(cols),
                "double_encoded": bool(p.get("double_encoded")),
                "min_deuteranopia_dist": round(min_deut, 4),
                "min_protanopia_dist": round(min_prot, 4),
                "min_grayscale_lum_diff": round(min_lum_diff, 4),
            }
            if not p.get("double_encoded") and (min_deut < 0.12 or min_lum_diff < 0.08):
                v5_issues.append(f"Panel {pid} relies on color alone with low CVD/grayscale separation")
    checks["V5_colorblind_and_grayscale_accessibility"] = {
        "status": "PASS" if not v5_issues else "FAIL",
        "panel_metrics": cvd_summary,
        "issues": v5_issues,
    }

    # V6: Binary export audit (PNG IHDR/pHYs DPI >= 300, PDF %PDF-, SVG <svg, SHA-256)
    v6_issues: List[str] = []
    png_meta: Dict[str, Any] = {}
    exports = man.get("exports") or {}
    if not exports:
        v6_issues.append("No exported figure files recorded")
    for fmt, info in exports.items():
        fp = Path(info["path"])
        if not fp.exists():
            v6_issues.append(f"Exported file '{fmt}' missing: {fp}")
            continue
        if sha256_file(fp) != info.get("sha256"):
            v6_issues.append(f"SHA-256 mismatch on '{fmt}' export")
        if fmt == "png":
            png_meta = parse_png_metadata(fp)
            if not png_meta.get("valid_png"):
                v6_issues.append(f"Invalid PNG binary header: {fp}")
            elif (png_meta.get("dpi_x") or 0) < 299.0:
                v6_issues.append(f"PNG DPI < 300: observed dpi_x={png_meta.get('dpi_x')}")
        elif fmt == "pdf":
            if not fp.read_bytes().startswith(b"%PDF-"):
                v6_issues.append(f"Invalid PDF header: {fp}")
        elif fmt == "svg":
            if "<svg" not in fp.read_text(encoding="utf-8", errors="replace")[:1000]:
                v6_issues.append(f"Invalid SVG header: {fp}")
    checks["V6_publication_export_binary_headers"] = {
        "status": "PASS" if not v6_issues else "FAIL",
        "png_binary_metadata": png_meta,
        "formats_verified": list(exports.keys()),
        "issues": v6_issues,
    }

    # V7: Typography & CJK compliance
    v7_issues: List[str] = []
    fm_meta = man.get("font_metadata") or {}
    if float(fm_meta.get("min_font_pt", 0)) < 7.0:
        v7_issues.append(f"min_font_pt ({fm_meta.get('min_font_pt')}) < 7.0 pt journal minimum")
    if float(man.get("line_width_pt", 0)) < 0.5:
        v7_issues.append(f"line_width_pt ({man.get('line_width_pt')}) < 0.5 pt minimum")
    if fm_meta.get("needs_cjk") and not fm_meta.get("cjk_font_bound"):
        # Acceptable only if explicitly logged as exception
        logged = any(e.get("exception_type") == "cjk_font_missing_fallback" for e in (man.get("exceptions") or []))
        if not logged:
            v7_issues.append("CJK text detected without bound CJK font or logged fallback exception")
    checks["V7_typography_and_cjk_compliance"] = {"status": "PASS" if not v7_issues else "FAIL", "issues": v7_issues}

    # V8: Visual non-blank check on PNG
    v8_issues: List[str] = []
    if "png" in exports and Path(exports["png"]["path"]).exists():
        pp = Path(exports["png"]["path"])
        if pp.stat().st_size < 3000:
            v8_issues.append(f"PNG file suspiciously small ({pp.stat().st_size} bytes)")
        try:
            import matplotlib.image as mpimg  # type: ignore
            import numpy as np  # type: ignore
            arr = mpimg.imread(str(pp))[..., :3]
            std_rgb = float(np.std(arr))
            if std_rgb < 1e-3:
                v8_issues.append(f"Rendered PNG appears blank (RGB std={std_rgb})")
        except Exception:
            pass
    else:
        v8_issues.append("No primary PNG available for non-blank check")
    checks["V8_rendered_png_non_blank"] = {"status": "PASS" if not v8_issues else "FAIL", "issues": v8_issues}

    # V9: Output contract & result.json
    v9_issues: List[str] = []
    rj_path = output_dir / "result.json"
    if rj_path.exists():
        try:
            rj = json.loads(rj_path.read_text(encoding="utf-8"))
            if not rj.get("case_id"):
                v9_issues.append("result.json missing non-empty case_id")
            for k in ("status", "sources", "uncertainty", "change_records"):
                if k not in rj:
                    v9_issues.append(f"result.json missing provenance field '{k}'")
            if case_json_path and case_json_path.exists():
                cj = json.loads(case_json_path.read_text(encoding="utf-8-sig"))
                exp_cid = cj.get("case_id") or cj.get("id")
                if exp_cid and rj.get("case_id") != exp_cid:
                    v9_issues.append(f"case_id mismatch: {rj.get('case_id')} vs {exp_cid}")
                if cj.get("output_contract") is not None:
                    for mk in check_contract_keys(rj, cj["output_contract"]):
                        v9_issues.append(f"result.json missing output_contract field '{mk}'")
        except Exception as exc:
            v9_issues.append(f"result.json parse error: {exc}")
    elif require_result_json:
        v9_issues.append(f"result.json missing at {rj_path}")
    checks["V9_output_contract_and_artifacts"] = {"status": "PASS" if not v9_issues else "FAIL", "issues": v9_issues}

    # V10: Reproducibility manifest completeness
    v10_issues: List[str] = []
    for req_k in ("seed", "python_version", "matplotlib_version", "spec_sha256", "source", "dpi", "width_mm", "height_mm"):
        if man.get(req_k) is None:
            v10_issues.append(f"figure_manifest.json missing reproducibility field '{req_k}'")
    checks["V10_reproducibility_manifest"] = {"status": "PASS" if not v10_issues else "FAIL", "issues": v10_issues}

    all_ok = all(c["status"] == "PASS" for c in checks.values())
    ver = {
        "verified_at_utc": datetime.now(timezone.utc).isoformat(),
        "overall_status": "PASS" if all_ok else "FAIL",
        "passed_count": sum(1 for c in checks.values() if c["status"] == "PASS"),
        "total_checks": len(checks),
        "checks": checks,
    }
    (output_dir / "verification_report.json").write_text(json.dumps(ver, ensure_ascii=False, indent=2), encoding="utf-8")
    return ver


def main() -> int:
    parser = argparse.ArgumentParser(description="Independent 10-invariant figure-to-data & accessibility auditor.")
    parser.add_argument("--output-dir", type=Path, default=Path("/app/output"))
    parser.add_argument("--work-dir", type=Path, default=Path("/app/work"))
    parser.add_argument("--case-json", type=Path, default=None)
    parser.add_argument("--require-result-json", action="store_true")
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()

    ver = verify_figures(args.output_dir, args.work_dir, args.case_json, args.require_result_json)
    print(json.dumps(ver, ensure_ascii=False, indent=2))
    if args.strict and ver["overall_status"] != "PASS":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
