"""Load the Elia ODS202 unavailability snapshot as a published-time-aware table.

ODS202 holds one row per (message, version, constant-power sub-period). Each
version carries its own ``lastupdated`` publication time, so the state of the
world at any past instant can be rebuilt: the known version of a message at
time t is the latest one published strictly before t.

This module collapses sub-period rows to one row per (message, version) and
adds ``pub_next`` (publication time of the next version of the same message),
so "version v is the known state at t" is simply ``pub < t <= pub_next``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Dict, Optional

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_CONFIG = PROJECT_ROOT / "config" / "elia_snapshot.json"

# Sentinel for "no later version has been published".
FOREVER = pd.Timestamp("2262-01-01", tz="UTC")

REQUIRED_COLUMNS = [
    "startdatetime",
    "enddatetime",
    "productionunitname",
    "uniteic",
    "technicalpmax",
    "outagestatus",
    "type",
    "mrid",
    "version",
    "lastupdated",
]


class SnapshotMismatch(RuntimeError):
    """The file on disk is not the snapshot the configuration expects."""


def sha256_file(path: Path, chunk_size: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(chunk_size), b""):
            digest.update(block)
    return digest.hexdigest()


def load_snapshot_config(path: Path = SNAPSHOT_CONFIG) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def verify_snapshot(
    path: Path,
    key: str,
    config: Optional[dict] = None,
    strict: bool = True,
) -> str:
    """Return the file's SHA-256; raise SnapshotMismatch if it differs and strict."""
    config = config or load_snapshot_config()
    actual = sha256_file(Path(path))
    expected = config["files"][key]["sha256"]
    if strict and actual != expected:
        raise SnapshotMismatch(
            f"{key}: SHA-256 {actual} does not match the expected snapshot "
            f"{expected}. Use the 2026-10-06 export, or pass "
            f"--allow-hash-mismatch to run on a different export (results are "
            f"then NOT comparable with the recorded evaluation)."
        )
    return actual


def load_message_versions(path: Path, verify: bool = True) -> pd.DataFrame:
    """One row per (mrid, version).

    Columns: mrid, version, unit_id, unit_name, kind ('forced'|'planned'),
    status ('active'|'dismissed'), start, end, pub, pub_next, pmax, reason.

    Collapsing rules for rows of the same (mrid, version):
    * start = earliest start, end = latest end;
    * pub = LATEST ``lastupdated`` (conservative: the version only counts as
      published once its last row was), status = status of the latest row.
    Versions of a message are ordered by publication time, then version number.
    """
    path = Path(path)
    if verify:
        verify_snapshot(path, "ods202")

    raw = pd.read_csv(
        path,
        sep=";",
        encoding="utf-8-sig",
        dtype={"uniteic": str, "mrid": str},
    )
    missing = [c for c in REQUIRED_COLUMNS if c not in raw.columns]
    if missing:
        raise ValueError(f"ODS202 file is missing columns: {missing}")

    for column in ("startdatetime", "enddatetime", "lastupdated"):
        raw[column] = pd.to_datetime(raw[column], utc=True, errors="raise")

    raw = raw.sort_values(["mrid", "version", "lastupdated"], kind="mergesort")
    grouped = raw.groupby(["mrid", "version"], sort=True)

    versions = grouped.agg(
        unit_id=("uniteic", "first"),
        unit_name=("productionunitname", "first"),
        kind=("type", "first"),
        start=("startdatetime", "min"),
        end=("enddatetime", "max"),
        pub=("lastupdated", "max"),
        pmax=("technicalpmax", "max"),
    ).reset_index()
    tail = grouped[["outagestatus", "outagereason"]].last().reset_index()
    versions = versions.merge(tail, on=["mrid", "version"], how="left")
    versions = versions.rename(
        columns={"outagestatus": "status", "outagereason": "reason"}
    )

    versions["kind"] = versions["kind"].str.strip().str.lower()
    versions["status"] = versions["status"].str.strip().str.lower()
    unknown_kind = set(versions["kind"]) - {"forced", "planned"}
    unknown_status = set(versions["status"]) - {"active", "dismissed"}
    if unknown_kind or unknown_status:
        raise ValueError(
            f"Unexpected values: type={sorted(unknown_kind)} "
            f"status={sorted(unknown_status)}"
        )

    return add_pub_next(versions)


def add_pub_next(versions: pd.DataFrame) -> pd.DataFrame:
    """Order versions by publication time and add ``pub_next``.

    ``pub_next`` is the publication time of the next version of the same
    message (FOREVER for the latest), so a version is the known state of its
    message at time t exactly when ``pub < t <= pub_next``.
    """
    versions = versions.drop(columns=["pub_next"], errors="ignore")
    versions = versions.sort_values(["mrid", "pub", "version"], kind="mergesort")
    versions["pub_next"] = (
        versions.groupby("mrid")["pub"].shift(-1).fillna(FOREVER)
    )
    return versions.reset_index(drop=True)


def load_fuel_lookup(path: Optional[Path], verify: bool = True) -> Dict[str, str]:
    """Unit name -> fuel classification from ODS039 (exact-name match only).

    ODS039 has no EIC column and does not overlap ODS202 in time, so it is a
    lookup, not a join of events. Units absent from it are simply unmapped.
    """
    if path is None:
        return {}
    path = Path(path)
    if verify:
        verify_snapshot(path, "ods039")
    table = pd.read_csv(path, sep=";", encoding="utf-8-sig")
    table = table.dropna(subset=["productionunitname", "fuel_classification"])
    mode = (
        table.groupby("productionunitname")["fuel_classification"]
        .agg(lambda s: s.value_counts().index[0])
    )
    return mode.to_dict()
