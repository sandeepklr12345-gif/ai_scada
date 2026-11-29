"""CEA cut rows: every pair checked against its PDF as two printed halves.

    python -m scripts.outage_risk.cea_cut_row_check --register-dir DIR [--out DIR]

The repair joins the two printed halves of a table row that straddles a page break. This check takes every
pair the repair finds and matches each half, as parsed, token for token on its own page of its own PDF
(the top half on page p, the bottom half on page p+1) with the same function the sample uses. Settings are
in ``config/cea_cut_row_check_protocol.json``, written before any cut row was checked. Read-only on the
register folder. Needs poppler's ``pdftotext`` on PATH.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from scripts.outage_risk import cea_descriptive as cd
from scripts.outage_risk import cea_repair as cr
from scripts.outage_risk.elia_data import PROJECT_ROOT, sha256_file
from scripts.outage_risk.evaluate import _clean, _code_fingerprint, _git

PROTOCOL_PATH = PROJECT_ROOT / "config" / "cea_cut_row_check_protocol.json"
DEFAULT_OUT = cd.DEFAULT_OUT
MAX_LISTED = 100


def load_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text(encoding="utf-8"))
    for key in ("declared_utc", "inputs_fixed_by_hash", "check", "reporting", "outputs"):
        if key not in protocol:
            raise ValueError(f"protocol lacks '{key}'")
    return protocol


def check_fixed_inputs(protocol: dict, repair_path: Path) -> dict:
    spec = protocol["inputs_fixed_by_hash"]["repair_protocol"]
    digest = sha256_file(Path(repair_path))
    if digest != spec["sha256"]:
        raise ValueError(f"{spec['file']} differs from the hash declared in the cut-row protocol")
    return {"repair_protocol": {"file": spec["file"], "sha256": digest}}


def half_checks(daily: pd.DataFrame, top: np.ndarray) -> Dict[str, list]:
    """Checks keyed by PDF file: (id, 'listed', row). Pair n has ids 2n (top half) and 2n+1 (bottom half)."""
    by_file: Dict[str, list] = defaultdict(list)
    tops, bottoms = daily.iloc[top].to_dict("records"), daily.iloc[top + 1].to_dict("records")
    for n, (a, b) in enumerate(zip(tops, bottoms)):
        by_file[a["source_file"]].append((2 * n, "listed", a))
        by_file[b["source_file"]].append((2 * n + 1, "listed", b))
    return by_file


def run_pdf_checks(register_dir: Path, by_file: Dict[str, list], workers: int) -> Dict[int, str]:
    """Match every half on its page; only the PDFs that hold a cut row are read."""
    jobs = [(Path(register_dir) / "raw" / "cea" / name, 0, checks) for name, checks in sorted(by_file.items())]
    statuses: Dict[int, str] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for _name, _found, _expected, results in pool.map(cd._pdf_job, jobs):
            statuses.update(results)
    return statuses


def summarise(daily: pd.DataFrame, top: np.ndarray, statuses: Dict[int, str], files: int) -> dict:
    top_status = pd.Series([statuses.get(2 * n, "not_run") for n in range(len(top))])
    bottom_status = pd.Series([statuses.get(2 * n + 1, "not_run") for n in range(len(top))])
    passes = (top_status == "strict") & (bottom_status == "strict")
    pairs = daily.iloc[top][["source_file", "state", "unit_no", "start", "station", "page"]].reset_index(drop=True)
    bottom = daily.iloc[top + 1][["station", "page"]].reset_index(drop=True)
    pairs["bottom_station"], pairs["bottom_page"] = bottom["station"], bottom["page"]
    pairs["top_status"], pairs["bottom_status"], pairs["passes"] = top_status, bottom_status, passes
    failing = pairs[~pairs["passes"]]
    by_state = pairs.groupby("state")["passes"].agg(pairs="size", passing="sum")
    return {
        "pairs": int(len(pairs)), "pairs_passing": int(passes.sum()), "pdf_files_read": int(files),
        "top_half_status": {k: int(v) for k, v in Counter(top_status).items()},
        "bottom_half_status": {k: int(v) for k, v in Counter(bottom_status).items()},
        "bottom_page_is_next_page": bool((pairs["bottom_page"].astype(int) == pairs["page"].astype(int) + 1).all()),
        "by_state": {s: {"pairs": int(r["pairs"]), "passing": int(r["passing"])} for s, r in by_state.iterrows()},
        "failing_pairs": [{"file": r.source_file, "page_top": r.page, "page_bottom": r.bottom_page, "state": r.state,
                           "unit_no": r.unit_no, "start": r.start, "station_top": r.station, "station_bottom": r.bottom_station,
                           "top_status": r.top_status, "bottom_status": r.bottom_status}
                          for r in failing.head(MAX_LISTED).itertuples()],
        "failing_pairs_listed": int(min(len(failing), MAX_LISTED)),
    }


def run_check(register_dir: Path, workers: int, verify: bool = True) -> dict:
    daily, _register, meta = cd.load_inputs(Path(register_dir), verify=verify)
    daily = daily.reset_index(drop=True)
    top, stats = cr.find_pairs(daily)
    by_file = half_checks(daily, top)
    statuses = run_pdf_checks(register_dir, by_file, workers)
    return {"inputs": meta, "pair_search": stats, **summarise(daily, top, statuses, len(by_file))}


def build_report(register_dir: Path, protocol_path: Path = PROTOCOL_PATH, repair_path: Path = cr.PROTOCOL_PATH,
                 workers: int = 8, verify: bool = True) -> dict:
    protocol = load_protocol(protocol_path)
    fixed = check_fixed_inputs(protocol, repair_path)
    created = datetime.now(timezone.utc)
    module_hash = _code_fingerprint()
    report = {
        "run_id": created.strftime("%Y%m%dT%H%M%SZ") + "-" + module_hash[:8],
        "created_utc": created.isoformat(),
        "scope": "Every cut row of the CEA daily outage reports checked against its PDF as two printed halves. Research only.",
        "origin": "DERIVED",
        "label": protocol.get("label", "post hoc"),
        "protocol": {"file": Path(protocol_path).name, "sha256": sha256_file(Path(protocol_path)),
                     "declared_utc": protocol["declared_utc"], "content": protocol},
        "inputs_fixed_by_hash": fixed,
        "code": {"git_head": _git("rev-parse", "HEAD"), "git_branch": _git("branch", "--show-current"),
                 "module_sha256": module_hash},
        "results": run_check(register_dir, workers, verify),
    }
    return _clean(report)


def render_markdown(report: dict) -> str:
    r = report["results"]
    pct = 100 * r["pairs_passing"] / r["pairs"] if r["pairs"] else 0.0
    L = [
        "# CEA cut rows checked against the PDFs", "",
        f"Run `{report['run_id']}`. Protocol `{report['protocol']['file']}` (SHA-256 `{report['protocol']['sha256'][:12]}`, "
        f"declared {report['protocol']['declared_utc']}), written before any cut row was checked. **Post hoc**, added at the "
        "project owner's request after the adoption sample reached only 2 cut rows. Nothing is committed, so this is a declared "
        "protocol, not a registered pre-registration.", "",
        f"**{r['pairs_passing']} of {r['pairs']} pairs pass ({pct:.1f}%):** both printed halves match their parsed text token for "
        f"token on their own page, the top half on page p and the bottom half on page p+1. {r['pdf_files_read']} PDFs were read.", "",
        f"- Top half status: {r['top_half_status']}.",
        f"- Bottom half status: {r['bottom_half_status']}.",
        f"- Bottom half is always on the page after the top half: {r['bottom_page_is_next_page']}.", ""]
    if r["failing_pairs"]:
        L += [f"## Failing pairs ({r['failing_pairs_listed']} listed)", "",
              "| File | Pages | State | Unit | Start | Top half | Bottom half | Statuses |", "|---|---|---|---|---|---|---|---|"]
        L += [f"| {f['file']} | {f['page_top']}, {f['page_bottom']} | {f['state']} | {f['unit_no']} | {f['start']} | "
              f"{f['station_top']} | {f['station_bottom']} | {f['top_status']} / {f['bottom_status']} |" for f in r["failing_pairs"]]
        L.append("")
    L += ["## By state", "", "| State | Pairs | Passing |", "|---|---|---|"]
    L += [f"| {s} | {v['pairs']} | {v['passing']} |" for s, v in sorted(r["by_state"].items())]
    L += ["", "## What this shows and does not show", "",
          "- Each printed half is what was parsed, and the halves sit on consecutive pages.",
          "- That a bottom half belongs to the top half rests on the equality of unit, MW columns, start and return, which the pair "
          "rule already requires, and on the 400-of-400 agreement of joined names with uncut listings (repair report).", ""]
    return "\n".join(L)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--register-dir", required=True, type=Path)
    parser.add_argument("--protocol", type=Path, default=PROTOCOL_PATH)
    parser.add_argument("--repair-protocol", type=Path, default=cr.PROTOCOL_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--allow-hash-mismatch", action="store_true", help="skip the manifest hash check")
    args = parser.parse_args(argv)
    if shutil.which("pdftotext") is None:
        parser.error("pdftotext (poppler) is required")
    report = build_report(args.register_dir, args.protocol, args.repair_protocol, args.workers, verify=not args.allow_hash_mismatch)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "cea_cut_row_check.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.out / "cea_cut_row_check.md").write_text(render_markdown(report), encoding="utf-8")
    r = report["results"]
    print(f"wrote {args.out}: {r['pairs_passing']} of {r['pairs']} cut rows pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
