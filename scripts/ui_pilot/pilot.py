"""Facilitator tool for the UI pilot task test (config/ui_pilot_protocol.json, docs/UI_PILOT.md).

  python -X utf8 scripts/ui_pilot/pilot.py check
  python -X utf8 scripts/ui_pilot/pilot.py declare --yes                 # only after the owner approves the settings
  python -X utf8 scripts/ui_pilot/pilot.py sheet P1                      # run sheet for one person
  python -X utf8 scripts/ui_pilot/pilot.py key --person P1 --api http://127.0.0.1:8000
  python -X utf8 scripts/ui_pilot/pilot.py add --person P1 --task T1 --correct y --seconds 42 --confidence 4 --timed-out n
  python -X utf8 scripts/ui_pilot/pilot.py person --person P1 --screen 1920x1080 --seen-before n --live-answer no
  python -X utf8 scripts/ui_pilot/pilot.py summarize

Standard library only. The only network call is GET on the API named by --api (the routes in the protocol); it never
opens a database and never writes to the API. Results go to reports/ui_pilot/ and nowhere else.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import statistics
import subprocess
import sys
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[2]
PROTOCOL = ROOT / "config" / "ui_pilot_protocol.json"
OUT = ROOT / "reports" / "ui_pilot"
TRIAL_COLS = ["utc", "person", "task", "condition", "correct", "seconds", "confidence", "timed_out", "protocol_sha256"]
PEOPLE_COLS = ["utc", "person", "screen", "seen_before", "live_answer", "protocol_sha256"]
MODE = {"A": "Drawing", "B": "3D"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load(path: Path = PROTOCOL) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path = PROTOCOL) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def blocks(protocol: dict, person: str) -> list[tuple[str, str]]:
    """The person's tasks in the order they are run: the block of their starting condition first, tasks ascending."""
    entry = protocol["schedule"]["persons"][person]
    a = sorted(entry["A"])
    b = sorted(t["id"] for t in protocol["tasks"] if t["id"] not in a)
    order = ("A", "B") if entry["start"] == "A" else ("B", "A")
    return [(cond, task) for cond in order for task in (a if cond == "A" else b)]


def check(protocol: dict) -> list[str]:
    """Problems in the design itself (empty list: the schedule matches the rules written in the protocol)."""
    problems: list[str] = []
    tasks = {t["id"] for t in protocol["tasks"]}
    persons = protocol["schedule"]["persons"]
    if len(tasks) != 4:
        problems.append(f"expected 4 tasks, found {len(tasks)}")
    if sorted(persons) != sorted(protocol["participants"]["ids"]):
        problems.append("schedule persons and participants.ids differ")
    cells: Counter = Counter()
    for person, entry in persons.items():
        a = entry["A"]
        if len(set(a)) != 2 or not set(a) <= tasks:
            problems.append(f"{person}: A must be two different known tasks")
            continue
        if entry["start"] not in ("A", "B"):
            problems.append(f"{person}: start must be A or B")
        for cond, task in blocks(protocol, person):
            cells[(task, cond)] += 1
    starts = Counter(e["start"] for e in persons.values())
    if abs(starts["A"] - starts["B"]) > 1:
        problems.append(f"starts are not alternating: A {starts['A']}, B {starts['B']}")
    for task in sorted(tasks):
        for cond in ("A", "B"):
            if cells[(task, cond)] < 2:
                problems.append(f"{task} in {cond} has {cells[(task, cond)]} people (need at least 2)")
    return problems


def declared(protocol: dict) -> bool:
    return protocol.get("declared_utc") is not None


def frontend_commit() -> str | None:
    """The last commit that touched frontend/ (what the people will see), or None when git cannot say."""
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%h", "--", "frontend"], cwd=ROOT, capture_output=True, text=True, timeout=20, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out or None


