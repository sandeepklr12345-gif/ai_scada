"""Audit of the NETL EDX DANCE4CFDD plant data (a boiler feed water pump, Southern Company).

    python -m scripts.data_audit.netl_edx_audit --folder DIR [--out DIR]

DIR is the folder the dataset was unzipped into; it holds ``plant_data/`` with
``train_data_round.csv``, ``test_data_round.csv`` and ``tags.csv``. The files are an
untrusted download: they are only parsed as CSV, never run, and nothing in them is copied
into the report (counts, ranges and dates only; file names, no local paths).

Answers, from the files alone: what the files are (size, SHA-256), whether the minute
clock is regular and the test file continues the training file, which minutes are blank
(and whether whole days are), what each tag's range, decimals and flat runs look like, how
many tags are flat at the same time, how the test period sits against the training period,
which tags duplicate each other, and whether any column looks like a label. It does not read the provider's incident report, so
it says nothing about when the incidents happened.

Vectorised: each CSV is read once, flat runs and correlations are one pass over the matrix.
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

if __package__ in (None, ""):  # allow running the file directly
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.data_audit.unit1_audit import longest_flat_runs  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = PROJECT_ROOT / "reports" / "data_audit"
PLANT_DIR = "plant_data"
FILES = {"train": "train_data_round.csv", "test": "test_data_round.csv", "tags": "tags.csv"}
TIME_COLUMN = "Timestamp"
STEP_SECONDS = 60
NEAR_DUPLICATE_R = 0.9999
FLAT_REPORT_SAMPLES = 60          # one hour at one-minute sampling
TOGETHER_SHARES = (0.25, 0.5, 0.75, 0.9)   # all reported; none is selected
MAX_DECIMALS = 8
LABEL_HINTS = ("label", "fault", "incident", "anomal", "class", "flag", "status", "event")


def tag_columns(frame: pd.DataFrame) -> List[str]:
    return [c for c in frame.columns if c != TIME_COLUMN]


def time_report(stamps: pd.Series) -> Dict[str, object]:
    """Regularity of one file's clock, from second differences."""
    if stamps.empty:
        raise ValueError("no rows")
    seconds = stamps.to_numpy("datetime64[s]").astype(np.int64)
    step = np.diff(seconds)
    values, counts = np.unique(step, return_counts=True)
    gaps = np.flatnonzero(step > STEP_SECONDS)
    return {
        "rows": int(len(stamps)),
        "first": str(stamps.iloc[0]),
        "last": str(stamps.iloc[-1]),
        "monotonic": bool((step > 0).all()),
        "duplicates": int(stamps.duplicated().sum()),
        "step_seconds": {int(v): int(c) for v, c in zip(values, counts)},
        "gaps_over_one_step": int(gaps.size),
        "gaps": [{"after": str(stamps.iloc[i]), "minutes": float(step[i] / 60)} for i in gaps[:20]],
    }


def blank_report(frame: pd.DataFrame) -> Dict[str, object]:
    """Minutes where every tag is missing, whole blank days, and partly missing rows."""
    tags = frame[tag_columns(frame)]
    missing = tags.isna()
    blank = missing.all(axis=1).to_numpy()
    some = missing.any(axis=1).to_numpy() & ~blank
    per_day = (pd.DataFrame({"day": frame[TIME_COLUMN].dt.floor("D"), "blank": blank})
               .groupby("day")["blank"].agg(["sum", "size"]))
    whole = per_day[per_day["sum"] == per_day["size"]]
    partial = per_day[(per_day["sum"] > 0) & (per_day["sum"] < per_day["size"])]
    return {
        "blank_rows": int(blank.sum()),
        "rows_with_some_but_not_all_tags_missing": int(some.sum()),
        "missing_cells": int(missing.to_numpy().sum()),
        "whole_blank_days": [str(d.date()) for d in whole.index],
        "whole_blank_days_on_first_of_month": int(sum(d.day == 1 for d in whole.index)),
        "partly_blank_days": [{"day": str(d.date()), "blank_rows": int(r["sum"]), "rows": int(r["size"])}
                              for d, r in partial.head(20).iterrows()],
    }


def decimals_needed(values: np.ndarray) -> Optional[int]:
    """Fewest decimal places that reproduce every value (None above MAX_DECIMALS)."""
    v = values[np.isfinite(values)]
    for k in range(MAX_DECIMALS + 1):
        scaled = v * 10.0 ** k
        if v.size == 0 or np.abs(scaled - np.round(scaled)).max() < 1e-6:
            return k
    return None


