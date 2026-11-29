"""Tests for the SHA256SUMS helper (temporary files only)."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.provenance.sha256sums import (  # noqa: E402
    check_sums,
    compute_sums,
    format_sums,
    parse_sums,
)


def make_files(root: Path):
    (root / "data" / "raw").mkdir(parents=True)
    (root / "data" / "raw" / "a.csv").write_bytes(b"alpha")
    (root / "data" / "raw" / "b.csv").write_bytes(b"beta")
    return ["data/raw/a.csv", "data/raw/b.csv"]


def test_round_trip_and_known_hash(tmp_path):
    files = make_files(tmp_path)
    sums = compute_sums(tmp_path, files)
    assert sums["data/raw/a.csv"] == hashlib.sha256(b"alpha").hexdigest()
    assert parse_sums(format_sums(sums)) == sums
    assert check_sums(tmp_path, sums, files) == []


def test_detects_changed_missing_and_unlisted(tmp_path):
    files = make_files(tmp_path)
    sums = compute_sums(tmp_path, files)
    (tmp_path / "data" / "raw" / "a.csv").write_bytes(b"alpha!")
    (tmp_path / "data" / "raw" / "b.csv").unlink()
    problems = check_sums(tmp_path, sums, files + ["data/raw/new.csv"])
    assert problems == [
        "CHANGED   data/raw/a.csv",
        "MISSING   data/raw/b.csv",
        "UNLISTED  data/raw/new.csv (tracked in git, not in SHA256SUMS)",
    ]


@pytest.mark.parametrize("bad", ["abc  file", "x" * 64 + " file", "x" * 64 + "  "])
def test_parse_rejects_malformed_lines(bad):
    with pytest.raises(ValueError):
        parse_sums(bad)


def test_parse_rejects_duplicates():
    line = "a" * 64 + "  data/raw/a.csv\n"
    with pytest.raises(ValueError):
        parse_sums(line + line)
