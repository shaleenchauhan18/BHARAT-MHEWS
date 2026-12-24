"""The first version of the hazard models, trained on synthetic data.

The app no longer uses them. They stay as a baseline, so train_models.py can show how much was
gained by learning from real events.
"""

import os
from functools import lru_cache
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from backend import config
from scripts.synthetic_data import FEATURES, generate


def split_by_site(
    frame: pd.DataFrame, labels: pd.Series, sites: pd.Series
) -> tuple[np.ndarray, np.ndarray]:
    splitter = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=config.RANDOM_SEED)
    return next(splitter.split(frame, labels, sites))


def build_pipeline(hazard: str) -> Pipeline:
    return Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            (
                "classifier",
                HistGradientBoostingClassifier(
                    max_iter=150,
                    learning_rate=0.06,
                    max_leaf_nodes=15,
                    min_samples_leaf=30,
                    l2_regularization=1.0,
                    monotonic_cst=list(FEATURES[hazard].values()),
                    random_state=config.RANDOM_SEED,
                ),
            ),
        ]
    )


def train_hazard(hazard: str) -> tuple[CalibratedClassifierCV, dict[str, Any]]:
    frame, labels, sites = generate(hazard)
    train, test = split_by_site(frame, labels, sites)
    x_train, y_train = frame.iloc[train], labels.iloc[train]
    x_test, y_test = frame.iloc[test], labels.iloc[test]
    folds = list(GroupKFold(n_splits=4).split(x_train, y_train, sites.iloc[train]))
    model = CalibratedClassifierCV(
        build_pipeline(hazard), method="sigmoid", cv=folds, ensemble=False
    )
    model.fit(x_train, y_train)
    probabilities = model.predict_proba(x_test)[:, 1]
    predictions = (probabilities >= 0.5).astype(int)
    importance = permutation_importance(
        model, x_test, y_test, scoring="roc_auc", n_repeats=5, random_state=config.RANDOM_SEED
    )
    ranked = sorted(
        zip(FEATURES[hazard], importance.importances_mean, strict=True),
        key=lambda item: item[1],
        reverse=True,
    )
    metrics = {
        "recall": round(float(recall_score(y_test, predictions)), 4),
        "precision": round(float(precision_score(y_test, predictions)), 4),
        "f1": round(float(f1_score(y_test, predictions)), 4),
        "roc_auc": round(float(roc_auc_score(y_test, probabilities)), 4),
        "train_rows": len(train),
        "test_rows": len(test),
        "test_positive_rate": round(float(y_test.mean()), 4),
        "feature_importances": {name: round(float(value), 4) for name, value in ranked},
    }
    return model, metrics


@lru_cache(maxsize=1)
def get_bundle() -> dict[str, Any]:
    """Train every model. The seed is fixed, so the result is always the same."""
    workers = max(1, min(len(FEATURES), (os.cpu_count() or 2) // 2))
    results = joblib.Parallel(n_jobs=workers)(
        joblib.delayed(train_hazard)(hazard) for hazard in FEATURES
    )
    return {
        "features": {hazard: list(names) for hazard, names in FEATURES.items()},
        "models": {hazard: model for hazard, (model, _) in zip(FEATURES, results, strict=True)},
        "metrics": {hazard: values for hazard, (_, values) in zip(FEATURES, results, strict=True)},
    }


def predict_scores(hazard: str, rows: list[dict[str, float]]) -> list[float]:
    bundle = get_bundle()
    frame = pd.DataFrame(rows, columns=bundle["features"][hazard], dtype=float)
    return [float(value) * 100 for value in bundle["models"][hazard].predict_proba(frame)[:, 1]]