def in_flat_run(frame: pd.DataFrame) -> np.ndarray:
    """Boolean matrix (rows x tags): the value sits in a run of FLAT_REPORT_SAMPLES or more equal values.

    Missing values never join a run, so a blank day breaks a run.
    """
    x = frame[tag_columns(frame)].to_numpy(float)
    same = np.vstack([np.zeros((1, x.shape[1]), bool), x[1:] == x[:-1]])
    out = np.empty(x.shape, bool)
    for j in range(x.shape[1]):
        group = np.cumsum(~same[:, j])
        out[:, j] = np.bincount(group)[group] >= FLAT_REPORT_SAMPLES
    return out & ~np.isnan(x)


def flat_together(frame: pd.DataFrame, in_run: Optional[np.ndarray] = None) -> Dict[str, object]:
    """How many tags are in a flat run at the same minute, at several shares shown side by side.

    For each share in TOGETHER_SHARES: the minutes where at least that share of the non-missing tags
    sit in a flat run, and the longest unbroken stretch of such minutes. No share is selected. A blank
    day breaks a stretch, so a stretch may really begin or end inside the blank day beside it.
    """
    in_run = in_flat_run(frame) if in_run is None else in_run
    present = ~frame[tag_columns(frame)].isna().to_numpy()
    n_present = present.sum(axis=1)
    share = in_run.sum(axis=1) / np.maximum(n_present, 1)
    stamps = frame[TIME_COLUMN]
    out: Dict[str, object] = {}
    for level in TOGETHER_SHARES:
        flag = (n_present > 0) & (share >= level)
        edges = np.flatnonzero(np.diff(np.r_[False, flag, False].astype(np.int8)))
        starts, ends = edges[0::2], edges[1::2] - 1
        longest = None
        if starts.size:
            k = int((ends - starts).argmax())
            longest = {"start": str(stamps.iloc[starts[k]]), "end": str(stamps.iloc[ends[k]]),
                       "minutes": int(ends[k] - starts[k] + 1)}
        out[f"{level:g}"] = {"flagged_minutes": int(flag.sum()),
                             "share_of_non_blank_minutes": float(flag.sum() / max(int((n_present > 0).sum()), 1)),
                             "longest_stretch": longest}
    return out


def tag_report(train: pd.DataFrame, test: pd.DataFrame, run_train: Optional[np.ndarray] = None,
               run_test: Optional[np.ndarray] = None) -> List[Dict[str, object]]:
    """Per tag: range, decimals, flat runs, and the test period against the training one."""
    names = tag_columns(train)
    flat_train, end_train = longest_flat_runs(train[names].to_numpy(float))
    flat_test, end_test = longest_flat_runs(test[names].to_numpy(float))
    run_train = in_flat_run(train) if run_train is None else run_train
    run_test = in_flat_run(test) if run_test is None else run_test
    present_train, present_test = (~train[names].isna()).to_numpy().sum(axis=0), (~test[names].isna()).to_numpy().sum(axis=0)
    rows = []
    for j, name in enumerate(names):
        a, b = train[name].dropna(), test[name].dropna()
        both = pd.concat([a, b])
        sd = float(a.std())
        qa = a.quantile([0.05, 0.5, 0.95]).to_numpy()
        qb = b.quantile([0.05, 0.5, 0.95]).to_numpy()
        rows.append({
            "tag": name,
            "min": float(both.min()), "max": float(both.max()),
            "n_unique": int(both.nunique()),
            "share_exactly_0": float((both == 0).mean()), "share_exactly_1": float((both == 1).mean()),
            "decimals": decimals_needed(both.to_numpy()),
            "longest_flat_train": int(flat_train[j]), "longest_flat_test": int(flat_test[j]),
            "longest_flat_train_value": float(train[name].iloc[end_train[j]]),
            "longest_flat_train_end": str(train[TIME_COLUMN].iloc[end_train[j]]),
            "longest_flat_test_value": float(test[name].iloc[end_test[j]]),
            "longest_flat_test_end": str(test[TIME_COLUMN].iloc[end_test[j]]),
            "share_in_flat_runs_train": float(run_train[:, j].sum() / max(present_train[j], 1)),
            "share_in_flat_runs_test": float(run_test[:, j].sum() / max(present_test[j], 1)),
            "train_mean": float(a.mean()), "test_mean": float(b.mean()), "train_std": sd, "test_std": float(b.std()),
            "mean_shift_in_train_sd": float((b.mean() - a.mean()) / sd) if sd > 0 else None,
            "train_p05_p50_p95": [float(q) for q in qa], "test_p05_p50_p95": [float(q) for q in qb],
        })
    return rows


