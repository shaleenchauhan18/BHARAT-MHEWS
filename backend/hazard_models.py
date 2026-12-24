"""The five weather hazard models, trained on real events by scripts/train_models.py.

Each model turns weather into one number, and that number into a 0-100 score. Watch, Alert and Take
action start at the values that only 3%, 1% and 0.3% of days reach, so a level means the same rarity
for every hazard.
"""

import json
from functools import lru_cache
from typing import Any

import numpy as np

from backend import config

# Rain is used as a logarithm, because 10 to 60 mm matters more than 210 to 260 mm.
LOG_INPUTS = {"rain_24h_mm", "rain_72h_mm"}


@lru_cache(maxsize=2)
def load_models(for_replays: bool = False) -> dict[str, Any]:
    """Load the models. Replays use a second set, trained without the year being replayed."""
    path = config.REPLAY_MODELS_PATH if for_replays else config.HAZARD_MODELS_PATH
    document = json.loads(path.read_text(encoding="utf-8"))
    for model in document["hazards"].values():
        for tree in model.get("trees", []):
            for name, values in tree.items():
                tree[name] = np.array(values)
    return document


def fill_missing(model: dict[str, Any], values: np.ndarray) -> np.ndarray:
    return np.where(np.isnan(values), model["medians"], values)


def linear_predictor(model: dict[str, Any], values: np.ndarray) -> np.ndarray:
    table = fill_missing(model, values)
    for position, name in enumerate(model["inputs"]):
        if name in LOG_INPUTS:
            table[:, position] = np.log1p(table[:, position])
    return table @ np.array(model["weights"]) + model["intercept"]


def tree_predictor(model: dict[str, Any], values: np.ndarray) -> np.ndarray:
    """Follow every tree from its root to a leaf and add up the leaf values."""
    table = fill_missing(model, values)
    rows = np.arange(len(table))
    total = np.full(len(table), model["intercept"], dtype=float)
    for tree in model["trees"]:
        node = np.zeros(len(table), dtype=int)
        while not (is_leaf := tree["left"][node] == 0).all():
            goes_left = table[rows, tree["input"][node]] <= tree["limit"][node]
            node = np.where(is_leaf, node, np.where(goes_left, tree["left"][node], tree["right"][node]))
        total += tree["value"][node]
    return total


def predict_scores(
    hazard: str, rows: list[dict[str, float]], for_replays: bool = False
) -> list[float]:
    model = load_models(for_replays)["hazards"][hazard]
    values = np.array([[row[name] for name in model["inputs"]] for row in rows], dtype=float)
    predictor = tree_predictor if "trees" in model else linear_predictor
    points = model["score_points"]
    scores = np.interp(predictor(model, values), points["predictor"], points["score"])
    return [float(score) for score in scores]


def metrics(hazard: str) -> dict[str, Any]:
    """Describe the test on real events at the Watch level.

    Recall is the share of real events caught. Precision compares them with quiet days that were
    wrongly flagged.
    """
    test = load_models()["hazards"][hazard]["test"]
    result = test["methods"]["model"]
    watch = result["levels"]["watch"]
    caught = watch["caught"]
    false_alarms = watch["quiet_days_flagged_share"] * test["quiet_days"]
    recall, precision = caught / test["events"], caught / (caught + false_alarms)
    return {
        "recall": round(recall, 4),
        "precision": round(precision, 4),
        "f1": round(2 * recall * precision / (recall + precision), 4),
        "roc_auc": result["auc"],
        "tested_on": "real_events",
    }
