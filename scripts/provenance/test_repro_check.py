"""Tests for the offline reproducibility check (temporary files, plus the repository itself for the guard tests)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.provenance.repro_check import (  # noqa: E402
    SCRIPT_OF,
    check_protocols,
    check_run_ids,
    code_drift,
    load_reports,
    outage_fingerprint,
    recorded_files,
)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_report(root: Path, rel: str, body: dict) -> None:
    path = root / "reports" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body), encoding="utf-8")


def make_root(tmp_path: Path, protocol_bytes: bytes = b'{"a": 1}') -> Path:
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "p.json").write_bytes(protocol_bytes)
    write_report(tmp_path, "area/r.json", {"run_id": "20261101T000000Z-aaaaaaaa",
                                           "protocol": {"file": "p.json", "sha256": sha(b'{"a": 1}')}})
    return tmp_path


def test_recorded_files_reads_protocol_blocks_nested_blocks_and_repo_inputs_only():
    h1, h2, h3 = "1" * 64, "2" * 64, "3" * 64
    report = {
        "protocol": {"file": "p.json", "sha256": h1},
        "fixed_inputs": {"other": {"file": "config/q.json", "sha256": h2}},
        "inputs_verified": {"plant_data/x.csv": {"sha256": h3}, "config/i.json": {"sha256": h3},
                            "reports/data_audit/a.json": {"sha256": h2}},
        "data": {"sha256": h3},                       # no file name: not a protocol block
        "notes": {"file": "readme.txt", "sha256": h3},  # not a .json file
    }
    assert recorded_files(report) == sorted({
        ("config/p.json", h1), ("config/q.json", h2), ("config/i.json", h3), ("reports/data_audit/a.json", h2)})


def test_protocols_match_when_the_file_is_unchanged(tmp_path):
    root = make_root(tmp_path)
    problems, compared = check_protocols(root, load_reports(root))
    assert problems == [] and compared == 1


def test_a_changed_protocol_file_is_reported(tmp_path):
    root = make_root(tmp_path, protocol_bytes=b'{"a": 2}')
    problems, compared = check_protocols(root, load_reports(root))
    assert compared == 1 and len(problems) == 1
    assert problems[0].startswith("CHANGED") and "config/p.json" in problems[0] and "reports/area/r.json" in problems[0]


def test_a_missing_protocol_file_is_reported(tmp_path):
    root = make_root(tmp_path)
    (root / "config" / "p.json").unlink()
    problems, compared = check_protocols(root, load_reports(root))
    assert compared == 0 and problems and problems[0].startswith("MISSING")


def test_line_ending_changes_are_caught_because_hashes_are_over_raw_bytes(tmp_path):
    root = make_root(tmp_path, protocol_bytes=b'{"a": 1}\n')
    write_report(root, "area/r.json", {"run_id": "20261101T000000Z-aaaaaaaa",
                                       "protocol": {"file": "p.json", "sha256": sha(b'{"a": 1}\n')}})
    assert check_protocols(root, load_reports(root))[0] == []
    (root / "config" / "p.json").write_bytes(b'{"a": 1}\r\n')
    assert len(check_protocols(root, load_reports(root))[0]) == 1


def test_run_ids_in_the_register_must_belong_to_a_report(tmp_path):
    root = make_root(tmp_path)
    rows = [{"claim_id": "A1", "run_id": "20261101T000000Z-aaaaaaaa"},
            {"claim_id": "A2", "run_id": ""},
            {"claim_id": "A3", "run_id": "20261102T000000Z-bbbbbbbb; 20261101T000000Z-aaaaaaaa"}]
    problems, cited = check_run_ids(root, load_reports(root), rows)
    assert cited == 2
    assert problems == ["A3: run id 20261102T000000Z-bbbbbbbb is in no report under reports/"]


def test_code_drift_compares_the_run_id_suffix_with_the_script_as_it_is(tmp_path):
    rel = "data_audit/unit1_audit.json"
    script = tmp_path / SCRIPT_OF[rel]
    script.parent.mkdir(parents=True)
    body = b"print('v1')\n"
    script.write_bytes(body)
    write_report(tmp_path, rel, {"run_id": "20261101T000000Z-00000000"})
    same, different = code_drift(tmp_path, load_reports(tmp_path))
    assert (same, different) == ([], [rel])
    write_report(tmp_path, rel, {"run_id": f"20261101T000000Z-{sha(body)[:8]}"})
    same, different = code_drift(tmp_path, load_reports(tmp_path))
    assert (same, different) == ([rel], [])


def test_a_report_with_no_mapped_script_is_listed_not_hidden(tmp_path):
    write_report(tmp_path, "new_area/x.json", {"run_id": "20261101T000000Z-aaaaaaaa"})
    same, different = code_drift(tmp_path, load_reports(tmp_path))
    assert same == [] and different == ["new_area/x.json (no script mapped)"]


def test_outage_fingerprint_is_the_one_the_outage_modules_record():
    from scripts.outage_risk.evaluate import _code_fingerprint
    assert outage_fingerprint(PROJECT_ROOT) == _code_fingerprint()


def test_every_report_with_a_run_id_is_mapped_to_a_script_or_the_outage_fingerprint():
    for name, report in load_reports(PROJECT_ROOT).items():
        if "run_id" in report and not name.startswith("outage_risk/"):
            assert name in SCRIPT_OF and (PROJECT_ROOT / SCRIPT_OF[name]).is_file(), name


def test_the_committed_reports_still_match_the_protocol_files_in_config():
    problems, compared = check_protocols(PROJECT_ROOT, load_reports(PROJECT_ROOT))
    assert problems == [] and compared >= 10
