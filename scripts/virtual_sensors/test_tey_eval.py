"""Tests for the TEY virtual-sensor card: statistics, protocol checks, data identity and an end-to-end run
on a synthetic turbine whose truth is known."""

import copy
import hashlib
import json
import re

import numpy as np
import pandas as pd
import pytest

from scripts.virtual_sensors import tey_eval as te

N = 700  # rows per synthetic year


def make_data(shift: float = 0.0, seed: int = 0) -> pd.DataFrame:
    """Five synthetic years. TEY depends on CDP and TIT; ambient tags carry nothing.
    ``shift`` is added to TEY in 2014 rows from index 359 on."""
    rng = np.random.default_rng(seed)
    frames = []
    for year in range(2011, 2016):
        cdp = rng.uniform(10, 14, N)
        tit = 1000 + 25 * (cdp - 12) + rng.normal(0, 6, N)
        tat = 540 + 4 * (cdp - 12) + rng.normal(0, 2, N)
        tey = 10 * cdp + 0.4 * (tit - 1000) + 0.05 * (tat - 540) + rng.normal(0, 0.6, N)
        if year == 2014:
            tey[359:] += shift
        frames.append(pd.DataFrame({
            "year": year, "row": np.arange(N),
            "AT": rng.normal(15, 6, N), "AP": rng.normal(1013, 6, N), "AH": rng.uniform(30, 95, N),
            "AFDP": rng.normal(4, 0.5, N), "GTEP": 20 + 0.9 * (cdp - 12) + rng.normal(0, 0.3, N),
            "TIT": tit, "TAT": tat, "TEY": tey, "CDP": cdp, "CO": rng.normal(2, 1, N), "NOX": rng.normal(70, 5, N)}))
    return pd.concat(frames, ignore_index=True)


def small_protocol() -> dict:
    protocol = te.load_protocol()
    protocol["bootstrap"]["n_boot"] = 200
    protocol["models"]["hgb"]["max_iter"] = 40
    return protocol


@pytest.fixture(scope="module")
def clean_report():
    return te.run(make_data(), small_protocol(), log=lambda *_: None)


@pytest.fixture(scope="module")
def shifted_report():
    return te.run(make_data(shift=1.0), small_protocol(), log=lambda *_: None)


# ---- protocol -------------------------------------------------------------------------------

def test_real_protocol_is_valid_and_never_uses_co_nox_or_the_target():
    protocol = te.load_protocol()
    used = {c for cols in protocol["tiers"].values() for c in cols}
    assert not used & {"CO", "NOX", "TEY"}
    assert protocol["tiers"]["A0"] == ["AT", "AP", "AH", "AFDP"]
    assert protocol["years"]["primary"] == {"fit": [2011, 2012], "calibration": [2013], "test": [2014, 2015]}


@pytest.mark.parametrize("edit, message", [
    (lambda p: p["tiers"]["A1"].append("CO"), "forbidden"),
    (lambda p: p["tiers"]["A0"].append("AT"), "repeats"),
    (lambda p: p["tiers"].__setitem__("A1", ["AT", "TIT"]), "must contain"),
    (lambda p: p["years"]["primary"].__setitem__("calibration", [2012]), "overlap"),
    (lambda p: p["years"]["primary"].__setitem__("test", [2013, 2014]), "overlap|after"),
    (lambda p: p["forbidden_inputs"].remove("TEY"), "target"),
])
def test_protocol_validation_rejects_bad_settings(edit, message):
    protocol = copy.deepcopy(te.load_protocol())
    edit(protocol)
    with pytest.raises(ValueError, match=message):
        te.validate_protocol(protocol)


# ---- statistics -------------------------------------------------------------------------------

def test_block_means_equals_the_mean_of_the_chosen_blocks_including_wrap_around():
    x = np.arange(20, dtype=float)
    starts = np.array([[0, 10], [17, 5]])  # 17 wraps: rows 17, 18, 19, 0, 1
    got = te.block_means(x[None, :], starts, 5)[:, 0]
    manual = [np.concatenate([x[(s + np.arange(5)) % 20] for s in row]).mean() for row in starts]
    assert np.allclose(got, manual)


