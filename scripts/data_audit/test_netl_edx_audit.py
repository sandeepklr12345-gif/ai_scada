"""Tests for the NETL EDX plant-data audit (synthetic TEST FIXTURES, no real data)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.data_audit import netl_edx_audit as audit  # noqa: E402


def make(start="2018-01-31 00:00:00", days=2, seed=0):
    """Minute data for `days` days with three tags: A and B vary, C is A / 2 rounded to 4 decimals."""
    rng = np.random.default_rng(seed)
    t = pd.date_range(start, periods=1440 * days, freq="min")
    a = np.round(rng.uniform(0, 1, len(t)), 4)
    a[0], a[1] = 0.0, 1.0
    b = np.round(rng.uniform(0, 1, len(t)), 4)
    b[0], b[1] = 0.0, 1.0
    return pd.DataFrame({"Timestamp": t, "A": a, "B": b, "C": np.round(a / 2, 4)})


def test_time_report_counts_steps_and_the_hour_gap():
    f = make()
    f = f.drop(index=range(100, 160)).reset_index(drop=True)          # one missing hour
    r = audit.time_report(f["Timestamp"])
    assert r["rows"] == 2880 - 60 and r["monotonic"] is True and r["duplicates"] == 0
    assert r["step_seconds"] == {60: 2818, 3660: 1} and r["gaps_over_one_step"] == 1
    assert r["gaps"][0]["minutes"] == 61.0


def test_blank_report_finds_whole_blank_day_and_first_of_month():
    f = make(start="2018-01-31 00:00:00")                              # 31 Jan and 1 Feb
    f.loc[f["Timestamp"].dt.day == 1, ["A", "B", "C"]] = np.nan
    f.loc[10, "A"] = np.nan                                            # one partly missing row
    r = audit.blank_report(f)
    assert r["whole_blank_days"] == ["2018-02-01"] and r["whole_blank_days_on_first_of_month"] == 1
    assert r["blank_rows"] == 1440 and r["rows_with_some_but_not_all_tags_missing"] == 1
    assert r["missing_cells"] == 1440 * 3 + 1 and r["partly_blank_days"] == []


def test_partly_blank_day_is_listed_not_counted_as_whole():
    f = make()
    f.loc[200:219, ["A", "B", "C"]] = np.nan
    r = audit.blank_report(f)
    assert r["whole_blank_days"] == [] and r["blank_rows"] == 20
    assert r["partly_blank_days"] == [{"day": "2018-01-31", "blank_rows": 20, "rows": 1440}]


def test_decimals_and_scaling_and_flat_runs_and_shift():
    train, test = make(seed=1), make(start="2018-02-02 00:00:00", seed=2)
    train.loc[300:399, "B"] = 0.5                                       # a flat run of 100 minutes
    test["A"] = np.round(test["A"] * 0.5 + 0.5, 4)
    test.loc[0, "A"], test.loc[1, "A"] = 1.0, 1.0
    rows = {r["tag"]: r for r in audit.tag_report(train, test)}
    assert rows["A"]["decimals"] == 4 and rows["A"]["min"] == 0.0 and rows["A"]["max"] == 1.0
    assert rows["B"]["longest_flat_train"] >= 100 and rows["B"]["longest_flat_test"] < 5
    assert 0.7 < rows["A"]["mean_shift_in_train_sd"] < 1.1       # (0.75 - 0.5) / 0.289 = 0.87
    assert rows["B"]["mean_shift_in_train_sd"] == pytest.approx(0, abs=0.2)
    assert audit.decimals_needed(np.array([0.5, 0.25])) == 2 and audit.decimals_needed(np.array([np.pi])) is None


def test_flat_run_reports_value_and_end_time():
    train, test = make(seed=5), make(start="2018-02-02 00:00:00", seed=6)
    train.loc[500:699, "B"] = 0.7
    row = {r["tag"]: r for r in audit.tag_report(train, test)}["B"]
    assert row["longest_flat_train"] == 200 and row["longest_flat_train_value"] == 0.7
    assert row["longest_flat_train_end"] == str(train["Timestamp"].iloc[699])


def test_flat_together_reports_every_share_and_the_longest_stretch():
    f = make(days=4, seed=7)                                           # 5760 minutes
    f.loc[1000:3499, ["A", "B", "C"]] = 0.25                           # 2500 minutes flat in every tag
    f.loc[4000:4099, ["A", "B", "C"]] = 0.5                            # 100 minutes flat in every tag
    f.loc[5000:5759, "A"] = 0.9                                        # 760 minutes flat in one tag of three
    r = audit.flat_together(f)
    assert list(r) == ["0.25", "0.5", "0.75", "0.9"]
    assert r["0.9"]["flagged_minutes"] == 2600 and r["0.5"]["flagged_minutes"] == 2600
    assert r["0.25"]["flagged_minutes"] == 2600 + 760                  # one tag of three is 33% of tags
    assert r["0.9"]["longest_stretch"] == {"start": str(f["Timestamp"].iloc[1000]),
                                           "end": str(f["Timestamp"].iloc[3499]), "minutes": 2500}
    assert r["0.9"]["share_of_non_blank_minutes"] == pytest.approx(2600 / 5760)


def test_flat_together_stretch_is_split_by_blank_minutes_and_empty_case_is_none():
    f = make(days=4, seed=8)
    f.loc[500:4000, ["A", "B", "C"]] = 0.25
    f.loc[2000:2500, ["A", "B", "C"]] = np.nan                         # a blank stretch inside it
    r = audit.flat_together(f)["0.9"]
    assert r["flagged_minutes"] == 3000 and r["longest_stretch"]["minutes"] == 1500
    assert r["longest_stretch"]["start"] == str(f["Timestamp"].iloc[500])
    assert audit.flat_together(make(days=1, seed=9))["0.9"] == {
        "flagged_minutes": 0, "share_of_non_blank_minutes": 0.0, "longest_stretch": None}


def test_share_of_minutes_in_flat_runs_per_tag():
    train, test = make(seed=5), make(start="2018-02-02 00:00:00", seed=6)
    train.loc[500:699, "B"] = 0.7                                      # 200 of 2880 minutes
    row = {r["tag"]: r for r in audit.tag_report(train, test)}["B"]
    assert row["share_in_flat_runs_train"] == pytest.approx(200 / 2880) and row["share_in_flat_runs_test"] == 0.0


def test_flat_run_is_broken_by_a_blank_day():
    train, test = make(), make(start="2018-02-02 00:00:00")
    train["B"] = 0.3
    train.loc[1000:1100, "B"] = np.nan
    rows = {r["tag"]: r for r in audit.tag_report(train, test)}
    assert rows["B"]["longest_flat_train"] == 2880 - 1101              # the longer side of the gap


def test_duplicates_exact_and_near():
    f = make()
    f["D"] = f["A"]                                                    # identical to A
    f["E"] = f["B"] * 3 + 0.01                                         # |r| = 1 but not identical
    r = audit.duplicate_report(f)
    assert r["exact_duplicate_groups"] == [["A", "D"]]
    pairs = {(p["a"], p["b"]): p for p in r["near_duplicate_pairs"]}
    assert pairs[("A", "D")]["identical"] is True and pairs[("B", "E")]["identical"] is False
    assert ("A", "B") not in pairs


def test_audit_frames_joins_labels_and_descriptions():
    train, test = make(), make(start="2018-02-02 00:00:00", seed=3)
    train["fault_flag"] = 0
    test["fault_flag"] = 0
    tags = pd.DataFrame({"SourceName": ["A", "B", "Z"], "Description": ["FLOW", "FLOW", "GONE"]})
    r = audit.audit_frames(train, test, tags)
    assert r["time"]["test_continues_train"] is True and r["time"]["join_gap_minutes"] == 1.0
    assert r["label_like_columns"] == ["fault_flag"]
    assert r["tags_file"]["data_columns_without_description"] == ["C", "fault_flag"]
    assert r["tags_file"]["described_but_not_in_data"] == ["Z"]
    assert r["tags_file"]["descriptions_shared_by_several_tags"] == {"FLOW": ["A", "B"]}
    assert {x["tag"] for x in r["tags"]} == {"A", "B", "C", "fault_flag"}


def test_not_contiguous_and_mismatched_columns():
    train, test = make(), make(start="2018-02-03 00:00:00")
    assert audit.audit_frames(train, test)["time"]["test_continues_train"] is False
    with pytest.raises(ValueError):
        audit.audit_frames(train, test.rename(columns={"A": "X"}))
    with pytest.raises(ValueError):
        audit.time_report(pd.Series([], dtype="datetime64[ns]"))


def test_main_hashes_files_counts_other_folders_and_leaks_no_local_path(tmp_path):
    root = tmp_path / "download"
    plant = root / "plant_data"
    plant.mkdir(parents=True)
    make().to_csv(plant / "train_data_round.csv", index=False)
    make(start="2018-02-02 00:00:00", seed=4).to_csv(plant / "test_data_round.csv", index=False)
    pd.DataFrame({"SourceName": ["A"], "Description": ["FLOW"]}).to_csv(plant / "tags.csv", index=False)
    (root / "simulation_data").mkdir()
    (root / "simulation_data" / "x.csv").write_bytes(b"a\n1\n")
    (root / "__MACOSX").mkdir()
    out = tmp_path / "out"
    assert audit.main(["--folder", str(root), "--out", str(out)]) == 0
    report = json.loads((out / "netl_edx_audit.json").read_text(encoding="utf-8"))
    files = {f["file"]: f for f in report["inventory"]["plant_files"]}
    assert set(files) == {"plant_data/train_data_round.csv", "plant_data/test_data_round.csv", "plant_data/tags.csv"}
    assert files["plant_data/tags.csv"]["sha256"] == audit.sha256_of(plant / "tags.csv")
    assert report["inventory"]["other_folders_counted_not_read"] == {
        "__MACOSX": {"files": 0, "bytes": 0}, "simulation_data": {"files": 1, "bytes": 4}}
    text = (out / "netl_edx_audit.json").read_text(encoding="utf-8") + (out / "netl_edx_audit.md").read_text(encoding="utf-8")
    assert tmp_path.name not in text and "Users" not in text and "# NETL EDX DANCE4CFDD plant data audit" in text
