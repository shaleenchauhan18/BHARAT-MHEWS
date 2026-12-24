import numpy as np
import pytest

from scripts import first_models
from scripts.synthetic_data import FEATURES, generate

BASE = {
    "rain_24h_mm": 60,
    "rain_72h_mm": 100,
    "basin_saturation": 0.5,
    "drainage_proximity": 0.7,
    "wind_speed_kmh": 40,
    "wind_gust_kmh": 60,
    "pressure_fall_24h_hpa": 5,
    "surge_exposure": 0.6,
    "coast_distance_km": 5,
    "slope_deg": 30,
    "soil_moisture": 0.3,
    "terrain_susceptibility": 0.8,
    "temperature_anomaly_c": 3,
    "heat_index_c": 38,
    "cape_jkg": 1000,
    "temperature_c": 32,
    "humidity_pct": 40,
    "vapour_pressure_deficit_kpa": 2.5,
    "vegetation_index": 0.7,
    "days_since_rain": 4,
}


@pytest.fixture(scope="module")
def flood():
    return first_models.train_hazard("flood")


@pytest.mark.parametrize("hazard", FEATURES)
def test_no_site_is_shared_between_train_and_test(hazard):
    frame, labels, sites = generate(hazard)
    train, test = first_models.split_by_site(frame, labels, sites)
    assert set(sites.iloc[train]).isdisjoint(sites.iloc[test])
    assert len(train) + len(test) == len(frame)
    assert frame.isna().any().any()


def test_preprocessing_is_fitted_on_training_rows_only(flood):
    model, _ = flood
    frame, labels, sites = generate("flood")
    train, _ = first_models.split_by_site(frame, labels, sites)
    pipeline = model.calibrated_classifiers_[0].estimator
    medians = np.nanmedian(frame.iloc[train], axis=0)
    assert pipeline.named_steps["imputer"].statistics_ == pytest.approx(medians)
    filled = frame.iloc[train].fillna(dict(zip(frame.columns, medians, strict=True)))
    assert pipeline.named_steps["scaler"].mean_ == pytest.approx(filled.mean().to_numpy())
    assert medians != pytest.approx(np.nanmedian(frame, axis=0))


def test_training_is_repeatable(flood):
    _, metrics = flood
    assert first_models.get_bundle()["metrics"]["flood"] == metrics


@pytest.mark.parametrize("hazard", FEATURES)
def test_metrics_are_complete_and_better_than_chance(hazard):
    metrics = first_models.get_bundle()["metrics"][hazard]
    assert all(0 <= metrics[key] <= 1 for key in ("recall", "precision", "f1", "roc_auc"))
    assert metrics["roc_auc"] > 0.8
    assert set(metrics["feature_importances"]) == set(FEATURES[hazard])


@pytest.mark.parametrize(
    ("hazard", "feature"), [(hazard, name) for hazard, names in FEATURES.items() for name in names]
)
def test_risk_moves_in_the_expected_direction(hazard, feature):
    span = np.linspace(0, 1, 25) * max(BASE[feature] * 4, 1)
    scores = first_models.predict_scores(hazard, [{**BASE, feature: value} for value in span])
    steps = np.diff(scores) * FEATURES[hazard][feature]
    assert (steps >= -1e-9).all()


@pytest.mark.parametrize(
    ("hazard", "severe"),
    [
        ("flood", {"rain_24h_mm": 300, "rain_72h_mm": 450, "basin_saturation": 0.95}),
        ("cyclone", {"wind_speed_kmh": 160, "wind_gust_kmh": 220, "pressure_fall_24h_hpa": 30}),
        ("landslide", {"rain_72h_mm": 400, "soil_moisture": 0.48, "slope_deg": 36}),
        ("heatwave", {"temperature_anomaly_c": 9, "heat_index_c": 52}),
        (
            "wildfire",
            {
                "temperature_c": 43,
                "humidity_pct": 10,
                "vapour_pressure_deficit_kpa": 7,
                "wind_speed_kmh": 45,
                "days_since_rain": 7,
                "vegetation_index": 0.9,
            },
        ),
    ],
)
def test_severe_conditions_reach_red(hazard, severe):
    assert first_models.predict_scores(hazard, [{**BASE, **severe}])[0] >= 75