def test_block_starts_reach_every_row_and_short_series_shrink_the_block():
    rng = np.random.default_rng(0)
    starts, block = te.block_starts(1000, 168, 400, rng)
    assert block == 168 and starts.shape == (400, 6)
    assert starts.min() >= 0 and starts.max() < 1000 and starts.max() > 900  # late rows can start a block (it wraps)
    short, blk = te.block_starts(30, 168, 5, rng)  # series shorter than a block
    assert blk == 30 and short.max() < 30


def test_circular_bootstrap_mean_is_centred_on_the_sample_mean_even_for_a_short_series():
    rng = np.random.default_rng(5)
    x = np.concatenate([np.zeros(100), np.full(100, 10.0)])  # the two ends differ; a non-wrapping block would favour the middle
    draws = te.mean_draws(x, 60, 4000, rng)
    assert draws.mean() == pytest.approx(x.mean(), abs=0.15)


def test_conformal_halfwidth_is_the_ranked_residual_and_covers_about_the_nominal_share():
    assert te.conformal_halfwidth(np.arange(1.0, 10.0), 0.5) == 5.0  # ceil(10 * 0.5) = 5th smallest
    rng = np.random.default_rng(1)
    half = te.conformal_halfwidth(np.abs(rng.normal(size=4000)), 0.90)
    assert abs((np.abs(rng.normal(size=20000)) <= half).mean() - 0.90) < 0.015


def test_best_single_input_picks_the_most_correlated_column_and_its_line():
    rng = np.random.default_rng(2)
    x = pd.DataFrame({"a": rng.normal(size=500), "b": rng.normal(size=500)})
    y = 3.0 * x["b"].to_numpy() + 1.0 + rng.normal(0, 0.1, 500)
    column, slope, intercept = te.best_single_input(x, y)
    assert column == "b" and slope == pytest.approx(3.0, abs=0.05) and intercept == pytest.approx(1.0, abs=0.05)


def test_mean_shift_point_recovers_a_planted_shift_and_needs_enough_rows():
    rng = np.random.default_rng(3)
    r = np.concatenate([rng.normal(0, 1, 800), rng.normal(1.5, 1, 500)])
    point = te.mean_shift_point(r, 100)
    assert abs(point["index"] - 800) <= 30 and point["shift"] == pytest.approx(1.5, abs=0.2)
    assert te.mean_shift_point(r[:150], 100) is None


def test_envelope_flags_a_far_input_and_few_typical_rows():
    rng = np.random.default_rng(4)
    ref = rng.multivariate_normal([0, 0, 0], [[1, .9, 0], [.9, 1, 0], [0, 0, 1]], 6000)
    env = te.Envelope(ref, [0.1, 99.9], 99.9)
    typical = rng.multivariate_normal([0, 0, 0], [[1, .9, 0], [.9, 1, 0], [0, 0, 1]], 6000)
    assert env.not_ready(typical).mean() < 0.01
    assert env.not_ready(np.array([[8.0, 8.0, 0.0]]))[0]
    # inside every range but against the strong correlation: only the joint check catches it
    assert env.not_ready(np.array([[2.0, -2.0, 0.0]]))[0]


# ---- data identity ------------------------------------------------------------------------------

def _write_files(folder, years=(2011, 2012)):
    folder.mkdir(parents=True)
    entries = []
    for y in years:
        path = folder / f"gt_{y}.csv"
        pd.DataFrame({"AT": [1.0, 2.0], "TEY": [3.0, 4.0]}).to_csv(path, index=False)
        entries.append({"path": f"data/raw/GasTurbine/gt_{y}.csv", "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "licence": "CC BY 4.0", "doi": "10.0/x", "source_url": "https://example.test"})
    return entries


def test_load_frames_adds_year_and_row_and_checks_the_manifest(tmp_path):
    entries = _write_files(tmp_path / "gt")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"files": entries}), encoding="utf-8")
    data, identity = te.load_frames(tmp_path / "gt", [2011, 2012], manifest)
    assert list(data["year"].unique()) == [2011, 2012] and data["row"].tolist() == [0, 1, 0, 1]
    assert identity["verified_against_manifest"] == ["gt_2011.csv", "gt_2012.csv"]
    assert identity["rows_per_year"] == {2011: 2, 2012: 2} and identity["licence"] == "CC BY 4.0"


