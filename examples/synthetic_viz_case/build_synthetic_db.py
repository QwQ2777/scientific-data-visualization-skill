#!/usr/bin/env python3
"""Build an ephemeral synthetic SQLite DB for visualization testing.

SYNTHETIC EXAMPLE ONLY — NOT FORMAL BENCHMARK DATA.
"""

from __future__ import annotations

import argparse
import csv
import sqlite3
from pathlib import Path


def build_db(csv_path: Path, db_path: Path) -> None:
    if db_path.exists():
        db_path.unlink()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE measurements (
            sample_id TEXT,
            group_name TEXT,
            time_day INTEGER,
            predictor_x REAL,
            outcome_y REAL,
            secondary_z REAL,
            grade TEXT
        )
        """
    )
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            yv = None if r["outcome_y"] == "NA" else float(r["outcome_y"])
            cur.execute(
                "INSERT INTO measurements VALUES (?, ?, ?, ?, ?, ?, ?)",
                (r["sample_id"], r["group_name"], int(r["time_day"]), float(r["predictor_x"]), yv, float(r["secondary_z"]), r["grade"]),
            )
    conn.commit()
    conn.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", type=Path, default=Path(__file__).resolve().parent / "synthetic_viz_data.csv")
    parser.add_argument("--out-db", type=Path, required=True)
    args = parser.parse_args()
    build_db(args.csv, args.out_db)
    print(f"Created synthetic SQLite DB at {args.out_db}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