def duplicate_report(frame: pd.DataFrame) -> Dict[str, object]:
    """Tags with identical values, and pairs with |r| above the near-duplicate line."""
    names = tag_columns(frame)
    x = frame[names].to_numpy(float)
    groups: Dict[str, List[str]] = {}
    for j, name in enumerate(names):
        groups.setdefault(hashlib.sha1(np.ascontiguousarray(x[:, j]).tobytes()).hexdigest(), []).append(name)
    exact = [g for g in groups.values() if len(g) > 1]
    corr = frame[names].corr().to_numpy()                # pairwise over non-missing rows
    near = []
    for a, b in np.argwhere(np.triu(np.abs(corr) >= NEAR_DUPLICATE_R, k=1)):
        near.append({"a": names[a], "b": names[b], "r": float(corr[a, b]),
                     "identical": any(names[a] in g and names[b] in g for g in exact)})
    near.sort(key=lambda d: -abs(d["r"]))
    return {"exact_duplicate_groups": exact, "near_duplicate_pairs": near}


def description_report(names: List[str], tags: Optional[pd.DataFrame]) -> Optional[Dict[str, object]]:
    """Compare the data columns with tags.csv (SourceName, Description)."""
    if tags is None:
        return None
    described = dict(zip(tags["SourceName"].astype(str), tags["Description"].astype(str)))
    shared: Dict[str, List[str]] = {}
    for tag, text in described.items():
        shared.setdefault(text, []).append(tag)
    return {
        "tags_in_tags_file": int(len(described)),
        "data_columns_without_description": [n for n in names if n not in described],
        "described_but_not_in_data": [t for t in described if t not in names],
        "descriptions_shared_by_several_tags": {k: v for k, v in shared.items() if len(v) > 1},
        "descriptions": {n: described[n] for n in names if n in described},
    }


def audit_frames(train: pd.DataFrame, test: pd.DataFrame, tags: Optional[pd.DataFrame] = None) -> Dict[str, object]:
    """Pure analysis of the training and test frames (time column plus tag columns)."""
    if TIME_COLUMN not in train.columns or list(train.columns) != list(test.columns):
        raise ValueError(f"train and test need the same columns, starting with {TIME_COLUMN}")
    names = tag_columns(train)
    t_train, t_test = time_report(train[TIME_COLUMN]), time_report(test[TIME_COLUMN])
    join = float((test[TIME_COLUMN].iloc[0] - train[TIME_COLUMN].iloc[-1]) / pd.Timedelta(minutes=1))
    run_train, run_test = in_flat_run(train), in_flat_run(test)
    rows = tag_report(train, test, run_train, run_test)
    descriptions = description_report(names, tags)
    if descriptions:
        for row in rows:
            row["description"] = descriptions["descriptions"].get(row["tag"])
    return {
        "shape": {"train_rows": int(len(train)), "test_rows": int(len(test)), "tags": len(names)},
        "time": {"train": t_train, "test": t_test, "join_gap_minutes": join,
                 "test_continues_train": bool(join == STEP_SECONDS / 60)},
        "blank": {"train": blank_report(train), "test": blank_report(test)},
        "flat_together": {"train": flat_together(train, run_train), "test": flat_together(test, run_test)},
        "tags": rows,
        "tags_scaled_to_0_1": int(sum(r["min"] == 0.0 and r["max"] == 1.0 for r in rows)),
        "duplicates": duplicate_report(pd.concat([train, test], ignore_index=True)),
        "label_like_columns": [c for c in train.columns if any(h in str(c).lower() for h in LABEL_HINTS)],
        "tags_file": descriptions,
    }


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def inventory(root: Path) -> Dict[str, object]:
    """Size and SHA-256 of the three plant files; only counts for every other folder."""
    plant = root / PLANT_DIR
    files = [{"file": f"{PLANT_DIR}/{name}", "bytes": (plant / name).stat().st_size,
              "sha256": sha256_of(plant / name)} for name in FILES.values()]
    others = {}
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and p.name != PLANT_DIR):
        members = [f for f in folder.rglob("*") if f.is_file()]
        others[folder.name] = {"files": len(members), "bytes": int(sum(f.stat().st_size for f in members))}
    return {"plant_files": files, "other_folders_counted_not_read": others}


