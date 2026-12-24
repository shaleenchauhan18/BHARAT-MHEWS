"""Train the five weather hazard models on real events and test them on years they never saw.

Four models are logistic regressions on inputs the app has live, and wildfire uses small decision
trees. All are held to the physically sensible direction, so more rain or a stronger wind never
lowers a score.

The test leaves out one year at a time: 2014 is scored by a model trained on 2015-2023, and so on.
Watch, Alert and Take action are set so that 3%, 1% and 0.3% of all days in the training years reach
them. Every method gets the same share, so only the number of real events it catches differs.
"""

import json
import os
import re
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import roc_auc_score

from backend import config
from backend.data_sources import load_normals
from backend.hazard_models import LOG_INPUTS, linear_predictor, tree_predictor
from backend.hazards import NORMAL_PRESSURE_HPA, WET_HOUR_MM
from backend.zones import ZONES
from scripts import hazard_data

# Each input, and whether a higher value should raise (1) or lower (-1) the risk.
INPUTS: dict[str, dict[str, int]] = {
    "flood": {
        "rain_24h_mm": 1,
        "rain_72h_mm": 1,
        "soil_moisture": 1,
        "drainage_proximity": 1,
    },
    "cyclone": {
        "wind_speed_kmh": 1,
        "wind_gust_kmh": 1,
        "pressure_fall_24h_hpa": 1,
        "pressure_deficit_hpa": 1,
        "rain_24h_mm": 1,
        "coast_distance_km": -1,
    },
    "landslide": {
        "rain_24h_mm": 1,
        "rain_72h_mm": 1,
        "soil_moisture": 1,
        "slope_deg": 1,
        "terrain_susceptibility": 1,
    },
    "heatwave": {
        "temperature_max_24h_c": 1,
        "temperature_anomaly_c": 1,
        "humidity_pct": -1,
        "elevation_m": 1,
    },
    "wildfire": {
        "temperature_max_24h_c": 1,
        "humidity_pct": -1,
        "wind_speed_kmh": 1,
        "vapour_pressure_deficit_kpa": 1,
        "days_since_rain": 1,
        "soil_moisture": -1,
        "vegetation_index": 1,
    },
}
# One familiar measurement that anyone could watch instead of a model.
SIMPLE_RULE = {
    "flood": "rain_24h_mm",
    "cyclone": "wind_gust_kmh",
    "landslide": "rain_72h_mm",
    "heatwave": "temperature_max_24h_c",
    "wildfire": "vapour_pressure_deficit_kpa",
}
STATIC = [
    "drainage_proximity",
    "coast_distance_km",
    "slope_deg",
    "terrain_susceptibility",
    "vegetation_index",
    "elevation_m",
]
# Trees caught clearly more real events only for wildfire. Elsewhere the gap was under three points,
# so the model that can be read as a formula was kept.
USES_TREES = {"wildfire"}
LEVELS = {"watch": 0.03, "alert": 0.01, "action": 0.003}
LEVEL_SCORES = {"watch": 30.0, "alert": 50.0, "action": 75.0}
PENALTY = 1.0
HOURS_BETWEEN_SCORES = 3
RECORD_MARGIN_DAYS = 3
BOOTSTRAPS = 1000
# The replays are from 2019, so they are scored by models that never saw that year.
REPLAY_YEAR = 2019


