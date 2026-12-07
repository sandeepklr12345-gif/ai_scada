"""Tests of the ETT check on a synthetic two-year transformer with known values (the real files are never read here)."""

import json
import math
from datetime import datetime, timedelta

import numpy as np
import pytest

from scripts.transformer_ett import ett_check as E

LOADS = ["HUFL", "HULL", "MUFL", "MULL", "LUFL", "LULL"]
TRUE = {"tau_h": 3.0, "level": 25.0, "b": [0.02, 0.0, 0.01, 0.0, 0.0, 0.05], "year": (-6.0, -2.0), "day": (1.5, -1.0, 0.3, 0.2)}


def synthetic(path, year2_text=False, noise=0.3, seed=1):
    """Two years of hourly rows from the model's own structure, plus noise. With ``year2_text`` year 2's values are
    words, so any attempt to parse them fails."""
    rng = np.random.default_rng(seed)
    start, n = datetime(2016, 7, 1), 17420
    stamps = [(start + timedelta(hours=i)).strftime(E.FORMAT) for i in range(n)]
    hours = np.arange(n)
    daily = 1.0 + 0.4 * np.sin(2 * np.pi * hours / 24.0 - 1.0)
    loads = np.stack([10 * daily + rng.normal(0, 1, n), 3 + rng.normal(0, 0.3, n), 8 * daily + rng.normal(0, 1, n),
                      2 + rng.normal(0, 0.2, n), 4 * daily + rng.normal(0, 0.5, n), 1 + rng.normal(0, 0.1, n)], axis=1)
    h = E.harmonics(stamps)
    steady = TRUE["level"] + (loads ** 2) @ np.array(TRUE["b"]) + np.array([*TRUE["year"], *TRUE["day"]]) @ h
    decay, oil, th = math.exp(-1.0 / TRUE["tau_h"]), np.empty(n), steady[0]
    for i in range(n):
        th = steady[i] + (th - steady[i]) * decay
        oil[i] = th
    oil = oil + rng.normal(0, noise, n)
    lines = ["date," + ",".join(LOADS) + ",OT"]
    for i in range(n):
        if year2_text and stamps[i] >= "2017-07-01":
            lines.append(f"{stamps[i]}," + ",".join(["unread"] * 7))
        else:
            lines.append(f"{stamps[i]}," + ",".join(f"{v:.6f}" for v in loads[i]) + f",{oil[i]:.6f}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def setup(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    protocol = E.load()
    for name, f in protocol["data"]["files"].items():
        synthetic(data / f["file"], seed=1 if name == "ETTh1" else 2)
        f["sha256"] = E.sha256(data / f["file"])
    path = tmp_path / "protocol.json"
    path.write_text(json.dumps(protocol), encoding="utf-8")
    return {"protocol_path": path, "data_dir": data, "card": tmp_path / "card.json"}, tmp_path / "report" / "ett.json"


def test_the_fit_never_parses_year_two(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    protocol = E.load()
    for name, f in protocol["data"]["files"].items():
        synthetic(data / f["file"], year2_text=True)
        f["sha256"] = E.sha256(data / f["file"])
    path = tmp_path / "protocol.json"
    path.write_text(json.dumps(protocol), encoding="utf-8")
    card = E.fit(path, data, tmp_path / "card.json")
    assert card["transformers"]["ETTh1"]["hours"] == 8760  # year 1 only
    with pytest.raises(ValueError):  # year 2 really is unparseable, so the fit above did not touch it
        E.read(data / "ETTh1.csv", *protocol["split"]["year2"], protocol)


def test_the_fit_recovers_the_known_transformer_and_year_two_beats_the_seasonal_mean(setup):
    paths, report = setup
    card = E.fit(**paths)
    t = card["transformers"]["ETTh1"]
    p = t["parameters"]
    assert t["converged"] and abs(p["tau_h"] - TRUE["tau_h"]) < 0.3 and abs(p["level"] - TRUE["level"]) < 1.0
    assert abs(p["b_HUFL"] - 0.02) < 0.004 and abs(p["b_LULL"] - 0.05) < 0.05 and p["b_HULL"] >= 0.0
    assert t["sigma"] == 0.5 and 0.25 < t["year1"]["rmse"] < 0.35  # noise 0.3 is under the 0.5 floor
    r = E.test(**paths, report=report)
    one = r["transformers"]["ETTh1"]
    assert one["hours"] == 8660 and one["first"] == "2017-07-01 00:00:00"
    assert one["m1"]["carries_over"] and one["m1"]["model"]["rmse"] < 0.4 and one["m1"]["rmse_skill"] > 0.5
    assert one["m2"]["episodes"] == 0  # a healthy unit with the true structure stays quiet
    assert report.with_suffix(".md").read_text(encoding="utf-8").startswith("# ETT check")


def test_year_two_is_read_once_and_only_against_an_unchanged_fit(setup):
    paths, report = setup
    with pytest.raises(RuntimeError, match="no fit card"):
        E.test(**paths, report=report)
    E.fit(**paths)
    protocol = json.loads(paths["protocol_path"].read_text(encoding="utf-8"))
    paths["protocol_path"].write_text(json.dumps({**protocol, "status": "edited"}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="changed since the fit: protocol"):
        E.test(**paths, report=report)
    paths["protocol_path"].write_text(json.dumps(protocol), encoding="utf-8")
    E.test(**paths, report=report)
    with pytest.raises(RuntimeError, match="read once"):
        E.test(**paths, report=report)


def test_a_file_that_is_not_the_declared_one_is_refused(setup):
    paths, _ = setup
    f = paths["data_dir"] / "ETTh2.csv"
    f.write_text(f.read_text(encoding="utf-8").replace("2016-07-01 00:00:00,", "2016-07-01 00:00:00,1", 1), encoding="utf-8")
    with pytest.raises(ValueError, match="ETTh2.csv is not the declared file"):
        E.fit(**paths)


def test_the_cusum_counts_each_hour_as_sixty_minutes():
    k, h, cap = 0.5, 2219.0, 1.1
    on = E.cusum(np.full(100, k + 1.0), k, h, cap)  # 60 per hour: above 2219 after 37 hours
    assert not on[:36].any() and on[36:].all()
    assert not E.cusum(np.full(1000, k - 0.01), k, h, cap).any()
    # the cap: after a long excess the sum clears in a bounded time once the residual is back
    z = np.concatenate([np.full(500, 5.0), np.full(10, -5.0)])
    on = E.cusum(z, k, h, cap)
    assert on[499] and not on[-1]


def test_episodes_follow_the_studys_hour_rule():
    t = np.arange(10) * 3600.0
    stamps = [f"2017-07-01 0{i}:00:00" for i in range(10)]
    on = np.array([0, 1, 1, 0, 1, 0, 0, 0, 1, 0], dtype=bool)
    eps = E.episodes(on, t, np.arange(10.0), stamps)
    assert [(e["start"][-8:-6], e["hours"]) for e in eps] == [("01", 2), ("04", 1), ("08", 1)]
    assert eps[0]["max_z"] == 2.0 and E.upper95(0, 360.0) == pytest.approx(-math.log(0.05) / 360.0)


def test_a_gap_in_the_series_is_refused(tmp_path):
    protocol = E.load()
    f = synthetic(tmp_path / "ETTh1.csv")
    lines = f.read_text(encoding="utf-8").splitlines()
    f.write_text("\n".join(lines[:100] + lines[101:]) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="1 steps differ"):
        E.read(f, *protocol["split"]["year1"], protocol)
