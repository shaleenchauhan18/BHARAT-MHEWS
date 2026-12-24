"""The flood model trained on recorded floods: a weighted sum turned into a 0-100 score."""

import json
from functools import lru_cache
from typing import Any

import numpy as np

from backend import config


@lru_cache(maxsize=1)
def load_model() -> dict[str, Any]:
    return json.loads(config.FLOOD_MODEL_PATH.read_text(encoding="utf-8"))


def transform(values: np.ndarray) -> np.ndarray:
    """Use the logarithm of rain, because 10 to 60 mm matters more than 210 to 260 mm."""
    result = np.array(values, dtype=float)
    result[:, :2] = np.log1p(result[:, :2])
    return result


def linear_predictor(model: dict[str, Any], values: np.ndarray) -> np.ndarray:
    filled = np.where(np.isnan(values), model["medians"], values)
    return transform(filled) @ np.array(model["weights"]) + model["intercept"]


def flood_metrics() -> dict[str, Any]:
    """Describe the test on recorded floods in the same form as the other hazards.

    Recall is the share of floods caught at Watch. Precision compares those floods with the quiet
    days that were wrongly flagged.
    """
    test = load_model()["test"]
    result = test["methods"]["new"]
    watch = result["levels"]["watch"]
    caught = watch["floods_caught"]
    false_alarms = round(watch["quiet_days_flagged_share"] * test["test_quiet_days"])
    recall, precision = caught / test["test_floods"], caught / (caught + false_alarms)
    return {
        "recall": round(recall, 4),
        "precision": round(precision, 4),
        "f1": round(2 * recall * precision / (recall + precision), 4),
        "roc_auc": result["auc"],
        "tested_on": "recorded_floods",
    }


def flood_scores(rows: list[dict[str, float]]) -> list[float]:
    model = load_model()
    values = np.array([[row[name] for name in model["features"]] for row in rows], dtype=float)
    points = model["score_points"]
    scores = np.interp(linear_predictor(model, values), points["predictor"], points["score"])
    return [float(score) for score in scores]
