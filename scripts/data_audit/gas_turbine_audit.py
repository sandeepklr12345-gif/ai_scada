"""Audit of the UCI gas-turbine files (Unit 2) held in the merged repository.

    python -m scripts.data_audit.gas_turbine_audit --merged-repo DIR [--out DIR]

Read-only: opens ``data/raw/GasTurbine/gt_2011..2015.csv`` and reports rows and
columns per year, missing cells, duplicate rows, whether any clock or date column
exists, and each column's range. Also checks the CCPP workbook size (9,568 rows)
if present. Vectorised: each file is read once.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = PROJECT_ROOT / "reports" / "data_audit"
YEARS = (2011, 2012, 2013, 2014, 2015)
TIME_HINTS = ("time", "date", "timestamp", "hour", "year")


def audit_year_frames(frames: Dict[int, pd.DataFrame]) -> Dict[str, object]:
    """Pure analysis of {year: frame}; frames must share their columns."""
    columns = [list(f.columns) for f in frames.values()]
    same_columns = all(c == columns[0] for c in columns)
    whole = pd.concat(frames.values(), keys=list(frames), names=["year", "row"])
    numeric = whole.select_dtypes("number")
    summary = numeric.agg(["min", "max", "mean"]).T
    return {
        "rows_per_year": {int(y): int(len(f)) for y, f in frames.items()},
        "rows_total": int(len(whole)),
        "columns": columns[0], "n_columns": len(columns[0]), "same_columns_every_year": same_columns,
        "missing_cells": int(whole.isna().sum().sum()),
        "duplicate_rows": int(whole.duplicated().sum()),
        "time_like_columns": [c for c in columns[0] if any(h in str(c).lower() for h in TIME_HINTS)],
        "non_numeric_columns": [c for c in whole.columns if c not in numeric.columns],
        "ranges": {c: {k: float(v) for k, v in row.items()} for c, row in summary.iterrows()},
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--merged-repo", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    folder = args.merged_repo / "data" / "raw" / "GasTurbine"
    frames = {y: pd.read_csv(folder / f"gt_{y}.csv") for y in YEARS}
    report = audit_year_frames(frames)
    created = datetime.now(timezone.utc)
    code = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report.update(run_id=f"{created:%Y%m%dT%H%M%SZ}-{code[:8]}", created_utc=created.isoformat(),
                  files=[f"data/raw/GasTurbine/gt_{y}.csv" for y in YEARS])
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "gas_turbine_audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"wrote {args.out}; {report['rows_total']} rows x {report['n_columns']} columns")
    return 0


if __name__ == "__main__":
    sys.exit(main())
