"""Independent audit of the outage register that lives outside the repositories.

    python -m scripts.data_audit.outage_register_audit --register-dir DIR [--merged-repo DIR]

DIR is the folder holding ``raw/``, ``interim/`` and ``register/`` (the CEA PDFs,
Elexon JSON, parsed rows and the combined event register). Three checks:

1. Integrity: every stored file against the SHA-256 and size its manifest records
   (and the register CSV against the hash in its data sheet). With --merged-repo,
   the merged project's ``data/manifest.json`` is checked the same way.
2. Register numbers: headline counts in the register's own data sheet recomputed
   from ``register/outage_events.csv``.
3. CEA parse check, a census of every parsed row: the PDFs were parsed with
   pdfplumber (table geometry). Here the text is extracted again with poppler's
   ``pdftotext -raw`` (content-stream order), where each table row's cells come
   out in one contiguous run (state, station, planned MW, unit, forced major MW,
   forced minor MW, start, others MW, return, reason). Each parsed row must
   reproduce that run exactly ("strict"); failing that, all its tokens must sit
   near its start time ("window", weaker); otherwise it is reported.

Nothing is written next to the data. Needs poppler's ``pdftotext`` on PATH.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from math import sqrt
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = PROJECT_ROOT / "reports" / "data_audit"
NUMBER = re.compile(r"^[\d,]+(\.\d+)?$")
CONTROL_ROWS = 2000
SEED = 20261119

# Headline numbers stated in the register's own DATASHEET.md (built 2026-11-12).
STATED = {
    "events_CEA_NPP_DGR10": 7752, "events_ELEXON_REMIT": 7383, "events_ELIA_ODS202": 1177,
    "stations_CEA": 272, "units_CEA": 797, "units_ELEXON": 104, "units_ELIA": 18,
    "cea_not_stated_class": 1736, "cea_not_published_end": 849,
    "cea_ongoing_at_window_end": 153, "cea_left_truncated": 187,
    "elexon_active": 2629, "elexon_dismissed": 2433, "elexon_inactive": 2321,
    "cea_daily_rows": 51952,
}
STATED_UNKNOWN_SHARE = {"CEA_NPP_DGR10": 0.017, "ELEXON_REMIT": 0.22, "ELIA_ODS202": 0.55}


# --------------------------------------------------------------------------
# 1. integrity
# --------------------------------------------------------------------------

def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_files(items: Iterable[Tuple[str, Path, str, Optional[int]]]) -> Dict[str, object]:
    """(label, path, expected sha256, expected size or None) -> counts and problems."""
    problems: List[Dict[str, str]] = []
    n = 0
    for label, path, sha, size in items:
        n += 1
        if not path.is_file():
            problems.append({"file": label, "problem": "missing"})
        elif size is not None and path.stat().st_size != size:
            problems.append({"file": label, "problem": "size differs"})
        elif sha256_file(path) != sha:
            problems.append({"file": label, "problem": "sha256 differs"})
    return {"checked": n, "problems": problems}


def manifest_items(register_dir: Path) -> Dict[str, List[Tuple[str, Path, str, Optional[int]]]]:
    raw = register_dir / "raw"
    cea = json.loads((raw / "cea" / "manifest.json").read_text(encoding="utf-8"))
    elexon = json.loads((raw / "elexon" / "manifest.json").read_text(encoding="utf-8"))["files"]
    out = {
        "cea_pdfs": [(v["file"], raw / "cea" / v["file"], v["sha256"], v.get("size_bytes"))
                     for v in cea.values() if v.get("status") == "ok"],
        "elexon_json": [(k, raw / "elexon" / k, v["sha256"], v.get("size_bytes"))
                        for k, v in elexon.items()],
    }
    sheet = (register_dir / "DATASHEET.md")
    match = re.search(r"SHA-256\s+`([0-9a-f]{64})`", sheet.read_text(encoding="utf-8")) if sheet.is_file() else None
    if match:
        out["register_csv"] = [("register/outage_events.csv", register_dir / "register" / "outage_events.csv",
                                match.group(1), None)]
    return out


def merged_manifest_items(repo: Path) -> List[Tuple[str, Path, str, Optional[int]]]:
    manifest = json.loads((repo / "data" / "manifest.json").read_text(encoding="utf-8"))
    return [(f["path"], repo / f["path"], f["sha256"], f.get("size_bytes")) for f in manifest["files"]]


# --------------------------------------------------------------------------
# 2. register numbers
# --------------------------------------------------------------------------

def register_checks(events: pd.DataFrame, cea_daily_rows: Optional[int] = None) -> List[Dict[str, object]]:
    by = {s: g for s, g in events.groupby("source_id")}
    cea, elx, elia = by["CEA_NPP_DGR10"], by["ELEXON_REMIT"], by["ELIA_ODS202"]
    actual: Dict[str, object] = {
        "events_CEA_NPP_DGR10": len(cea), "events_ELEXON_REMIT": len(elx), "events_ELIA_ODS202": len(elia),
        "stations_CEA": cea["station_name"].nunique(),
        "units_CEA": len(cea[["station_name", "unit_name"]].drop_duplicates()),
        "units_ELEXON": elx["unit_name"].nunique(), "units_ELIA": elia["unit_name"].nunique(),
        "cea_not_stated_class": int(cea["outage_class_source"].str.startswith("not stated").sum()),
        "cea_not_published_end": int((cea["end_kind"] == "not_published").sum()),
        "cea_ongoing_at_window_end": int((cea["end_kind"] == "ongoing_at_window_end").sum()),
        "cea_left_truncated": int(cea["left_truncated"].astype(str).str.lower().eq("true").sum()),
        "elexon_active": int((elx["event_status_source"] == "Active").sum()),
        "elexon_dismissed": int((elx["event_status_source"] == "Dismissed").sum()),
        "elexon_inactive": int((elx["event_status_source"] == "Inactive").sum()),
    }
    if cea_daily_rows is not None:
        actual["cea_daily_rows"] = cea_daily_rows
    rows = [{"check": k, "stated": STATED[k], "actual": v, "ok": STATED[k] == v}
            for k, v in actual.items()]
    for source, stated in STATED_UNKNOWN_SHARE.items():
        share = float((by[source]["cause_group"] == "unknown").mean())
        rows.append({"check": f"unknown_cause_share_{source}", "stated": stated,
                     "actual": round(share, 3), "ok": abs(share - stated) < 0.0051})
    return rows


# --------------------------------------------------------------------------
# 3. CEA parse check against poppler text
# --------------------------------------------------------------------------

def norm_tokens(text: str) -> List[str]:
    return [t.replace(",", "") if NUMBER.match(t) else t for t in text.split()]


def expected_run(row: Dict[str, str]) -> Tuple[List[str], int]:
    """Token run a row should produce in stream order, and the index of its start date."""
    start_date, start_time = row["start"].split()
    head = (row["state"].split() + row["station"].split()
            + [row["planned_mw"], row["unit_no"], row["forced_major_mw"], row["forced_minor_mw"]])
    run = head + [start_date, start_time, row["others_mw"]]
    run += row["return"].split() if row["return"] else []
    run += row["reason"].split()
    return run, len(head)


def index_starts(tokens: Sequence[str]) -> Dict[Tuple[str, str], List[int]]:
    """Positions of every 'dd/mm/yyyy hh:mm' pair in a page, for anchoring rows."""
    found: Dict[Tuple[str, str], List[int]] = defaultdict(list)
    for i in range(len(tokens) - 1):
        if "/" in tokens[i] and ":" in tokens[i + 1]:
            found[(tokens[i], tokens[i + 1])].append(i)
    return found


def match_row(tokens: Sequence[str], starts: Dict[Tuple[str, str], List[int]],
              row: Dict[str, str]) -> str:
    """'strict' | 'window' | 'fail' | 'no_anchor'."""
    run, k = expected_run(row)
    anchors = starts.get(tuple(row["start"].split()), [])
    if not anchors:
        return "no_anchor"
    n = len(run)
    for i in anchors:
        s = i - k
        if s >= 0 and list(tokens[s:s + n]) == run:
            return "strict"
    need = Counter(run)
    for i in anchors:
        have = Counter(tokens[max(0, i - n - 3): i + n + 3])
        if all(have[t] >= c for t, c in need.items()):
            return "window"
    return "fail"


def pdf_pages(path: Path) -> List[List[str]]:
    out = subprocess.run(["pdftotext", "-raw", str(path), "-"], capture_output=True, check=True)
    pages = out.stdout.decode("utf-8", errors="replace").split("\f")
    return [norm_tokens(p) for p in pages]


def wilson(k: int, n: int, z: float = 1.96) -> Tuple[float, float]:
    """95% Wilson interval for a proportion k/n."""
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def _check_pdf(args) -> Tuple[List[Tuple[int, str]], List[Tuple[int, str]]]:
    path, rows, controls = args
    pages = pdf_pages(path)
    starts = [index_starts(p) for p in pages]

    def classify(row: Dict[str, str]) -> str:
        page = int(row["page"]) - 1
        return "no_anchor" if page >= len(pages) else match_row(pages[page], starts[page], row)

    return ([(i, classify(r)) for i, r in rows], [(i, classify(r)) for i, r in controls])


def swap_major_minor(row: Dict[str, str]) -> Dict[str, str]:
    """A deliberately wrong copy of a row (forced major and minor MW exchanged)."""
    return {**row, "forced_major_mw": row["forced_minor_mw"], "forced_minor_mw": row["forced_major_mw"]}


def cea_census(register_dir: Path, workers: int = 8) -> Dict[str, object]:
    rows = pd.read_csv(register_dir / "interim" / "cea_daily_rows.csv", dtype=str, keep_default_na=False)
    records = rows.to_dict("records")
    by_file: Dict[str, List[Tuple[int, Dict[str, str]]]] = defaultdict(list)
    for i, rec in enumerate(records):
        by_file[rec["source_file"]].append((i, rec))
    # negative control: rows whose major and minor MW differ, copied with the two swapped
    differs = rows.index[rows["forced_major_mw"] != rows["forced_minor_mw"]]
    picked = set(pd.Series(differs).sample(min(CONTROL_ROWS, len(differs)), random_state=SEED).tolist())
    controls: Dict[str, List[Tuple[int, Dict[str, str]]]] = defaultdict(list)
    for i in picked:
        controls[records[i]["source_file"]].append((i, swap_major_minor(records[i])))
    jobs = [(register_dir / "raw" / "cea" / f, items, controls.get(f, [])) for f, items in by_file.items()]
    status = [""] * len(records)
    control_status: List[str] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for result, control in pool.map(_check_pdf, jobs):
            for i, s in result:
                status[i] = s
            control_status += [s for _, s in control]
    rows["status"] = status
    counts = Counter(status)
    n = len(rows)
    bad = rows[rows["status"].isin(["fail", "no_anchor"])]
    lo_any, hi_any = wilson(int(len(bad)), n)
    by_month = (rows.assign(month=rows["report_date"].str[:7])
                .groupby("month")["status"].value_counts().unstack(fill_value=0))
    return {
        "rows": n, "pdfs": len(by_file),
        "strict": int(counts["strict"]), "window_only": int(counts["window"]),
        "fail": int(counts["fail"]), "no_anchor": int(counts["no_anchor"]),
        "strict_rate": counts["strict"] / n,
        "negative_control": {"rows": len(control_status),
                             "wrongly_strict": control_status.count("strict"),
                             "detected_rate": 1 - control_status.count("strict") / max(len(control_status), 1)},
        "unconfirmed_rate_ci95": [lo_any, hi_any],
        "by_month": {m: {k: int(v) for k, v in r.items()} for m, r in by_month.iterrows()},
        "unconfirmed_rows": bad[["report_date", "page", "station", "unit_no", "start", "status"]]
                            .head(40).to_dict("records"),
    }


# --------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------

def render_markdown(report: Dict[str, object]) -> str:
    c = report["cea_census"]
    lines = ["# Outage register audit", "",
             f"Run `{report['run_id']}`. Register folder is outside this repository and was only read.", "",
             "## Integrity", ""]
    for name, res in report["integrity"].items():
        lines.append(f"- {name}: {res['checked']} files checked, {len(res['problems'])} problem(s).")
    lines += ["", "## Register numbers against its data sheet", "",
              "| check | stated | recomputed | ok |", "|---|---|---|---|"]
    lines += [f"| {r['check']} | {r['stated']} | {r['actual']} | {r['ok']} |" for r in report["register_checks"]]
    lo, hi = c["unconfirmed_rate_ci95"]
    lines += ["", "## CEA parse check against an independent text extraction", "",
              f"{c['rows']:,} parsed rows from {c['pdfs']} PDFs. Strict match (all ten cells in order): "
              f"{c['strict']:,} ({c['strict_rate']:.3%}). Window match only: {c['window_only']}. "
              f"Not confirmed: {c['fail'] + c['no_anchor']} (fail {c['fail']}, no anchor {c['no_anchor']}); "
              f"95% interval for the unconfirmed share {lo:.3%} to {hi:.3%}.", "",
              f"Negative control: {c['negative_control']['rows']:,} real rows copied with forced major and minor MW "
              f"swapped; {c['negative_control']['wrongly_strict']} still passed the strict check "
              f"(detected {c['negative_control']['detected_rate']:.2%}).", ""]
    if c["unconfirmed_rows"]:
        lines += ["| report day | page | station | unit | start | status |", "|---|---|---|---|---|---|"]
        lines += [f"| {r['report_date']} | {r['page']} | {r['station']} | {r['unit_no']} | {r['start']} | {r['status']} |"
                  for r in c["unconfirmed_rows"]]
    return "\n".join(lines) + "\n"


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--register-dir", type=Path, required=True)
    parser.add_argument("--merged-repo", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--skip-census", action="store_true")
    args = parser.parse_args(argv)
    if not args.skip_census and shutil.which("pdftotext") is None:
        parser.error("pdftotext (poppler) is required for the CEA census; use --skip-census to omit it")

    d = args.register_dir
    integrity = {name: verify_files(items) for name, items in manifest_items(d).items()}
    if args.merged_repo:
        integrity["merged_repo_manifest"] = verify_files(merged_manifest_items(args.merged_repo))

    events = pd.read_csv(d / "register" / "outage_events.csv", low_memory=False)
    census = None if args.skip_census else cea_census(d)
    checks = register_checks(events, census["rows"] if census else None)

    created = datetime.now(timezone.utc)
    code = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report = {"run_id": f"{created:%Y%m%dT%H%M%SZ}-{code[:8]}", "created_utc": created.isoformat(),
              "integrity": integrity, "register_checks": checks, "cea_census": census}
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "outage_register_audit.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    if census:
        (args.out / "outage_register_audit.md").write_text(render_markdown(report), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
