"""Train the flood model on recorded floods from 2018-2021 and test it once on 2022-2023.

The model is a logistic regression on the app's four flood inputs. Weights cannot be negative, so
more rain or wetter ground never lowers the score. Alarm levels are set on quiet training days, so
every method is compared at the same rate of false alarms.
"""

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import numpy as np
import pandas as pd
from scipy.optimize import minimize
from sklearn.metrics import roc_auc_score

from backend import config
from backend.flood_model import linear_predictor, transform
from backend.ml_model import get_bundle
from scripts import evaluate_floods as evaluation

FEATURES = ["rain_24h_mm", "rain_72h_mm", "basin_saturation", "drainage_proximity"]
LAST_TRAINING_DAY = pd.Timestamp("2021-12-31")
QUIET_DAYS_FLAGGED = {"watch": 0.03, "alert": 0.01, "action": 0.003}
LEVEL_SCORES = {"watch": 30.0, "alert": 50.0, "action": 75.0}
PENALTY = 1.0
BOOTSTRAPS = 1000
DRIEST = {"rain_24h_mm": 0, "rain_72h_mm": 0, "basin_saturation": 0, "drainage_proximity": 0}
WETTEST = {
    "rain_24h_mm": 400, "rain_72h_mm": 600, "basin_saturation": 1, "drainage_proximity": 1,
}  # fmt: skip


def fit(features: pd.DataFrame, labels: np.ndarray) -> dict[str, Any]:
    values = transform(features[FEATURES].to_numpy(float))
    mean, spread = values.mean(axis=0), values.std(axis=0)
    scaled = (values - mean) / spread

    def loss(weights: np.ndarray) -> tuple[float, np.ndarray]:
        predictor = scaled @ weights[1:] + weights[0]
        error = 1 / (1 + np.exp(-predictor)) - labels
        value = np.sum(np.logaddexp(0, predictor) - labels * predictor)
        slope = scaled.T @ error + PENALTY * weights[1:]
        return (
            value + PENALTY * np.sum(weights[1:] ** 2) / 2,
            np.concatenate([[error.sum()], slope]),
        )

    start = np.zeros(len(FEATURES) + 1)
    start[0] = -5
    bounds = [(None, None)] + [(0, None)] * len(FEATURES)
    weights = minimize(loss, start, jac=True, method="L-BFGS-B", bounds=bounds).x
    # Weights are stored for unscaled inputs, so the app needs only a weighted sum.
    unscaled = weights[1:] / spread
    return {
        "features": FEATURES,
        "weights": [round(float(value), 6) for value in unscaled],
        "intercept": round(float(weights[0] - mean @ unscaled), 6),
        "medians": [round(float(value), 4) for value in features[FEATURES].median()],
    }


def main() -> None:
    evaluation.CACHE.mkdir(exist_ok=True)
    with httpx.Client(timeout=httpx.Timeout(120, connect=10), follow_redirects=True) as client:
        records = evaluation.load_records(client)
        hours = evaluation.hourly_features(evaluation.load_weather(client))
    first = pd.Timestamp(evaluation.FIRST_DAY)
    last = pd.Timestamp(evaluation.LAST_DAY)
    records = records[(records["end"] >= first) & (records["start"] <= last)]
    floods = evaluation.episodes(records)
    floods = floods[floods["start"] >= first + pd.Timedelta(days=4)]
    is_training_flood = floods["start"] <= LAST_TRAINING_DAY

    inputs = hours.groupby(["zone", "day"])[FEATURES].max()
    is_quiet = evaluation.label_days(inputs, records)
    training_day = inputs.index.get_level_values("day") <= LAST_TRAINING_DAY
    wet = evaluation.flood_peaks(inputs, floods[is_training_flood])
    dry = evaluation.two_day_peaks(inputs)[is_quiet & training_day]
    model = fit(pd.concat([wet, dry]), np.r_[np.ones(len(wet)), np.zeros(len(dry))])

    bundle = get_bundle()
    hours["new"] = linear_predictor(model, hours[FEATURES].to_numpy(float))
    hours["old"] = bundle["models"]["flood"].predict_proba(hours[bundle["features"]["flood"]])[:, 1]
    hours["rain"] = hours["rain_24h_mm"]
    days = hours.groupby(["zone", "day"])[["new", "old", "rain"]].max()
    calm_training = days[is_quiet & training_day]
    limits = {
        method: {
            level: float(calm_training[method].quantile(1 - share))
            for level, share in QUIET_DAYS_FLAGGED.items()
        }
        for method in ("new", "old", "rain")
    }

    peaks = evaluation.flood_peaks(days, floods[~is_training_flood]).reset_index(drop=True)
    calm = days[is_quiet & ~training_day]
    calm_pairs = evaluation.two_day_peaks(days)[is_quiet & ~training_day]

    def area(method: str, chosen: pd.DataFrame) -> float:
        labels = np.r_[np.ones(len(chosen)), np.zeros(len(calm_pairs))]
        return float(roc_auc_score(labels, np.r_[chosen[method], calm_pairs[method]]))

    rng = np.random.default_rng(config.RANDOM_SEED)
    differences: dict[str, list[float]] = {"auc_new_minus_old": [], "auc_new_minus_rain": []}
    caught: dict[str, list[float]] = {"watch_new_minus_old": [], "watch_new_minus_rain": []}
    for _ in range(BOOTSTRAPS):
        chosen = peaks.iloc[rng.integers(0, len(peaks), len(peaks))]
        for other in ("old", "rain"):
            differences[f"auc_new_minus_{other}"].append(area("new", chosen) - area(other, chosen))
            hits = {
                method: (chosen[method] >= limits[method]["watch"]).mean()
                for method in ("new", other)
            }
            caught[f"watch_new_minus_{other}"].append(hits["new"] - hits[other])
    test = {
        "training_period": [evaluation.FIRST_DAY, f"{LAST_TRAINING_DAY:%Y-%m-%d}"],
        "test_period": ["2022-01-01", evaluation.LAST_DAY],
        "training_floods": len(wet),
        "test_floods": len(peaks),
        "test_quiet_days": len(calm),
        "methods": {
            method: {
                "auc": round(area(method, peaks), 3),
                "levels": {
                    level: {
                        "floods_caught": int((peaks[method] >= limit).sum()),
                        "quiet_days_flagged_share": round(
                            float((calm[method] >= limit).mean()), 4
                        ),
                        "limit": round(limit, 3),
                    }
                    for level, limit in limits[method].items()
                },
            }
            for method in ("new", "old", "rain")
        },
        "old_model_at_original_levels": {
            level: {
                "floods_caught": int((peaks["old"] * 100 >= score).sum()),
                "quiet_days_flagged_share": round(float((calm["old"] * 100 >= score).mean()), 4),
            }
            for level, score in LEVEL_SCORES.items()
        },
        "difference_95_percent_range": {
            name: [round(float(value), 3) for value in np.percentile(values, [2.5, 97.5])]
            for name, values in {**differences, **caught}.items()
        },
    }
    edges = [
        float(linear_predictor(model, np.array([list(row.values())], float))[0])
        for row in (DRIEST, WETTEST)
    ]
    model["score_points"] = {
        "predictor": [round(v, 5) for v in (edges[0], *limits["new"].values(), edges[1])],
        "score": [0.0, *LEVEL_SCORES.values(), 100.0],
    }
    model["trained_at"] = datetime.now(UTC).isoformat()
    model["test"] = test
    config.FLOOD_MODEL_PATH.write_text(json.dumps(model, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(model, indent=1))


if __name__ == "__main__":
    main()
