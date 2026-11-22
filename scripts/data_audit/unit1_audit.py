"""Audit of the Unit 1 (600 MW) one-week workbook.

    python -m scripts.data_audit.unit1_audit [--xlsx PATH] [--out DIR]

Answers, from the file alone: what are the tags (name, unit), is the clock
regular, which tags are exact or near duplicates, and which tags sit flat for long
stretches (and at what value). The workbook has no year or time zone, so time is analysed as
elapsed time from the first row; nothing about the real date is assumed.
Row numbers in the output are zero-based data-row indices (Excel row = index + 2).

Everything is vectorised over the (rows x tags) matrix: one correlation
matrix and one pass for flat runs. (A "many tags jump at once" glitch rule was
tried and dropped: it flagged a third of all rows because load ramps move many
tags together, so it did not discriminate.)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_XLSX = PROJECT_ROOT / "data" / "raw" / "600mw" / "600 MW unit one-week operating data.xlsx"
DEFAULT_OUT = PROJECT_ROOT / "reports" / "data_audit"

NEAR_DUPLICATE_R = 0.9999
FLAT_RUN_REPORT_STEPS = 30       # one hour at 2-minute sampling
PLACEHOLDER_YEAR = "2000"        # file has no year; used only to parse month/day


def parse_headers(columns: pd.Index) -> pd.DataFrame:
    """Split 'Name\\n(unit)' headers into name and unit (full-width brackets ok)."""
    text = (
        pd.Series(columns, dtype="string")
        .str.replace("（", "(", regex=False)
        .str.replace("）", ")", regex=False)
        .str.replace(r"\s+", " ", regex=True)
        .str.strip()
    )
    parts = text.str.extract(r"^(?P<name>.*?)\s*\((?P<unit>[^()]*)\)\s*$")
    name = parts["name"].fillna(text).str.strip()
    unit = parts["unit"].fillna("").str.strip()
    return pd.DataFrame({"header": list(columns), "name": name, "unit": unit})


def time_report(raw: pd.Series) -> Dict[str, object]:
    """Regularity of the clock, from elapsed time (no real date is assumed)."""
    text = raw.astype("string").str.replace(r"\s+", " ", regex=True).str.strip()
    stamp = pd.to_datetime(
        PLACEHOLDER_YEAR + "/" + text, format="%Y/%m/%d %H:%M:%S", errors="coerce"
    )
    out: Dict[str, object] = {
        "rows": int(len(raw)),
        "unparsed": int(stamp.isna().sum()),
        "first_label": str(raw.iloc[0]).strip(),
        "last_label": str(raw.iloc[-1]).strip(),
        "has_year": False,
        "has_time_zone": False,
        "note": "The file stores month/day/time text only; elapsed time is analysed.",
    }
    if stamp.isna().any():
        return out
    step = np.diff(stamp.to_numpy("datetime64[s]").astype(np.int64))
    values, counts = np.unique(step, return_counts=True)
    irregular = np.flatnonzero(step != 120)
    out.update(
        monotonic=bool((step > 0).all()),
        step_seconds={int(v): int(c) for v, c in zip(values, counts)},
        irregular_steps=int(irregular.size),
        irregular_at_rows=[int(i) + 1 for i in irregular[:20]],
        span_hours=float((stamp.iloc[-1] - stamp.iloc[0]) / pd.Timedelta(hours=1)),
    )
    return out


def longest_flat_runs(x: np.ndarray):
    """Longest run of identical consecutive values per column.

    Returns (length in samples, index of the run's last sample), one pass.
    """
    same = x[1:] == x[:-1]
    count = np.cumsum(same, axis=0)
    # running count at the last position where the value changed
    base = np.maximum.accumulate(np.where(same, 0, count), axis=0)
    run = count - base
    return run.max(axis=0) + 1, run.argmax(axis=0) + 1


def audit_frame(df: pd.DataFrame) -> Dict[str, object]:
    """Pure analysis of a frame whose first column is the time label."""
    labels = df.iloc[:, 0]
    tags = parse_headers(df.columns[1:])
    x = df.iloc[:, 1:].to_numpy(dtype=float)
    n_rows, n_tags = x.shape

    finite = np.isfinite(x)
    complete = bool(finite.all())
    flat, flat_end = longest_flat_runs(x)
    # distinct values per tag from one column-wise sort (NaNs sort last and count once each)
    n_unique = (np.diff(np.sort(x, axis=0), axis=0) != 0).sum(axis=0) + 1

    # --- duplicates -----------------------------------------------------
    exact_groups: Dict[str, List[int]] = {}
    for j in range(n_tags):
        exact_groups.setdefault(
            hashlib.sha1(np.ascontiguousarray(x[:, j]).tobytes()).hexdigest(), []
        ).append(j)
    exact = [g for g in exact_groups.values() if len(g) > 1]

    varying = n_unique > 1
    near: List[Dict[str, object]] = []
    if varying.sum() > 1:
        idx = np.flatnonzero(varying)
        corr = (np.corrcoef(x[:, idx], rowvar=False) if complete
                else pd.DataFrame(x[:, idx]).corr().to_numpy())  # pairwise, NaN-safe
        hit = np.argwhere(np.triu(np.abs(corr) >= NEAR_DUPLICATE_R, k=1))
        for a, b in hit:
            ja, jb = int(idx[a]), int(idx[b])
            near.append({"a": tags["name"][ja], "b": tags["name"][jb],
                         "unit_a": tags["unit"][ja], "unit_b": tags["unit"][jb],
                         "r": float(corr[a, b]),
                         "exact": bool(np.array_equal(x[:, ja], x[:, jb]))})
        near.sort(key=lambda d: -abs(d["r"]))

    name_key = tags["name"].str.lower()
    same_name = sorted(set(name_key[name_key.duplicated(keep=False)]))

    per_tag = pd.DataFrame({
        "name": tags["name"], "unit": tags["unit"],
        "min": np.nanmin(x, axis=0), "max": np.nanmax(x, axis=0),
        "mean": np.nanmean(x, axis=0), "std": np.nanstd(x, axis=0),
        "n_unique": n_unique, "longest_flat_samples": flat,
        "missing": (~finite).sum(axis=0),
    })
    tag_rows = [
        {k: (float(v) if isinstance(v, (np.floating, float)) else
             int(v) if isinstance(v, (np.integer, int)) else v)
         for k, v in rec.items()}
        for rec in per_tag.to_dict("records")
    ]
    return {
        "shape": {"rows": int(n_rows), "columns": int(df.shape[1]),
                  "numeric_tags": int(n_tags)},
        "time": time_report(labels),
        "missing_cells": int((~finite).sum()),
        "duplicate_rows": int(df.duplicated().sum()),
        "constant_tags": [tags["name"][j] for j in np.flatnonzero(n_unique <= 1)],
        "no_unit_tags": [tags["name"][j] for j in np.flatnonzero(tags["unit"] == "")],
        "units": sorted(set(tags["unit"]) - {""}),
        "exact_duplicate_groups": [[tags["name"][j] for j in g] for g in exact],
        "near_duplicate_pairs": near,
        "same_name_different_column": same_name,
        "flat_runs_over_1h": [
            {"tag": tags["name"][j], "samples": int(flat[j]),
             "value": float(x[flat_end[j], j])}
            for j in np.flatnonzero(flat >= FLAT_RUN_REPORT_STEPS)
        ],
        "tags": tag_rows,
    }


def power_summary(report: Dict[str, object]) -> Optional[Dict[str, float]]:
    for tag in report["tags"]:
        if tag["name"].lower() == "power output":
            return {k: tag[k] for k in ("min", "max", "mean", "unit") if k in tag}
    return None


def render_markdown(report: Dict[str, object]) -> str:
    t, s = report["time"], report["shape"]
    lines = [
        "# Unit 1 workbook audit", "",
        f"Run `{report['run_id']}`. File `{report['file']}` (sha256 `{report['sha256'][:16]}...`). "
        f"{s['rows']:,} rows, {s['columns']} columns = 1 time label + {s['numeric_tags']} numeric tags.", "",
        f"- Missing cells: {report['missing_cells']}; duplicate rows: {report['duplicate_rows']}; "
        f"constant tags: {len(report['constant_tags'])}; tags without a unit: {len(report['no_unit_tags'])}.",
        f"- Clock: {t['first_label']} to {t['last_label']}, no year, no time zone. "
        f"Step sizes in seconds: {t.get('step_seconds')}; irregular steps: {t.get('irregular_steps')}.",
    ]
    p = report.get("power")
    if p:
        lines.append(f"- Power output: {p['min']:.1f} to {p['max']:.1f} {p.get('unit', '')}, mean {p['mean']:.1f}.")
    lines += [
        f"- Exact duplicate tag groups: {len(report['exact_duplicate_groups'])} "
        f"(leaving {report['distinct_series']} distinct series of {s['numeric_tags']}); "
        f"near-duplicate pairs (|r| >= {NEAR_DUPLICATE_R}): {len(report['near_duplicate_pairs'])}.",
        f"- Tags flat for an hour or more: {len(report['flat_runs_over_1h'])}.",
        "",
    ]
    if report["near_duplicate_pairs"]:
        lines += ["## Near-duplicate pairs", "", "| tag A | tag B | r | identical values |", "|---|---|---|---|"]
        lines += [f"| {d['a']} | {d['b']} | {d['r']:.6f} | {d['exact']} |" for d in report["near_duplicate_pairs"]]
        lines.append("")
    if report["flat_runs_over_1h"]:
        lines += ["## Long flat runs", "", "| tag | samples | value |", "|---|---|---|"]
        lines += [f"| {d['tag']} | {d['samples']} | {d['value']:g} |" for d in report["flat_runs_over_1h"]]
        lines.append("")
    lines.append("Units present: " + ", ".join(report["units"]) + ".")
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--xlsx", type=Path, default=DEFAULT_XLSX)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    digest = hashlib.sha256(args.xlsx.read_bytes()).hexdigest()
    frame = pd.read_excel(args.xlsx, engine="openpyxl")
    report = audit_frame(frame)
    created = datetime.now(timezone.utc)
    code = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report.update(
        file=args.xlsx.name, sha256=digest, power=power_summary(report),
        run_id=f"{created:%Y%m%dT%H%M%SZ}-{code[:8]}", created_utc=created.isoformat(),
        distinct_series=int(report["shape"]["numeric_tags"]
                            - sum(len(g) - 1 for g in report["exact_duplicate_groups"])),
    )

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "unit1_audit.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (args.out / "unit1_audit.md").write_text(render_markdown(report), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