def test_load_frames_refuses_a_file_that_differs_from_the_manifest(tmp_path):
    entries = _write_files(tmp_path / "gt")
    entries[0]["sha256"] = "0" * 64
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"files": entries}), encoding="utf-8")
    with pytest.raises(ValueError, match="differs from the manifest"):
        te.load_frames(tmp_path / "gt", [2011, 2012], manifest)


# ---- end to end -----------------------------------------------------------------------------------

def test_a_tier_with_the_real_drivers_passes_and_ambient_only_is_rejected(clean_report):
    primary = clean_report["primary"]
    a2, a0 = primary["tiers"]["A2"]["series"]["ridge"], primary["tiers"]["A0"]["series"]["ridge"]
    assert a2["criteria"] == {"S1_accuracy": True, "S2_interval": True, "passes": True}
    assert a2["ratio_vs_B1"]["2014"]["ci95"][1] < 0.5
    assert a2["interval"]["coverage"]["2014-15"]["point"] == pytest.approx(0.90, abs=0.04)
    assert a0["criteria"]["S1_accuracy"] is False and a0["criteria"]["passes"] is False
    # B1 on A2 is the single best input and the multi-input model must beat it on the same rows
    assert primary["tiers"]["A2"]["b1"]["input"] in ("CDP", "TIT", "GTEP")


def test_drift_is_reported_for_the_single_input_baseline_too_and_the_envelope_is_broken_down(shifted_report):
    for design in shifted_report.values():
        for tier in design["tiers"].values():
            assert "periods" in tier["series"]["B1"]["drift"] and "drift" not in tier["series"]["B0"]
            env = tier["envelope"]
            assert set(env["share_outside_range_by_input"]) == set(tier["inputs"])
            flagged = env["not_ready_share"][design["test_label"]]
            assert flagged == pytest.approx(env["share_flagged_by_range"] + env["share_flagged_by_joint_distance_only"])


def test_input_summary_by_year_lists_every_tier_input_and_the_target():
    summary = te.input_summary_by_year(make_data(), small_protocol())
    assert sorted(summary) == [2011, 2012, 2013, 2014, 2015]
    assert set(summary[2014]) == {"AT", "AP", "AH", "AFDP", "TIT", "TAT", "CDP", "GTEP", "TEY"}
    assert summary[2014]["CDP"]["mean"] == pytest.approx(12.0, abs=0.2)


def test_input_shift_check_flags_only_the_driver_that_moved():
    data = make_data()
    data.loc[data["year"] >= 2014, "TAT"] += 10.0  # TAT residual SD on CDP is about 2, so about +5 SD
    check = te.input_shift_check(data, small_protocol())
    assert set(check) == {"TIT", "TAT", "GTEP"}
    for period in ("2014_rows_from_359", "2015"):
        assert check["TAT"]["periods"][period]["mean_residual"] > 3.0
        assert abs(check["TIT"]["periods"][period]["mean_residual"]) < 0.5
        assert abs(check["GTEP"]["periods"][period]["mean_residual"]) < 0.5
    assert abs(check["TAT"]["periods"]["calibration_2013"]["mean_residual"]) < 0.5


def test_every_series_has_the_same_rows_and_sizes_match_the_years(clean_report):
    primary = clean_report["primary"]
    assert (primary["n_fit"], primary["n_calibration"], primary["n_test"]) == (2 * N, N, 2 * N)
    paper = clean_report["paper_style"]
    assert (paper["n_fit"], paper["n_calibration"], paper["n_test"]) == (3 * N, 0, 2 * N)
    for design in clean_report.values():
        for tier in design["tiers"].values():
            counts = {s["metrics"][design["test_label"]]["n"] for s in tier["series"].values()}
            assert counts == {design["n_test"]}


