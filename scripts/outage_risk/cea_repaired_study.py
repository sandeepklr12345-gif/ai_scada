"""CEA descriptive study on the repaired events, adopted post hoc.

    python -m scripts.outage_risk.cea_repaired_study --register-dir DIR [--out DIR]

The project owner adopted the repaired CEA events on 2026-11-20 after the repair had failed one declared
acceptance count (see cea_repair.py). ``config/cea_adoption_protocol.json`` fixes, by hash, the repair
protocol and the descriptive protocol, and says how the PDF sample is redrawn and checked. This module:

1. stops unless both protocols match their declared hashes and the builder re-implementation reproduces
   every register event on the unrepaired rows;
2. runs the descriptive study on the unrepaired events (no PDF checks) and on the repaired events (with the
   PDF recall check on the rows as parsed and a redrawn sample whose cut rows are checked as two printed halves);
3. writes both sets of headline numbers side by side, with the repair's declared verdict unchanged.

Read-only on the register folder. Needs poppler's ``pdftotext`` on PATH.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from scripts.outage_risk import cea_descriptive as cd
from scripts.outage_risk import cea_repair as cr
from scripts.outage_risk.elia_data import PROJECT_ROOT, sha256_file
from scripts.outage_risk.evaluate import _clean, _code_fingerprint, _git

PROTOCOL_PATH = PROJECT_ROOT / "config" / "cea_adoption_protocol.json"
DEFAULT_OUT = cd.DEFAULT_OUT


def load_protocol(path: Path = PROTOCOL_PATH) -> dict:
    protocol = json.loads(Path(path).read_text(encoding="utf-8"))
    for key in ("declared_utc", "decision", "inputs_fixed_by_hash", "study", "reporting", "outputs"):
        if key not in protocol:
            raise ValueError(f"protocol lacks '{key}'")
    return protocol


def check_fixed_inputs(protocol: dict, repair_path: Path, descriptive_path: Path) -> dict:
    """Stop if either protocol differs from the hash declared in the adoption protocol."""
    fixed = protocol["inputs_fixed_by_hash"]
    actual = {"repair_protocol": sha256_file(Path(repair_path)), "descriptive_protocol": sha256_file(Path(descriptive_path))}
    for name, digest in actual.items():
        if digest != fixed[name]["sha256"]:
            raise ValueError(f"{fixed[name]['file']} differs from the hash declared in the adoption protocol")
    return {name: {"file": fixed[name]["file"], "sha256": digest} for name, digest in actual.items()}


def run_adoption(register_dir: Path, repair_protocol: dict, descriptive_protocol: dict, workers: int, verify: bool = True) -> dict:
    register_dir = Path(register_dir)
    prep = cr.prepare(register_dir, verify)
    if prep["rebuilt"] is None:
        raise ValueError("the builder re-implementation does not reproduce the register on the unrepaired rows "
                         f"({prep['rebuild']['events_where_a_field_differs'] or 'event sets differ'}); the study stops")
    daily, register, meta, repaired = prep["daily"], prep["register"], prep["meta"], prep["repaired"]
    before = cd.run_study(register_dir, descriptive_protocol, None, workers, run_pdf=False, verify=verify,
                          frames=(daily, register, meta))
    after_meta = {**meta, "repaired_rows": int(len(repaired))}
    study = cd.run_study(register_dir, descriptive_protocol, None, workers, run_pdf=True, verify=verify,
                         frames=(repaired, cr.study_register(prep["rebuilt"]), after_meta), recall_daily=daily)
    comparison = {"unrepaired": cr.headline(before), "repaired": cr.headline(study)}
    validation = cr.validate(daily, prep["top"], prep["pairs"])
    verdict = cr.acceptance(validation, prep["rebuild"],
                            comparison["repaired"]["events_in_excess_of_state_unit_start_keys"], repair_protocol)
    return {
        "pairs": cr.pair_statistics(prep["pairs"], len(daily), prep["stats"]),
        "rebuild": prep["rebuild"],
        "declared_repair_verdict": verdict,
        "post_hoc_residual": cr.residual_after_repair(repaired),
        "comparison": comparison,
        "study": study,
    }


def build_report(register_dir: Path, protocol_path: Path = PROTOCOL_PATH, repair_path: Path = cr.PROTOCOL_PATH,
                 descriptive_path: Path = cd.PROTOCOL_PATH, workers: int = 8, verify: bool = True) -> dict:
    protocol = load_protocol(protocol_path)
    fixed = check_fixed_inputs(protocol, repair_path, descriptive_path)
    repair_protocol, descriptive_protocol = cr.load_protocol(repair_path), cd.load_protocol(descriptive_path)
    fixed["repair_protocol"]["declared_utc"] = repair_protocol["declared_utc"]
    fixed["descriptive_protocol"]["declared_utc"] = descriptive_protocol["declared_utc"]
    created = datetime.now(timezone.utc)
    module_hash = _code_fingerprint()
    report = {
        "run_id": created.strftime("%Y%m%dT%H%M%SZ") + "-" + module_hash[:8],
        "created_utc": created.isoformat(),
        "scope": ("Descriptive study of the CEA daily outage report for Indian thermal units, 2025-11-11 to 2026-11-10, on the "
                  "repaired events, adopted post hoc by the project owner. Research only. No rates, no model."),
        "origin": "DERIVED",
        "label": "post hoc adoption after the repair failed one declared acceptance count; not independent of the repair numbers",
        "protocol": {"file": Path(protocol_path).name, "sha256": sha256_file(Path(protocol_path)),
                     "declared_utc": protocol["declared_utc"], "content": protocol},
        "inputs_fixed_by_hash": fixed,
        "code": {"git_head": _git("rev-parse", "HEAD"), "git_branch": _git("branch", "--show-current"),
                 "module_sha256": module_hash},
        "results": run_adoption(register_dir, repair_protocol, descriptive_protocol, workers, verify),
    }
    return _clean(report)


def render_markdown(report: dict) -> str:
    r = report["results"]
    verdict = r["declared_repair_verdict"]
    descriptive = report["inputs_fixed_by_hash"]["descriptive_protocol"]
    inner = {"run_id": report["run_id"], "protocol": {"file": descriptive["file"], "sha256": descriptive["sha256"],
                                                      "declared_utc": descriptive["declared_utc"]}, "results": r["study"]}
    body = cd.render_markdown(inner).split("\n", 1)[1]
    body = body.replace("## Reproduction of the register", "## Consistency of the rebuilt events", 1)
    p, h = r["pairs"], r["post_hoc_residual"]
    stx = r["study"]["post_hoc"]["station_text"]
    after = (f"- After the repair: {stx['station_texts_that_are_part_of_a_longer_text_in_the_same_state']} station texts are still a "
             f"leading or trailing part of a longer text in the same state ({stx['events_with_such_a_station_text']} events), and "
             f"{stx['events_in_excess_of_those_keys']} events ({cd._pct(stx['share_in_excess'])}) share state, unit and start with "
             f"another event under a different station text; {h['events_in_excess_listed_on_the_same_day_under_another_name']} of "
             "those are different stations listed on the same days, so the remainder is mostly not cuts. Renames and spelling "
             "variants are not repaired.")
    body = "\n".join(after if line.startswith("- Station names are cut at page breaks") else line for line in body.split("\n"))
    L = [
        "# CEA daily outage report: descriptive study on the repaired events", "",
        f"Run `{report['run_id']}`. Adoption protocol `{report['protocol']['file']}` (SHA-256 `{report['protocol']['sha256'][:12]}`, "
        f"declared {report['protocol']['declared_utc']}), written before this study was run on the repaired rows. "
        "**Post hoc:** the project owner adopted the repaired events after the repair failed one declared acceptance count. "
        "Nothing is committed, so this is a declared protocol, not a registered pre-registration.", "",
        f"**The repair's declared verdict is unchanged: {verdict['decision']}.** "
        f"Events sharing state, unit and start: {verdict['checks']['events_sharing_state_unit_start']['value']} against a limit of "
        f"{verdict['checks']['events_sharing_state_unit_start']['needs_at_most']}; "
        f"{h['events_in_excess_listed_on_the_same_day_under_another_name']} of the {h['events_in_excess']} in excess are different "
        "stations listed on the same days (post hoc).", "",
        f"{p['pairs']} page-break pairs were joined ({p['rows_in_pairs']} of {p['daily_rows']:,} daily rows). "
        "Settings are those of the descriptive protocol, unchanged; the PDF sample is redrawn from the repaired events, "
        "a cut row is checked as its two printed halves, and the date-time token count is on the rows as parsed.", "",
        "## Unrepaired and repaired side by side", ""] + cr.recount_lines(r["comparison"]["unrepaired"], r["comparison"]["repaired"]) + [
        "", "## Study on the repaired events (the numbers below are the repaired ones)", "",
        "In this run the \"register\" is the set of events rebuilt from the repaired rows with the builder's rules, which "
        "reproduce the stored register on the unrepaired rows; the next section is a consistency check, not a reproduction "
        "of the stored file.", "", body]
    return "\n".join(L)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--register-dir", required=True, type=Path)
    parser.add_argument("--protocol", type=Path, default=PROTOCOL_PATH)
    parser.add_argument("--repair-protocol", type=Path, default=cr.PROTOCOL_PATH)
    parser.add_argument("--descriptive-protocol", type=Path, default=cd.PROTOCOL_PATH)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--allow-hash-mismatch", action="store_true", help="skip the manifest hash check")
    args = parser.parse_args(argv)
    if shutil.which("pdftotext") is None:
        parser.error("pdftotext (poppler) is required")
    report = build_report(args.register_dir, args.protocol, args.repair_protocol, args.descriptive_protocol, args.workers,
                          verify=not args.allow_hash_mismatch)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "cea_descriptive_repaired.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (args.out / "cea_descriptive_repaired.md").write_text(render_markdown(report), encoding="utf-8")
    print(f"wrote {args.out}: {report['results']['study']['decision']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
