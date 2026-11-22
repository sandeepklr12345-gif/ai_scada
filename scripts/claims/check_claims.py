"""Validate docs/claims_register.csv (every paper number mapped to evidence).

    python -m scripts.claims.check_claims

The register maps each number in the paper to the repo, commit, script, data
and run that support it, plus a status. This checker only enforces that rows
are complete and honest about their status; it does not recompute anything.

Statuses
    reproduced          rerun here with a stored script and run id; matches
    reproduced_partly   rerun here; matches in some settings, not all (say which)
    inspected           checked by hand against the data file; no script stored
    recorded_not_rerun  a recorded output in a repo shows it; not rerun here
    not_reproducible    no code or data in any repo reproduces it
    contradicted        a check here disagrees with the claim
    unchecked           not looked at yet
"""

from __future__ import annotations

import csv
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parents[2]
REGISTER = PROJECT_ROOT / "docs" / "claims_register.csv"

COLUMNS = [
    "claim_id", "claim", "source_in_paper", "repo", "commit", "script",
    "data", "run_id", "status", "evidence", "next_action",
]
STATUSES = {
    "reproduced", "reproduced_partly", "inspected", "recorded_not_rerun",
    "not_reproducible", "contradicted", "unchecked",
}
REPOS = {"public", "merged", "none"}
NEEDS_RUN = {"reproduced", "reproduced_partly"}
NEEDS_EVIDENCE = {
    "reproduced", "reproduced_partly", "inspected", "recorded_not_rerun",
    "not_reproducible", "contradicted",
}


def load_claims(path: Path = REGISTER) -> List[Dict[str, str]]:
    with open(path, "r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != COLUMNS:
            raise ValueError(f"columns must be exactly {COLUMNS}, got {reader.fieldnames}")
        return [{k: (v or "").strip() for k, v in row.items()} for row in reader]


def validate(rows: List[Dict[str, str]], root: Optional[Path] = PROJECT_ROOT) -> List[str]:
    """Problems found; an empty list means the register is well formed."""
    problems: List[str] = []
    seen = set()
    for row in rows:
        cid = row["claim_id"] or "<no id>"
        if not row["claim_id"]:
            problems.append("a row has no claim_id")
        elif cid in seen:
            problems.append(f"{cid}: duplicate claim_id")
        seen.add(cid)

        if not row["claim"]:
            problems.append(f"{cid}: empty claim")
        if row["status"] not in STATUSES:
            problems.append(f"{cid}: unknown status {row['status']!r}")
            continue
        if row["repo"] not in REPOS:
            problems.append(f"{cid}: repo must be one of {sorted(REPOS)}")
        status = row["status"]
        if status in NEEDS_EVIDENCE and not row["evidence"]:
            problems.append(f"{cid}: status {status} needs evidence text")
        if status in NEEDS_RUN:
            for field in ("script", "data", "run_id", "commit"):
                if not row[field]:
                    problems.append(f"{cid}: status {status} needs {field}")
        if status == "recorded_not_rerun":
            for field in ("script", "commit"):
                if not row[field]:
                    problems.append(f"{cid}: recorded_not_rerun needs {field} (where it is recorded)")
        if status == "inspected" and not row["data"]:
            problems.append(f"{cid}: inspected needs data")
        if status == "unchecked" and row["evidence"]:
            problems.append(f"{cid}: unchecked rows must not claim evidence")
        if status in {"contradicted", "not_reproducible", "reproduced_partly"} and not row["next_action"]:
            problems.append(f"{cid}: status {status} needs a next_action")

        if root is not None and row["repo"] == "public":
            for item in filter(None, (s.strip() for s in row["script"].split(";"))):
                if item.startswith(("scripts/", "reports/", "docs/", "config/")) and not (
                    root / item
                ).exists():
                    problems.append(f"{cid}: script path not found in this repo: {item}")
    return problems


def summarise(rows: List[Dict[str, str]]) -> Dict[str, int]:
    return dict(Counter(row["status"] for row in rows))


def main() -> int:
    rows = load_claims()
    problems = validate(rows)
    for line in problems:
        print(line)
    print(f"{len(rows)} claims; by status: {summarise(rows)}; {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
