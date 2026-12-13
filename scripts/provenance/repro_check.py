"""Offline reproducibility check of the committed repository.

    python -m scripts.provenance.repro_check            # fast: hashes, protocols, run ids, claims register, code drift
    python -m scripts.provenance.repro_check --tests    # the same, then the whole test suite

It checks what can be checked without the external input data (Elia, Elexon, CEA, NETL, gas turbine):

  checksums   every tracked raw file matches SHA256SUMS
  claims      docs/claims_register.csv is well formed
  protocols   every declared-protocol file named in a report still has the SHA-256 the report recorded,
              so the settings are the ones the run used
  run ids     every run id cited in the claims register belongs to a report in reports/
  code        for each report, whether the code that made it is unchanged (informational: an older report
              is the record of older code, and is not a failure)

Exit status 1 means a failure in the first four. Input data files kept outside the repository are not
checked here; their hashes are recorded inside each report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.claims.check_claims import load_claims, validate  # noqa: E402
from scripts.provenance.sha256sums import (  # noqa: E402
    SUMS_NAME,
    check_sums,
    parse_sums,
    sha256_file,
    tracked_raw_files,
)

HEX64 = re.compile(r"^[0-9a-f]{64}$")
RUN_ID = re.compile(r"\d{8}T\d{6}Z-[0-9a-f]{8}")

# Report (relative to reports/) -> the script whose raw bytes give the run id's code part. Everything under
# reports/outage_risk/ uses the outage fingerprint instead (see outage_fingerprint).
SCRIPT_OF = {
    "data_audit/gas_turbine_audit.json": "scripts/data_audit/gas_turbine_audit.py",
    "data_audit/netl_edx_audit.json": "scripts/data_audit/netl_edx_audit.py",
    "data_audit/outage_register_audit.json": "scripts/data_audit/outage_register_audit.py",
    "data_audit/unit1_audit.json": "scripts/data_audit/unit1_audit.py",
    "fault_detection/netl_edx_detection.json": "scripts/fault_detection/netl_edx_detection.py",
    "forecasting/delta_benchmark.json": "scripts/forecasting_eval/delta_benchmark.py",
    "forecasting/unit1_forecast_eval.json": "scripts/forecasting_eval/unit1_eval.py",
    "virtual_sensors/unit2_tey_card.json": "scripts/virtual_sensors/tey_eval.py",
    "virtual_sensors/unit1_sensor_card.json": "scripts/virtual_sensors/unit1_sensor_eval.py",
}


def load_reports(root: Path) -> Dict[str, Dict[str, Any]]:
    """Every JSON report under reports/ keyed by its path relative to reports/ (forward slashes)."""
    out: Dict[str, Dict[str, Any]] = {}
    base = root / "reports"
    for path in sorted(base.rglob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            out[path.relative_to(base).as_posix()] = data
    return out


def _walk(node: Any, depth: int = 0) -> Iterator[Tuple[str, Dict[str, Any]]]:
    if depth > 5 or not isinstance(node, dict):
        return
    for key, value in node.items():
        if isinstance(value, dict):
            yield key, value
            yield from _walk(value, depth + 1)


def recorded_files(report: Dict[str, Any]) -> List[Tuple[str, str]]:
    """(repo-relative path, recorded sha256) for every config or report file a report fixed by hash.

    A block with a ``file`` ending .json and a ``sha256`` is a protocol (a bare name lives in config/); a key in
    ``inputs_verified`` that starts with config/ or reports/ is a repo file. Data files outside the repo are skipped.
    """
    found: List[Tuple[str, str]] = []
    for _key, block in _walk(report):
        sha, name = block.get("sha256"), block.get("file")
        if isinstance(sha, str) and HEX64.match(sha) and isinstance(name, str) and name.endswith(".json"):
            found.append((name if "/" in name else f"config/{name}", sha))
    for key, block in (report.get("inputs_verified") or {}).items():
        sha = block.get("sha256") if isinstance(block, dict) else None
        if key.startswith(("config/", "reports/")) and isinstance(sha, str) and HEX64.match(sha):
            found.append((key, sha))
    return sorted(set(found))


def check_protocols(root: Path, reports: Dict[str, Dict[str, Any]]) -> Tuple[List[str], int]:
    """Problems, and how many recorded hashes were compared."""
    problems: List[str] = []
    compared = 0
    for name, report in reports.items():
        for rel, sha in recorded_files(report):
            path = root / rel
            if not path.is_file():
                problems.append(f"MISSING  {rel} (named by reports/{name})")
                continue
            compared += 1
            if sha256_file(path) != sha:
                problems.append(f"CHANGED  {rel} no longer matches the hash recorded in reports/{name}")
    return problems, compared


def check_run_ids(root: Path, reports: Dict[str, Dict[str, Any]], rows: List[Dict[str, str]]) -> Tuple[List[str], int]:
    """Register run ids that no report carries, and how many distinct ids the register cites."""
    known = {r.get("run_id") for r in reports.values()}
    cited: Dict[str, str] = {}
    for row in rows:
        for token in RUN_ID.findall(row["run_id"]):
            cited.setdefault(token, row["claim_id"])
    problems = [f"{claim}: run id {token} is in no report under reports/" for token, claim in sorted(cited.items()) if token not in known]
    return problems, len(cited)


def outage_fingerprint(root: Path) -> str:
    """The code fingerprint scripts/outage_risk/evaluate.py records: every outage module and the Elia snapshot pin."""
    digest = hashlib.sha256()
    paths = sorted((root / "scripts" / "outage_risk").glob("*.py"))
    paths.append(root / "config" / "elia_snapshot.json")
    for path in paths:
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def code_drift(root: Path, reports: Dict[str, Dict[str, Any]]) -> Tuple[List[str], List[str]]:
    """(reports made by the code as it is now, reports made by earlier code or code that is not here)."""
    current_outage: Optional[str] = None
    same: List[str] = []
    different: List[str] = []
    for name, report in reports.items():
        suffix = str(report.get("run_id", ""))[-8:]
        if name.startswith("outage_risk/"):
            current_outage = current_outage or outage_fingerprint(root)
            now = current_outage
        elif name in SCRIPT_OF and (root / SCRIPT_OF[name]).is_file():
            now = hashlib.sha256((root / SCRIPT_OF[name]).read_bytes()).hexdigest()
        else:
            different.append(f"{name} (no script mapped)")
            continue
        (same if now.startswith(suffix) else different).append(name)
    return same, different


def run_tests(root: Path) -> int:
    return subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=root).returncode


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--tests", action="store_true", help="also run the whole test suite")
    args = parser.parse_args(argv)
    root = PROJECT_ROOT
    failed = False

    def report(ok: bool, label: str, text: str, details: Optional[List[str]] = None) -> None:
        nonlocal failed
        failed = failed or not ok
        print(f"[{'ok' if ok else 'FAIL'}]   {label:<10} {text}")
        for line in details or []:
            print(f"           {line}")

    sums_path = root / SUMS_NAME
    if sums_path.is_file():
        files = tracked_raw_files(root)
        problems = check_sums(root, parse_sums(sums_path.read_text(encoding="utf-8")), files)
        report(not problems, "checksums", f"{len(files)} tracked raw files vs {SUMS_NAME}", problems)
    else:
        report(False, "checksums", f"{SUMS_NAME} not found")

    rows = load_claims()
    problems = validate(rows)
    report(not problems, "claims", f"{len(rows)} claims in the register", problems)

    reports = load_reports(root)
    problems, compared = check_protocols(root, reports)
    report(not problems, "protocols", f"{compared} recorded file hashes compared across {len(reports)} reports", problems)

    problems, cited = check_run_ids(root, reports, rows)
    report(not problems, "run ids", f"{cited} run ids cited by the register", problems)

    same, different = code_drift(root, reports)
    print(f"[info]   code       {len(same)} of {len(reports)} reports were made by the code as it is now")
    for name in different:
        print(f"           made by earlier code: reports/{name}")

    if args.tests:
        code = run_tests(root)
        report(code == 0, "tests", "whole test suite" if code == 0 else f"pytest exit code {code}")

    print("\nPASS" if not failed else "\nFAIL")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
