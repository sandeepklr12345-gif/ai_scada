"""Tests for the claims-register validator (synthetic rows only)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.claims.check_claims import COLUMNS, load_claims, validate  # noqa: E402


def row(**over):
    base = {c: "" for c in COLUMNS}
    base.update(claim_id="C1", claim="x", repo="none", status="unchecked")
    base.update(over)
    return base


def test_unchecked_row_is_valid_and_cannot_carry_evidence():
    assert validate([row()], root=None) == []
    assert validate([row(evidence="looked fine")], root=None) == [
        "C1: unchecked rows must not claim evidence"
    ]


@pytest.mark.parametrize("status", ["reproduced", "reproduced_partly"])
def test_rerun_statuses_need_script_data_run_and_commit(status):
    problems = validate([row(status=status, evidence="e", next_action="n")], root=None)
    assert {p.split("needs ")[1] for p in problems} == {"script", "data", "run_id", "commit"}
    full = row(status=status, evidence="e", next_action="n", script="s", data="d",
               run_id="r", commit="c")
    assert validate([full], root=None) == []


def test_recorded_not_rerun_must_say_where_it_is_recorded():
    problems = validate([row(status="recorded_not_rerun", evidence="e")], root=None)
    assert len(problems) == 2 and all("recorded" in p for p in problems)


def test_bad_status_duplicate_id_and_unknown_repo():
    problems = validate([row(status="great"), row(repo="elsewhere")], root=None)
    assert "C1: unknown status 'great'" in problems
    assert "C1: duplicate claim_id" in problems
    assert any("repo must be one of" in p for p in problems)


def test_contradicted_needs_a_next_action():
    problems = validate([row(status="contradicted", evidence="e")], root=None)
    assert problems == ["C1: status contradicted needs a next_action"]


def test_public_script_path_must_exist(tmp_path):
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "ok.py").write_text("")
    good = row(status="inspected", data="d", evidence="e", repo="public", script="scripts/ok.py")
    bad = row(claim_id="C2", status="inspected", data="d", evidence="e", repo="public",
              script="scripts/missing.py")
    assert validate([good], root=tmp_path) == []
    assert validate([bad], root=tmp_path) == ["C2: script path not found in this repo: scripts/missing.py"]


def test_load_rejects_wrong_columns(tmp_path):
    path = tmp_path / "r.csv"
    path.write_text("claim_id,claim\nC1,x\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_claims(path)


def test_real_register_is_well_formed():
    from scripts.claims.check_claims import REGISTER

    if not REGISTER.exists():  # the register is created by the same change
        pytest.skip("no register yet")
    assert validate(load_claims(REGISTER)) == []