def test_paper_style_design_has_no_interval_and_no_verdict(clean_report):
    s = clean_report["paper_style"]["tiers"]["A2"]["series"]["ridge"]
    assert "interval" not in s and s["criteria"]["passes"] is None and s["criteria"]["S2_interval"] is None


def test_the_models_are_fed_only_the_tier_inputs(monkeypatch):
    widths = []
    real = te.make_model

    class Spy:
        def __init__(self, inner):
            self.inner = inner

        def fit(self, x, y):
            widths.append(x.shape[1])
            self.inner.fit(x, y)
            return self

        def predict(self, x):
            return self.inner.predict(x)

    monkeypatch.setattr(te, "make_model", lambda name, cfg: Spy(real(name, cfg)))
    protocol = small_protocol()
    protocol["years"] = {"primary": protocol["years"]["primary"]}
    te.run(make_data(), protocol, log=lambda *_: None)
    assert sorted(set(widths)) == [4, 6, 8] and len(widths) == 6


def test_planted_shift_shows_in_the_residuals_of_every_tier_with_the_driving_inputs(shifted_report):
    for design in ("primary", "paper_style"):
        for tier in ("A1", "A2"):
            dr = shifted_report[design]["tiers"][tier]["series"]["ridge"]["drift"]
            per = dr["periods"]
            assert per["2014_rows_before_359"]["n"] == 359
            assert abs(per["2014_rows_before_359"]["mean_residual"]) < 0.25
            # A1 has no CDP, so its residual noise is larger (about 2 MWh) and its estimate of the shift looser
            tolerance = 0.25 if tier == "A2" else 0.5
            assert per["2014_rows_from_359"]["mean_residual"] == pytest.approx(1.0, abs=tolerance)
            assert dr["documented_row_shift"]["ci95"][0] > 0.2
    cal = shifted_report["primary"]["tiers"]["A2"]["series"]["ridge"]["drift"]["periods"]["calibration_2013"]
    assert abs(cal["mean_residual"]) < 0.25


def test_no_shift_means_the_interval_of_the_documented_shift_includes_zero(clean_report):
    doc = clean_report["primary"]["tiers"]["A2"]["series"]["ridge"]["drift"]["documented_row_shift"]
    assert doc["ci95"][0] < 0 < doc["ci95"][1]


def test_same_settings_give_identical_results(clean_report):
    again = te.run(make_data(), small_protocol(), log=lambda *_: None)
    assert json.dumps(te._clean(again), sort_keys=True) == json.dumps(te._clean(clean_report), sort_keys=True)


def test_markdown_has_every_section_and_no_nan(clean_report):
    report = {"run_id": "x", "scope": te.SCOPE, "paper_reference": te.PAPER_REFERENCE, "results": clean_report,
              "post_hoc_input_summary_by_year": te.input_summary_by_year(make_data(), small_protocol()),
              "post_hoc_input_vs_cdp": te.input_shift_check(make_data(), small_protocol()),
              "protocol": {"file": "tey_protocol.json", "sha256": "0" * 64, "declared_utc": "d", "content": small_protocol()},
              "data": {"verified_against_manifest": ["a"], "sha256": {"a": "b"}, "licence": "CC BY 4.0", "doi": "10.0/x"}}
    md = te.render_markdown(te._clean(report))
    for heading in ("# Unit 2 TEY virtual sensor", "## Design `primary`", "## Design `paper_style`",
                    "### Against the paper's figures", "## The 2014 shift", "## Error by operating regime",
                    "## Input envelope and error inside / outside it", "## Input and TEY level by year (POST-HOC", "## Do the drivers still sit on their relation to CDP",
                    "## Amendments after the first run", "## Limits"):
        assert heading in md
    assert not re.search(r"nan", md.lower()) and "**passes**" in md and "rejected (S1)" in md
    widths = {line.count("|") for line in md.splitlines() if line.startswith("| tier | series")}
    assert len(widths) == 1
