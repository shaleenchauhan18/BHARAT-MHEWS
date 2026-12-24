import logging
import os
import threading
import time
from datetime import UTC, datetime
from typing import Any

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.inspection import permutation_importance
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from backend import config
from backend.data_generator import FEATURES, generate

MODEL_VERSION = 1
logger = logging.getLogger("uvicorn.error")
_lock = threading.Lock()
_bundle: dict[str, Any] | None = None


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


def train_all() -> dict[str, Any]:
    workers = config.TRAIN_WORKERS or max(1, min(len(FEATURES), (os.cpu_count() or 2) // 2))
    results = joblib.Parallel(n_jobs=workers)(
        joblib.delayed(train_hazard)(hazard) for hazard in FEATURES
    )
    models = {hazard: model for hazard, (model, _) in zip(FEATURES, results, strict=True)}
    metrics = {hazard: values for hazard, (_, values) in zip(FEATURES, results, strict=True)}
    return {
        "version": MODEL_VERSION,
        "sklearn_version": sklearn.__version__,
        "seed": config.RANDOM_SEED,
        "trained_at": datetime.now(UTC).isoformat(),
        "features": {hazard: list(names) for hazard, names in FEATURES.items()},
        "models": models,
        "metrics": metrics,
    }


def save_bundle(bundle: dict[str, Any]) -> None:
    config.MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = config.MODEL_PATH.with_suffix(".tmp.pkl")
    joblib.dump(bundle, temporary)
    temporary.replace(config.MODEL_PATH)


def bundle_is_current(bundle: Any) -> bool:
    return (
        isinstance(bundle, dict)
        and bundle.get("version") == MODEL_VERSION
        and bundle.get("sklearn_version") == sklearn.__version__
        and bundle.get("features") == {hazard: list(names) for hazard, names in FEATURES.items()}
    )


def load_saved_bundle() -> dict[str, Any] | None:
    if not config.MODEL_PATH.exists():
        logger.info("No trained models found. Training them now.")
        return None
    try:
        bundle = joblib.load(config.MODEL_PATH)
    except Exception as error:
        logger.warning("Saved models are unreadable (%s). Training again.", type(error).__name__)
        return None
    if not bundle_is_current(bundle):
        logger.info("Saved models are out of date. Training again.")
        return None
    return bundle


def is_ready() -> bool:
    return _bundle is not None


def get_bundle() -> dict[str, Any]:
    global _bundle
    with _lock:
        if _bundle is None:
            _bundle = load_saved_bundle()
            if _bundle is None:
                trained = train_all()
                save_bundle(trained)
                _bundle = trained
        return _bundle


def predict_scores(hazard: str, rows: list[dict[str, float]]) -> list[float]:
    bundle = get_bundle()
    frame = pd.DataFrame(rows, columns=bundle["features"][hazard], dtype=float)
    return [float(value) * 100 for value in bundle["models"][hazard].predict_proba(frame)[:, 1]]


def main() -> None:
    started = time.perf_counter()
    bundle = train_all()
    save_bundle(bundle)
    for hazard, values in bundle["metrics"].items():
        summary = "  ".join(f"{key}={values[key]:.3f}" for key in ("recall", "precision", "f1", "roc_auc"))
        print(f"{hazard:<10} {summary}")
    print(f"Saved {config.MODEL_PATH} in {time.perf_counter() - started:.1f}s")
    print(config.MODEL_CAVEAT)


if __name__ == "__main__":
    main()