def hourly_inputs(weather: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Build the same inputs as the live app for every place, every three hours."""
    normals = load_normals()
    parts = []
    for zone in ZONES:
        frame = weather[zone.id]
        rain = frame["precipitation"]
        wet = frame.index.to_series().where(rain >= WET_HOUR_MM).ffill()
        table = pd.DataFrame(
            {
                "time": frame["time"],
                "rain_24h_mm": rain.rolling(24).sum(),
                "rain_72h_mm": rain.rolling(72).sum(),
                "soil_moisture": frame["soil_moisture_7_to_28cm"],
                "wind_speed_kmh": frame["wind_speed_10m"],
                "wind_gust_kmh": frame["wind_gusts_10m"],
                "pressure_fall_24h_hpa": -frame["pressure_msl"].diff(24),
                "pressure_deficit_hpa": NORMAL_PRESSURE_HPA - frame["pressure_msl"],
                "temperature_max_24h_c": frame["temperature_2m"].rolling(24).max(),
                "humidity_pct": frame["relative_humidity_2m"],
                "vapour_pressure_deficit_kpa": frame["vapour_pressure_deficit"],
                "days_since_rain": ((frame.index - wet) / 24).fillna(7).clip(upper=7),
            }
        ).iloc[72::HOURS_BETWEEN_SCORES]
        month = table["time"].dt.month.to_numpy() - 1
        table["temperature_anomaly_c"] = (
            table["temperature_max_24h_c"] - np.array(normals[zone.id]["max_c"])[month]
        )
        for name in STATIC:
            table[name] = getattr(zone, name)
        table["zone"] = zone.id
        parts.append(table)
    hours = pd.concat(parts, ignore_index=True)
    hours["day"] = hours.pop("time").dt.normalize()
    return hours


def load_events() -> dict[str, dict[str, Any]]:
    """Return each hazard's events, and which days count as quiet."""
    records = hazard_data.district_records()
    margin = pd.Timedelta(days=RECORD_MARGIN_DAYS)
    near_records = records.assign(start=records["start"] - margin, end=records["end"] + margin)
    cyclones, cyclones_around = hazard_data.cyclone_days()
    heatwaves, measured = hazard_data.heatwave_days()
    fires, any_fire = hazard_data.fire_days()
    return {
        # Records give a day but not an hour, so rain from the day before counts too.
        "flood": {
            "events": hazard_data.join_records(records[records["flood"]]),
            "lead_days": 1,
            "not_quiet": near_records,
        },
        "landslide": {
            "events": hazard_data.join_records(records[records["landslide"]]),
            "lead_days": 1,
            "not_quiet": near_records,
        },
        "cyclone": {"events": cyclones, "lead_days": 0, "not_quiet": cyclones_around},
        "heatwave": {"events": heatwaves, "lead_days": 0, "not_quiet": heatwaves, "only": measured},
        "wildfire": {"events": fires, "lead_days": 0, "not_quiet": any_fire},
    }


def listed_days(events: pd.DataFrame) -> pd.MultiIndex:
    pairs = [
        (zone, day)
        for zone, start, end in events.itertuples(index=False)
        for day in pd.date_range(start, end)
    ]
    return pd.MultiIndex.from_tuples(pairs, names=["zone", "day"])


def quiet_days(days: pd.MultiIndex, case: dict[str, Any]) -> np.ndarray:
    quiet = ~days.isin(listed_days(case["not_quiet"][["zone", "start", "end"]]))
    if "only" in case:
        quiet &= days.isin(listed_days(case["only"]))
    return quiet


def windows(days: pd.DataFrame, lead_days: int) -> pd.DataFrame:
    """Give each day the highest value of the days that count for an event on it."""
    if not lead_days:
        return days
    return days.groupby(level="zone", group_keys=False).apply(
        lambda group: group.rolling(lead_days + 1, min_periods=1).max()
    )


def event_peaks(days: pd.DataFrame, events: pd.DataFrame, lead_days: int) -> pd.DataFrame:
    rows = []
    lead = pd.Timedelta(days=lead_days)
    for zone, start, end in events.itertuples(index=False):
        window = days.loc[zone].loc[start - lead : end]
        if len(window):
            rows.append({"zone": zone, "year": start.year, **window.max().to_dict()})
    return pd.DataFrame(rows)


def fit(values: pd.DataFrame, labels: np.ndarray, signs: dict[str, int]) -> dict[str, Any]:
    names = list(signs)
    table = values[names].to_numpy(float).copy()
    for position, name in enumerate(names):
        if name in LOG_INPUTS:
            table[:, position] = np.log1p(table[:, position])
    mean, spread = table.mean(axis=0), table.std(axis=0)
    scaled = (table - mean) / spread

    def loss(weights: np.ndarray) -> tuple[float, np.ndarray]:
        predictor = scaled @ weights[1:] + weights[0]
        error = 1 / (1 + np.exp(-predictor)) - labels
        value = np.sum(np.logaddexp(0, predictor) - labels * predictor)
        slope = scaled.T @ error + PENALTY * weights[1:]
        return (
            value + PENALTY * np.sum(weights[1:] ** 2) / 2,
            np.concatenate([[error.sum()], slope]),
        )

    start = np.zeros(len(names) + 1)
    start[0] = np.log(labels.mean())
    bounds = [(None, None)] + [(0, None) if sign > 0 else (None, 0) for sign in signs.values()]
    weights = minimize(loss, start, jac=True, method="L-BFGS-B", bounds=bounds).x
    unscaled = weights[1:] / spread
    return {
        "inputs": names,
        "weights": [round(float(value), 6) for value in unscaled],
        "intercept": round(float(weights[0] - mean @ unscaled), 6),
        "medians": [round(float(value), 4) for value in values[names].median()],
    }


def fit_trees(values: pd.DataFrame, labels: np.ndarray, signs: dict[str, int]) -> Any:
    model = HistGradientBoostingClassifier(
        max_iter=150,
        learning_rate=0.05,
        max_leaf_nodes=8,
        min_samples_leaf=100,
        l2_regularization=5,
        monotonic_cst=list(signs.values()),
        random_state=config.RANDOM_SEED,
    )
    return model.fit(values[list(signs)].to_numpy(float), labels)


def export_trees(model: Any, values: pd.DataFrame, names: list[str]) -> dict[str, Any]:
    """Write the trees as plain numbers, so the app can use them without scikit-learn."""
    trees = []
    for (predictor,) in model._predictors:
        nodes = predictor.nodes
        trees.append(
            {
                "input": nodes["feature_idx"].tolist(),
                # Not rounded, because a limit can be exactly equal to a reading.
                "limit": nodes["num_threshold"].tolist(),
                "left": nodes["left"].tolist(),
                "right": nodes["right"].tolist(),
                "value": [round(float(value), 6) for value in nodes["value"]],
            }
        )
    return {
        "inputs": names,
        "intercept": round(float(model._baseline_prediction.item()), 6),
        "medians": [round(float(value), 4) for value in values[names].median()],
        "trees": trees,
    }


def raw_tree_scores(model: Any, values: pd.DataFrame, names: list[str]) -> np.ndarray:
    return model.decision_function(values[names].to_numpy(float))


def as_arrays(model: dict[str, Any]) -> dict[str, Any]:
    trees = [{name: np.array(values) for name, values in tree.items()} for tree in model["trees"]]
    return {**model, "trees": trees}


def limits(scores: pd.Series) -> dict[str, float]:
    """Set each level so that only this share of all days would reach it."""
    return {level: float(scores.quantile(1 - share)) for level, share in LEVELS.items()}


def test_hazard(
    hazard: str, hours: pd.DataFrame, case: dict[str, Any]
) -> tuple[str, dict[str, Any], dict[str, Any], dict[str, Any]]:
    signs = INPUTS[hazard]
    names = list(signs)
    lead = case["lead_days"]
    # Training uses the riskiest value of each input on each day.
    signed = hours[["zone", "day", *names]].copy()
    signed[names] = signed[names] * list(signs.values())
    daily = signed.groupby(["zone", "day"])[names].max()
    quiet = quiet_days(daily.index, case)
    wet = event_peaks(daily, case["events"], lead)
    dry = windows(daily, lead)[quiet]
    dry = dry.assign(year=dry.index.get_level_values("day").year)
    table = pd.concat([wet, dry], ignore_index=True)
    table[names] = table[names] * list(signs.values())
    labels = np.r_[np.ones(len(wet)), np.zeros(len(dry))]
    keys = hours[["zone", "day"]]

    def daily_scores(values: np.ndarray, rows: np.ndarray) -> pd.DataFrame:
        frame = keys[rows].assign(score=values)
        return frame.groupby(["zone", "day"])[["score"]].max()

    methods = ["model", "other_design", "first_model", "simple_rule"]
    uses_trees = hazard in USES_TREES
    caught = {name: {level: [] for level in LEVELS} for name in methods}
    flagged = {name: {level: [] for level in LEVELS} for name in methods}
    areas: dict[str, list[float]] = {name: [] for name in methods}
    counts = []
    for year in hazard_data.YEARS:
        inside = table["year"].to_numpy() != year
        model = fit(table[inside], labels[inside], signs)
        trees = fit_trees(table[inside], labels[inside], signs)
        every = np.ones(len(hours), bool)
        formula_scores = linear_predictor(model, hours[names].to_numpy(float))
        tree_scores = raw_tree_scores(trees, hours, names)
        values = {
            "model": tree_scores if uses_trees else formula_scores,
            "other_design": formula_scores if uses_trees else tree_scores,
            "first_model": hours[f"first_{hazard}"].to_numpy(),
            "simple_rule": hours[SIMPLE_RULE[hazard]].to_numpy(),
        }
        events = case["events"]
        events = events[events["start"].dt.year == year]
        for name in methods:
            days = daily_scores(values[name], every)
            in_year = days.index.get_level_values("day").year == year
            limit = limits(days["score"][~in_year])
            calm = days[quiet & in_year]["score"]
            for level in LEVELS:
                flagged[name][level] += (calm >= limit[level]).tolist()
            if not len(events):
                continue
            peaks = event_peaks(days, events, lead)["score"]
            for level in LEVELS:
                caught[name][level] += (peaks >= limit[level]).tolist()
            pairs = windows(days, lead)[quiet & in_year]["score"]
            truth = np.r_[np.ones(len(peaks)), np.zeros(len(pairs))]
            areas[name].append(roc_auc_score(truth, np.r_[peaks, pairs]))
        if len(events):
            counts.append(len(events))

    rng = np.random.default_rng(config.RANDOM_SEED)
    total = len(caught["model"]["watch"])
    result = {
        "events": total,
        "years_with_events": len(counts),
        "quiet_days": int(quiet.sum()),
        "methods": {
            name: {
                "auc": round(float(np.average(areas[name], weights=counts)), 3),
                "levels": {
                    level: {
                        "caught": int(np.sum(caught[name][level])),
                        "quiet_days_flagged_share": round(float(np.mean(flagged[name][level])), 4),
                    }
                    for level in LEVELS
                },
            }
            for name in methods
        },
        "caught_difference_95_percent_range": {},
    }
    ours = np.array(caught["model"]["watch"], float)
    for name in methods[1:]:
        gap = ours - np.array(caught[name]["watch"], float)
        means = [gap[rng.integers(0, total, total)].mean() for _ in range(BOOTSTRAPS)]
        low, high = np.percentile(means, [2.5, 97.5])
        result["caught_difference_95_percent_range"][name] = [
            round(float(low), 3),
            round(float(high), 3),
        ]

    def build(rows: np.ndarray, skipped_year: int | None) -> dict[str, Any]:
        if uses_trees:
            built = export_trees(fit_trees(table[rows], labels[rows], signs), table[rows], names)
            scores = tree_predictor(as_arrays(built), hours[names].to_numpy(float))
        else:
            built = fit(table[rows], labels[rows], signs)
            scores = linear_predictor(built, hours[names].to_numpy(float))
        days = daily_scores(scores, np.ones(len(hours), bool))["score"]
        limit = limits(days[days.index.get_level_values("day").year != skipped_year])
        top = max(float(days.max()), limit["action"] + (limit["action"] - limit["watch"]))
        built["score_points"] = {
            "predictor": [round(v, 5) for v in (float(days.min()), *limit.values(), top)],
            "score": [0.0, *LEVEL_SCORES.values(), 100.0],
        }
        return built

    final = build(np.ones(len(table), bool), None)
    unseen = build(table["year"].to_numpy() != REPLAY_YEAR, REPLAY_YEAR)
    return hazard, final, unseen, result


def add_first_model_scores(hours: pd.DataFrame) -> pd.DataFrame:
    """Score the same hours with the first version of the models, trained on synthetic data."""
    from backend.data_sources import simulated_basin_saturation
    from backend.hazards import heat_index_c
    from backend.zones import ZONES_BY_ID
    from scripts import first_models

    table = hours.copy()
    table["surge_exposure"] = table["zone"].map(lambda zone: ZONES_BY_ID[zone].surge_exposure)
    table["basin_saturation"] = [
        simulated_basin_saturation(ZONES_BY_ID[zone], soil, rain)
        for zone, soil, rain in zip(
            table["zone"], table["soil_moisture"], table["rain_72h_mm"], strict=True
        )
    ]
    table["temperature_c"] = table["temperature_max_24h_c"]
    table["heat_index_c"] = [
        heat_index_c(temperature, humidity)
        for temperature, humidity in zip(table["temperature_c"], table["humidity_pct"], strict=True)
    ]
    table["cape_jkg"] = np.nan
    bundle = first_models.get_bundle()
    for hazard in INPUTS:
        features = table[bundle["features"][hazard]]
        hours[f"first_{hazard}"] = bundle["models"][hazard].predict_proba(features)[:, 1]
    return hours


def compact_json(document: dict[str, Any]) -> str:
    """Indent the file but keep each list of numbers on one line."""
    text = json.dumps(document, indent=1)
    return re.sub(r"\[\s+([^\[\]{}]+?)\s+\]", lambda m: "[" + re.sub(r"\s+", " ", m[1]) + "]", text)


def main() -> None:
    hours_path = hazard_data.CACHE / "training_hours.pkl"
    if hours_path.exists():
        hours = pd.read_pickle(hours_path)
    else:
        hours = add_first_model_scores(hourly_inputs(hazard_data.load_weather()))
        hours.to_pickle(hours_path)
    cases = load_events()
    first_day = hours["day"].min() + pd.Timedelta(days=2)
    for case in cases.values():
        case["events"] = case["events"][case["events"]["start"] >= first_day]
    workers = min(len(INPUTS), max(1, (os.cpu_count() or 2) // 2))
    with ProcessPoolExecutor(workers) as pool:
        waiting = [pool.submit(test_hazard, name, hours, case) for name, case in cases.items()]
        answers = [item.result() for item in waiting]
    document = {
        "trained_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "period": [hazard_data.FIRST_DAY, hazard_data.LAST_DAY],
        "hazards": {name: {**model, "test": test} for name, model, _, test in answers},
    }
    replay_document = {
        "left_out_year": REPLAY_YEAR,
        "hazards": {name: unseen for name, _, unseen, _ in answers},
    }
    config.HAZARD_MODELS_PATH.write_text(compact_json(document) + "\n", encoding="utf-8")
    config.REPLAY_MODELS_PATH.write_text(compact_json(replay_document) + "\n", encoding="utf-8")
    for name, model, _, test in answers:
        print(name, test["events"], "events;", dict(zip(model["inputs"], model.get("weights", []))))
        for method, values in test["methods"].items():
            print(f"   {method:12} AUC {values['auc']}", values["levels"])
        print("   ", test["caught_difference_95_percent_range"])


if __name__ == "__main__":
    main()
