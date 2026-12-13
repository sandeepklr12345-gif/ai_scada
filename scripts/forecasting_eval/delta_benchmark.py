"""Optional Unit 1 release comparison. Fits temporary models and leaves deployed artifacts unchanged."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from . import unit1_eval as ev


def benchmark(features, lightgbm_model):
    results = {}
    for horizon, steps in ev.HORIZONS.items():
        frame, target = ev.horizon_frame(features, steps, tail=max(ev.HORIZONS.values()))
        x = frame.drop(columns=ev.TIME_FEATURES)
        power = x[ev.POWER].to_numpy()
        delta = target - power
        folds = []
        for fold in ev.README_FOLDS:
            train, test = ev.readme_split(len(frame), fold)
            train = ev.gapped(train, steps)
            assert train.stop - 1 + steps < test.start
            scores = {"persistence": ev.rmse(delta[test])}
            for name, factory in [("Ridge", ev.ridge), ("LightGBM", lightgbm_model), ("HGB", ev.hgb)]:
                model = factory()
                # The source column names contain characters unsupported by LightGBM.
                inputs = x.set_axis([f"x{i}" for i in range(x.shape[1])], axis=1)
                model.fit(inputs.iloc[train], delta[train])
                scores[name] = ev.rmse(delta[test] - model.predict(inputs.iloc[test]))
            folds.append(scores)
        results[horizon] = {
            "folds": folds,
            "mean_rmse_mw": {key: float(np.mean([f[key] for f in folds])) for key in folds[0]},
        }
    return results


def main():
    from lightgbm import LGBMRegressor, __version__ as version

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xlsx", type=Path, default=ev.DEFAULT_XLSX)
    args = parser.parse_args()
    names = json.loads(ev.MANIFEST.read_text(encoding="utf-8"))["features"]
    features = ev.build_features(pd.read_excel(args.xlsx, engine="openpyxl"), names)

    def lightgbm_model():
        return LGBMRegressor(max_depth=3, num_leaves=8, learning_rate=0.05, n_estimators=200,
                             random_state=0, n_jobs=1, deterministic=True, force_col_wise=True, verbosity=-1)

    with threadpool_limits(limits=1):
        result = benchmark(features, lightgbm_model)
    created = datetime.now(timezone.utc)
    code = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    print(json.dumps({"run_id": f"{created:%Y%m%dT%H%M%SZ}-{code[:8]}", "created_utc": created.isoformat(),
                      "code_sha256": code, "split_code_sha256": hashlib.sha256(Path(ev.__file__).read_bytes()).hexdigest(),
                      "workbook_sha256": hashlib.sha256(args.xlsx.read_bytes()).hexdigest(),
                      "lightgbm": version, "horizons": result}, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