def render_markdown(report: Dict[str, object]) -> str:
    s, t, b = report["shape"], report["time"], report["blank"]
    lines = [
        "# NETL EDX DANCE4CFDD plant data audit", "",
        f"Run `{report['run_id']}`. {s['train_rows']:,} training rows and {s['test_rows']:,} test rows, "
        f"{s['tags']} tags. Values are normalised by the provider, so physical units cannot be recovered.", "",
        f"- Training {t['train']['first']} to {t['train']['last']}; test {t['test']['first']} to {t['test']['last']}. "
        f"Test continues training: {t['test_continues_train']} (gap {t['join_gap_minutes']:g} min).",
        f"- Step sizes in seconds: training {t['train']['step_seconds']}, test {t['test']['step_seconds']}; "
        f"duplicates {t['train']['duplicates']} and {t['test']['duplicates']}.",
        f"- Blank minutes (every tag missing): training {b['train']['blank_rows']:,}, test {b['test']['blank_rows']:,}. "
        f"Whole blank days: {len(b['train']['whole_blank_days'])} and {len(b['test']['whole_blank_days'])}; "
        f"on the 1st of a month: {b['train']['whole_blank_days_on_first_of_month']} and "
        f"{b['test']['whole_blank_days_on_first_of_month']}. Rows with only some tags missing: "
        f"{b['train']['rows_with_some_but_not_all_tags_missing']} and {b['test']['rows_with_some_but_not_all_tags_missing']}.",
        f"- Tags scaled to exactly 0 and 1 over both files: {report['tags_scaled_to_0_1']} of {s['tags']}.",
        f"- Label-like columns: {report['label_like_columns'] or 'none'}. Exact duplicate tag groups: "
        f"{len(report['duplicates']['exact_duplicate_groups'])}; near-duplicate pairs: {len(report['duplicates']['near_duplicate_pairs'])}.",
        "",
        "## Blank days", "",
        "Training: " + (", ".join(b["train"]["whole_blank_days"]) or "none") + ".", "",
        "Test: " + (", ".join(b["test"]["whole_blank_days"]) or "none") + ".", "",
        "## Tags flat at the same time", "",
        f"A tag is flat when its value repeats exactly for {FLAT_REPORT_SAMPLES} minutes or more. For each share of tags, the minutes "
        "in which at least that share is flat at once, and the longest unbroken stretch. All four shares are shown; none is selected. "
        "A blank day beside a stretch hides where it really starts or ends.", "",
        "| file | at least | minutes | share of non-blank minutes | longest stretch |", "|---|---|---|---|---|",
    ]
    for part in ("train", "test"):
        for level, ft in report["flat_together"][part].items():
            ls = ft["longest_stretch"]
            where = f"{ls['start']} to {ls['end']} ({ls['minutes'] / 1440:.1f} days)" if ls else "none"
            lines.append(f"| {part} | {float(level):.0%} of tags | {ft['flagged_minutes']:,} | {100 * ft['share_of_non_blank_minutes']:.1f}% | {where} |")
    lines += [
        "", "## Tags", "",
        "| tag | description | decimals | minutes in flat runs, train / test | longest flat train (min, value, ends) | longest flat test (min, value, ends) | test mean shift (train SD) |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in report["tags"]:
        shift = "n/a" if r["mean_shift_in_train_sd"] is None else f"{r['mean_shift_in_train_sd']:+.2f}"
        lines.append(f"| {r['tag']} | {r.get('description') or ''} | {r['decimals']} | "
                     f"{100 * r['share_in_flat_runs_train']:.1f}% / {100 * r['share_in_flat_runs_test']:.1f}% | "
                     f"{r['longest_flat_train']} at {r['longest_flat_train_value']:g}, {r['longest_flat_train_end'][:16]} | "
                     f"{r['longest_flat_test']} at {r['longest_flat_test_value']:g}, {r['longest_flat_test_end'][:16]} | {shift} |")
    shared = (report.get("tags_file") or {}).get("descriptions_shared_by_several_tags") or {}
    if shared:
        lines += ["", "Descriptions shared by several tags: " + "; ".join(f"{k}: {', '.join(v)}" for k, v in shared.items()) + "."]
    lines += ["", "Files: " + "; ".join(f"{f['file']} {f['bytes']:,} B sha256 {f['sha256'][:16]}..."
                                        for f in report["inventory"]["plant_files"]) + ".", ""]
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--folder", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args(argv)

    plant = args.folder / PLANT_DIR
    train = pd.read_csv(plant / FILES["train"], parse_dates=[TIME_COLUMN])
    test = pd.read_csv(plant / FILES["test"], parse_dates=[TIME_COLUMN])
    tags_path = plant / FILES["tags"]
    report = audit_frames(train, test, pd.read_csv(tags_path) if tags_path.exists() else None)
    created = datetime.now(timezone.utc)
    code = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report.update(run_id=f"{created:%Y%m%dT%H%M%SZ}-{code[:8]}", created_utc=created.isoformat(),
                  inventory=inventory(args.folder))

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "netl_edx_audit.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (args.out / "netl_edx_audit.md").write_text(render_markdown(report), encoding="utf-8")
    print(f"wrote {args.out}; {report['shape']['train_rows']} + {report['shape']['test_rows']} rows x {report['shape']['tags']} tags")
    return 0


if __name__ == "__main__":
    sys.exit(main())