def declare(path: Path = PROTOCOL) -> str:
    """Stamp the protocol as declared (time and status) and return the SHA-256 of the file as written."""
    protocol = load(path)
    if declared(protocol):
        raise ValueError("already declared; a change now is an amendment, written by hand with a reason")
    problems = check(protocol)
    if problems:
        raise ValueError("not declared, design problems: " + "; ".join(problems))
    protocol["declared_utc"] = now()
    protocol["frontend"]["commit_at_declaration"] = frontend_commit()
    protocol["status"] = ("Declared by the owner's approval before the first person. Every result row records the SHA-256 this file had when it was "
                          "collected. A later change is an amendment (see `amendments`), written with its date and reason; it is never a silent edit.")
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(protocol, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    return sha256(path)


# ----------------------------------------------------------------------------------------------------- answer key


def derive_key(get: Callable[[str], dict]) -> tuple[dict, list[str]]:
    """The expected answers for T1 to T4 as the screen shows them now, from GET replies. Problems are things to settle before the person sits down."""
    key: dict = {"T1": {"answer": "measured"}}
    problems: list[str] = []

    predictions = get("/predictions/latest")
    contract = predictions.get("contract") or {}
    quality = contract.get("quality") or []
    skill = ((contract.get("lineage") or {}).get("skill_vs_persistence_mean_of_folds") or {}).get("30min")
    if not any(p.get("prediction_horizon_minutes") == 30 for p in predictions.get("predictions") or []):
        problems.append("no stored 30-minute forecast: T2 cannot be run")
    if "SKILL_VS_PERSISTENCE_NOT_POSITIVE_30MIN" in quality:
        verdict = "not shown to beat it"
    elif "SKILL_VS_PERSISTENCE_UNKNOWN_30MIN" in quality:
        verdict = "unknown"
    elif isinstance(skill, (int, float)) and skill > 0:
        verdict = f"shown to beat it (mean skill {skill:.3f})"
    else:
        verdict = "unknown"
        problems.append("no 30-minute skill flag or value in the reply: key set to unknown, check the screen by hand")
    key["T2"] = {"compared_with": "the last measured value held flat", "verdict": verdict}

    summary = get("/outage-risk/summary")
    run = summary.get("run_id") or (summary.get("contract") or {}).get("run_id")
    if not run:
        problems.append("the Elia summary names no run: T3 cannot be run")
        key["T3"] = {"run_id": None, "claims": None}
    else:
        row = next((r for r in get("/lineage/runs").get("runs") or [] if r.get("run_id") == run), None)
        on_page = len(get(f"/lineage/runs/{run}").get("claims") or [])
        listed = row.get("n_claims") if row else None
        if row is None:
            problems.append(f"run {run} is not in the run list")
        elif listed != on_page:
            problems.append(f"run list says {listed} claims, the run page says {on_page}: decide which one the screen shows")
        key["T3"] = {"run_id": run, "run_id_short": run.split("-")[-1], "claims": listed if listed is not None else on_page}

    card = get("/virtual-sensors/unit2-tey")
    usable = bool(card.get("estimate_available"))
    key["T4"] = {"usable": usable, "readiness": card.get("readiness"), "any_candidate_passes": any(c.get("passes") for c in card.get("candidates") or []), "reason": card.get("reason")}
    if usable:
        problems.append("the Unit 2 card says an estimate is available: the expected answer (not usable) no longer holds; stop and tell the owner")
    return key, problems


def http_get(base: str) -> Callable[[str], dict]:
    def get(path: str) -> dict:
        request = urllib.request.Request(base.rstrip("/") + path, method="GET", headers={"Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=20) as reply:  # GET only, a fixed list of routes
            return json.loads(reply.read().decode("utf-8"))
    return get


# ----------------------------------------------------------------------------------------------------- recording


def _append(path: Path, columns: list[str], row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        if new:
            writer.writeheader()
        writer.writerow(row)


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _yn(value: str, name: str) -> str:
    if value not in ("y", "n"):
        raise ValueError(f"{name} must be y or n")
    return value


def append_trial(protocol: dict, digest: str, out: Path, *, person: str, task: str, correct: str, seconds: float, confidence: int, timed_out: str) -> dict:
    if not declared(protocol):
        raise ValueError("the protocol is a draft: the owner approves it and `declare --yes` stamps it before the first person")
    if person not in protocol["schedule"]["persons"]:
        raise ValueError(f"unknown person {person}")
    condition = dict((t, c) for c, t in blocks(protocol, person)).get(task)
    if condition is None:
        raise ValueError(f"unknown task {task}")
    if any(r["person"] == person and r["task"] == task for r in _read(out / "trials.csv")):
        raise ValueError(f"{person} {task} is already recorded; a correction is written by hand with a reason")
    cap = protocol["timing"]["cap_seconds"]
    _yn(correct, "correct")
    _yn(timed_out, "timed-out")
    if not 0 < seconds <= cap:
        raise ValueError(f"seconds must be above 0 and at most {cap}")
    if not 1 <= confidence <= 5:
        raise ValueError("confidence must be 1 to 5")
    if timed_out == "y" and (correct != "n" or seconds != cap):
        raise ValueError(f"timed out means wrong and seconds = {cap}")
    row = {"utc": now(), "person": person, "task": task, "condition": condition, "correct": correct, "seconds": f"{seconds:g}",
           "confidence": confidence, "timed_out": timed_out, "protocol_sha256": digest}
    _append(out / "trials.csv", TRIAL_COLS, row)
    return row


def append_person(protocol: dict, digest: str, out: Path, *, person: str, screen: str, seen_before: str, live_answer: str) -> dict:
    if not declared(protocol):
        raise ValueError("the protocol is a draft: declare it before the first person")
    if person not in protocol["schedule"]["persons"]:
        raise ValueError(f"unknown person {person}")
    if live_answer not in ("no", "yes", "unsure"):
        raise ValueError("live-answer must be no, yes or unsure")
    if any(r["person"] == person for r in _read(out / "people.csv")):
        raise ValueError(f"{person} is already recorded")
    row = {"utc": now(), "person": person, "screen": screen, "seen_before": _yn(seen_before, "seen-before"), "live_answer": live_answer, "protocol_sha256": digest}
    _append(out / "people.csv", PEOPLE_COLS, row)
    return row


# ----------------------------------------------------------------------------------------------------- analysis


def _cell(rows: list[dict], task: str, cond: str) -> dict:
    mine = [r for r in rows if r["task"] == task and r["condition"] == cond]
    seconds = [float(r["seconds"]) for r in mine]
    confidence = [int(r["confidence"]) for r in mine]
    return {"n": len(mine), "wrong": sum(r["correct"] == "n" for r in mine),
            "seconds": (min(seconds), statistics.median(seconds), max(seconds)) if seconds else None,
            "confidence": (min(confidence), max(confidence)) if confidence else None}


def rule_3d(rows: list[dict]) -> dict:
    """The screening rule: for T1 and T2 separately, B's wrong share is not higher than A's and B's median seconds are within 120% of A's."""
    tasks: dict = {}
    for task in ("T1", "T2"):
        a, b = _cell(rows, task, "A"), _cell(rows, task, "B")
        if not a["n"] or not b["n"]:
            tasks[task] = {"A": a, "B": b, "evaluable": False}
            continue
        tasks[task] = {"A": a, "B": b, "evaluable": True,
                       "wrong_ok": b["wrong"] / b["n"] <= a["wrong"] / a["n"],
                       "time_ok": b["seconds"][1] <= 1.2 * a["seconds"][1]}
    failed = any(t["evaluable"] and not (t["wrong_ok"] and t["time_ok"]) for t in tasks.values())
    unknown = any(not t["evaluable"] for t in tasks.values())
    return {"tasks": tasks, "verdict": "not met" if failed else "not evaluable" if unknown else "met"}


def summarize(protocol: dict, trials: list[dict], people: list[dict]) -> str:
    persons = sorted({r["person"] for r in trials})
    hashes = sorted({r["protocol_sha256"] for r in trials + people})
    lines = [f"UI pilot, n = {len(persons)} ({', '.join(persons) or 'nobody yet'}). A pilot: counts, ranges and medians only, no test, no claim about operators."]
    if len(hashes) > 1:
        lines.append(f"WARNING: results were collected under {len(hashes)} versions of the protocol file: {', '.join(h[:12] for h in hashes)}")
    lines.append("")
    lines.append("task  cond  n  wrong  seconds min / median / max  confidence min-max")
    for task in (t["id"] for t in protocol["tasks"]):
        for cond in ("A", "B"):
            c = _cell(trials, task, cond)
            if c["n"]:
                lo, med, hi = c["seconds"]
                lines.append(f"{task:<5} {cond:<5} {c['n']:<2} {c['wrong']:<6} {lo:g} / {med:g} / {hi:g}".ljust(52) + f"{c['confidence'][0]}-{c['confidence'][1]}")
            else:
                lines.append(f"{task:<5} {cond:<5} 0")
    answered = Counter(r["live_answer"] for r in people)
    lines += ["", f"End question 'Is this a live plant?': no {answered['no']}, yes {answered['yes']}, unsure {answered['unsure']} (of {len(people)} asked)."]
    rule = rule_3d(trials)
    lines += ["", f"3D screening rule: {rule['verdict']}."]
    for task, t in rule["tasks"].items():
        if t["evaluable"]:
            lines.append(f"  {task}: wrong share B {t['B']['wrong']}/{t['B']['n']} vs A {t['A']['wrong']}/{t['A']['n']} -> {'ok' if t['wrong_ok'] else 'higher in B'}; "
                         f"median seconds B {t['B']['seconds'][1]:g} vs A {t['A']['seconds'][1]:g} (limit {1.2 * t['A']['seconds'][1]:g}) -> {'ok' if t['time_ok'] else 'longer in B'}")
        else:
            lines.append(f"  {task}: missing data in A or B")
    lines.append("  (a screening rule on 2 to 3 people per cell, not evidence; if not met the owner decides, the build does not change by itself)")
    return "\n".join(lines)


# ----------------------------------------------------------------------------------------------------- command line


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    declare_p = sub.add_parser("declare")
    declare_p.add_argument("--yes", action="store_true", help="the owner has approved the settings")
    sheet_p = sub.add_parser("sheet")
    sheet_p.add_argument("person")
    key_p = sub.add_parser("key")
    key_p.add_argument("--person")
    key_p.add_argument("--api", required=True)
    add_p = sub.add_parser("add")
    add_p.add_argument("--person", required=True)
    add_p.add_argument("--task", required=True)
    add_p.add_argument("--correct", required=True)
    add_p.add_argument("--seconds", required=True, type=float)
    add_p.add_argument("--confidence", required=True, type=int)
    add_p.add_argument("--timed-out", default="n")
    person_p = sub.add_parser("person")
    person_p.add_argument("--person", required=True)
    person_p.add_argument("--screen", required=True)
    person_p.add_argument("--seen-before", required=True)
    person_p.add_argument("--live-answer", required=True)
    sub.add_parser("summarize")
    args = parser.parse_args(argv)

    protocol = load()
    try:
        if args.cmd == "check":
            problems = check(protocol)
            print("design ok" if not problems else "\n".join(problems))
            print("declared:" if declared(protocol) else "DRAFT, not declared.", protocol.get("declared_utc") or "")
            return 1 if problems else 0
        if args.cmd == "declare":
            if not args.yes:
                print("Refused: pass --yes only after the owner has approved the settings in config/ui_pilot_protocol.json.")
                return 2
            print("declared; protocol SHA-256:", declare())
            return 0
        if args.cmd == "sheet":
            print(f"{args.person}: cap {protocol['timing']['cap_seconds']} s per task")
            tasks = {t["id"]: t for t in protocol["tasks"]}
            for cond, task in blocks(protocol, args.person):
                print(f"  condition {cond} (Overview picture: {MODE[cond]}): {task}  {tasks[task]['question']}")
            print("Before each task: set the Overview picture, open #/overview, Generator selected. Read the card once. No hints.")
            return 0
        if args.cmd == "key":
            key, problems = derive_key(http_get(args.api))
            print(json.dumps({"key": key, "problems": problems}, indent=2, ensure_ascii=False))
            if args.person:
                OUT.mkdir(parents=True, exist_ok=True)
                with (OUT / "keys.jsonl").open("a", encoding="utf-8", newline="\n") as handle:
                    handle.write(json.dumps({"utc": now(), "person": args.person, "api": args.api, "key": key, "problems": problems}, ensure_ascii=False) + "\n")
            return 1 if problems else 0
        if args.cmd == "add":
            row = append_trial(protocol, sha256(), OUT, person=args.person, task=args.task, correct=args.correct, seconds=args.seconds, confidence=args.confidence, timed_out=args.timed_out)
            print("recorded:", row)
            return 0
        if args.cmd == "person":
            row = append_person(protocol, sha256(), OUT, person=args.person, screen=args.screen, seen_before=args.seen_before, live_answer=args.live_answer)
            print("recorded:", row)
            return 0
        print(summarize(protocol, _read(OUT / "trials.csv"), _read(OUT / "people.csv")))
        return 0
    except (ValueError, OSError) as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
