"""Test the first flood model, trained on synthetic data, against recorded floods in India, 2018-2023.

Flood records: India Flood Inventory (IIT Delhi), CC BY-NC 4.0, doi:10.5281/zenodo.4742142.
Weather: Open-Meteo archive, the same provider the app uses.
The rules below were fixed before any score was calculated.
"""

import json
import re
import time
from typing import Any

import httpx
import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from backend import config, ml_model
from backend.data_sources import simulated_basin_saturation
from backend.zones import ZONES, ZONES_BY_ID

INVENTORY_URL = (
    "https://zenodo.org/api/records/16994648/files/India_Flood_Inventory_v3.csv/content"
)
CACHE = config.ROOT / "data-cache"
FIRST_DAY, LAST_DAY = "2018-01-01", "2023-12-31"
BATCH_SIZE = 3
PAUSE_SECONDS = 61
ATTEMPTS = 5
HOURS_BETWEEN_SCORES = 3
EXACT_EVENT_DAYS = 3
EPISODE_GAP_DAYS = 2
QUIET_MARGIN_DAYS = 3
LEVELS = {"watch": 30, "alert": 50, "action": 75}
HEAVY_RAIN_MM = {"heavy": 64.5, "very_heavy": 115.6}
BOOTSTRAPS = 500
DISTRICTS = {
    "guwahati": {
        "kamrup", "kamrup metro", "kamrup metropolitan", "kamrup rural", "kamrup (m)", "guwahati",
    },
    "imphal": {"imphal", "imphal east", "imphal west"},
    "gangtok": {"gangtok", "east sikkim", "east district", "east"},
    "dehradun": {"dehradun", "dehra dun"},
    "joshimath": {"chamoli"},
    "srinagar": {"srinagar"},
    "shimla": {"shimla", "simla"},
    "delhi": {"delhi", "new delhi", "new new delhi"},
    "jaipur": {"jaipur"},
    "ahmedabad": {"ahmedabad", "ahmadabad"},
    "bhuj": {"kachchh", "kutch", "kachh", "bhuj"},
    "patna": {"patna"},
    "varanasi": {"varanasi"},
    "kolkata": {"kolkata", "calcutta"},
    "puri": {"puri"},
    "visakhapatnam": {"visakhapatnam", "vishakhapatnam", "vizag"},
    "chennai": {"chennai", "madras"},
    "mumbai": {"mumbai", "mumbai city", "mumbai suburban", "greater mumbai", "mumbai (colaba)"},
    "nagpur": {"nagpur"},
    "bengaluru": {
        "bengaluru", "bangalore", "bengaluru urban", "bangalore urban", "bagalkotee bengaluru urban",
    },
    "kochi": {"ernakulam", "kochi", "cochin", "ernakulam kannur"},
    "wayanad": {"wayanad", "wynad"},
    "idukki": {"idukki"},
    "nicobar": {"nicobar", "nicobars", "car nicobar"},
}


def download(client: httpx.Client, url: str, parameters: dict[str, Any] | None = None) -> bytes:
    for attempt in range(ATTEMPTS):
        try:
            return client.get(url, params=parameters).raise_for_status().content
        except httpx.HTTPError as error:
            print(f"Attempt {attempt + 1} failed: {type(error).__name__}", flush=True)
            if attempt == ATTEMPTS - 1:
                raise
            time.sleep(PAUSE_SECONDS)
    raise RuntimeError("No download attempts were configured")


def load_records(client: httpx.Client) -> pd.DataFrame:
    path = CACHE / "india_flood_inventory.csv"
    if not path.exists():
        path.write_bytes(download(client, INVENTORY_URL))
    table = pd.read_csv(path)
    dates = {"format": "%d-%m-%Y %H:%M", "errors": "coerce"}
    rows = []
    for districts, state, start, end in zip(
        table["Districts"].fillna("").str.lower(),
        table["State"].fillna("").str.lower(),
        pd.to_datetime(table["Start Date"], **dates),
        pd.to_datetime(table["End Date"], **dates),
        strict=True,
    ):
        names = {name.strip() for name in re.split(r"[,;/&]| and ", districts)}
        for zone, accepted in DISTRICTS.items():
            found = bool(names & accepted)
            if zone == "gangtok":
                found = found and "sikkim" in state
            if zone == "delhi":
                found = found or "delhi" in state
            if found and pd.notna(start) and pd.notna(end) and end >= start:
                rows.append((zone, start, end))
    return pd.DataFrame(rows, columns=["zone", "start", "end"]).drop_duplicates()


def load_weather(client: httpx.Client) -> dict[str, pd.DataFrame]:
    result = {}
    missing = [zone for zone in ZONES if not (CACHE / f"flood_{zone.id}.csv").exists()]
    for start in range(0, len(missing), BATCH_SIZE):
        if start:
            time.sleep(PAUSE_SECONDS)
        batch = missing[start : start + BATCH_SIZE]
        content = download(
            client,
            config.ARCHIVE_URL,
            {
                "latitude": ",".join(str(zone.lat) for zone in batch),
                "longitude": ",".join(str(zone.lon) for zone in batch),
                "hourly": "precipitation,soil_moisture_7_to_28cm",
                "start_date": FIRST_DAY,
                "end_date": LAST_DAY,
                "timezone": "Asia/Kolkata",
            },
        )
        for zone, item in zip(batch, json.loads(content), strict=True):
            pd.DataFrame(item["hourly"]).to_csv(CACHE / f"flood_{zone.id}.csv", index=False)
        print(f"Weather: {start + len(batch)}/{len(missing)} places", flush=True)
    for zone in ZONES:
        frame = pd.read_csv(CACHE / f"flood_{zone.id}.csv", parse_dates=["time"])
        result[zone.id] = frame.set_index("time")
    return result


def hourly_features(weather: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Build the app's four flood inputs for every place, every three hours."""
    parts = []
    for zone in ZONES:
        frame = weather[zone.id]
        rain = frame["precipitation"]
        table = pd.DataFrame(
            {
                "rain_24h_mm": rain.rolling(24, min_periods=24).sum(),
                "rain_72h_mm": rain.rolling(72, min_periods=72).sum(),
                "soil": frame["soil_moisture_7_to_28cm"],
            }
        ).iloc[::HOURS_BETWEEN_SCORES].dropna()
        table["basin_saturation"] = [
            simulated_basin_saturation(zone, soil, total)
            for soil, total in zip(table["soil"], table["rain_72h_mm"], strict=True)
        ]
        table["drainage_proximity"] = zone.drainage_proximity
        table["zone"] = zone.id
        parts.append(table)
    hours = pd.concat(parts)
    hours["day"] = hours.index.normalize()
    return hours


def daily_scores(weather: dict[str, pd.DataFrame]) -> pd.DataFrame:
    hours = hourly_features(weather)
    bundle = ml_model.get_bundle()
    features = hours[bundle["features"]["flood"]]
    hours["score"] = bundle["models"]["flood"].predict_proba(features)[:, 1] * 100
    return hours.groupby(["zone", "day"])[["score", "rain_24h_mm", "rain_72h_mm"]].max()


def episodes(records: pd.DataFrame) -> pd.DataFrame:
    """Join records of one place that touch or nearly touch, so one flood counts once."""
    exact = records[(records["end"] - records["start"]).dt.days < EXACT_EVENT_DAYS]
    rows: list[list[Any]] = []
    for zone, start, end in exact.sort_values(["zone", "start"]).itertuples(index=False):
        if rows and rows[-1][0] == zone and (start - rows[-1][2]).days <= EPISODE_GAP_DAYS:
            rows[-1][2] = max(rows[-1][2], end)
        else:
            rows.append([zone, start, end])
    return pd.DataFrame(rows, columns=["zone", "start", "end"])


def label_days(days: pd.DataFrame, records: pd.DataFrame) -> pd.Series:
    """Mark days as near a record or quiet. Long, vague records are never counted as quiet."""
    quiet = pd.Series(True, index=days.index)
    margin = pd.Timedelta(days=QUIET_MARGIN_DAYS)
    for zone, start, end in records.itertuples(index=False):
        near = pd.date_range(start - margin, end + margin)
        quiet[quiet.index.isin([(zone, day) for day in near])] = False
    return quiet


def flood_peaks(days: pd.DataFrame, floods: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for zone, start, end in floods.itertuples(index=False):
        window = days.loc[zone].loc[start - pd.Timedelta(days=1) : end]
        if len(window):
            rows.append({"zone": zone, "start": start, **window.max().to_dict()})
    return pd.DataFrame(rows)


def two_day_peaks(days: pd.DataFrame) -> pd.DataFrame:
    """Give every day the highest value of that day and the day before.

    A one-day flood is judged on the same two days, so floods get no extra chance to score high.
    """
    return days.groupby(level="zone", group_keys=False).apply(
        lambda group: group.rolling(2, min_periods=1).max()
    )


def alarm_runs(flagged: pd.Series) -> int:
    """Count separate runs of flagged days."""
    return sum(
        int((group & ~group.shift(1, fill_value=False)).sum())
        for _, group in flagged.groupby(level="zone")
    )


def auc(peaks: pd.DataFrame, quiet: pd.DataFrame, column: str) -> float:
    truth = np.r_[np.ones(len(peaks)), np.zeros(len(quiet))]
    return float(roc_auc_score(truth, np.r_[peaks[column], quiet[column]]))


def monsoon(table: pd.DataFrame, days: pd.Series | pd.DatetimeIndex) -> pd.DataFrame:
    return table[np.isin(pd.DatetimeIndex(days).month, (6, 7, 8, 9))]


def main() -> None:
    CACHE.mkdir(exist_ok=True)
    with httpx.Client(timeout=httpx.Timeout(120, connect=10), follow_redirects=True) as client:
        records = load_records(client)
        weather = load_weather(client)
    days = daily_scores(weather)
    first, last = pd.Timestamp(FIRST_DAY), pd.Timestamp(LAST_DAY)
    records = records[(records["end"] >= first) & (records["start"] <= last)]
    floods = episodes(records)
    floods = floods[floods["start"] >= first + pd.Timedelta(days=4)]
    peaks = flood_peaks(days, floods)
    is_quiet = label_days(days, records)
    quiet = two_day_peaks(days)[is_quiet]
    quiet_single_days = days[is_quiet]
    place_years = len(quiet) / 365.25

    def level_row(column: str, threshold: float) -> dict[str, float]:
        flagged = quiet_single_days[column] >= threshold
        return {
            "floods_caught": int((peaks[column] >= threshold).sum()),
            "caught_share": round(float((peaks[column] >= threshold).mean()), 3),
            "quiet_days_flagged_share": round(float(flagged.mean()), 4),
            "false_alarms_per_place_per_year": round(alarm_runs(flagged) / place_years, 2),
        }

    names = {"score": "model", "rain_24h_mm": "rain_24h", "rain_72h_mm": "rain_72h"}
    areas = {name: auc(peaks, quiet, column) for column, name in names.items()}
    # Two checks that the result is real: only monsoon months, and flood dates moved by two weeks.
    monsoon_peaks = monsoon(peaks, peaks["start"])
    monsoon_quiet = monsoon(quiet, quiet.index.get_level_values("day"))
    offset = pd.Timedelta(days=14)
    moved = floods.assign(start=floods["start"] + offset, end=floods["end"] + offset)
    moved_peaks = flood_peaks(days, moved[moved["end"] <= last])
    rng = np.random.default_rng(config.RANDOM_SEED)
    zones = peaks["zone"].unique()
    by_zone = {zone: (peaks[peaks["zone"] == zone], quiet.loc[zone]) for zone in zones}
    samples: dict[str, list[float]] = {name: [] for name in [*areas, "model_minus_rain_24h"]}
    for _ in range(BOOTSTRAPS):
        chosen = [by_zone[zone] for zone in rng.choice(zones, len(zones))]
        some_peaks = pd.concat([item[0] for item in chosen])
        some_quiet = pd.concat([item[1] for item in chosen])
        for column, name in names.items():
            samples[name].append(auc(some_peaks, some_quiet, column))
        samples["model_minus_rain_24h"].append(samples["model"][-1] - samples["rain_24h"][-1])
    per_zone = {
        zone: {
            "name": ZONES_BY_ID[zone].name,
            "floods": len(own),
            "caught_at_watch": int((own["score"] >= LEVELS["watch"]).sum()),
            "quiet_days_flagged_share": round(float((calm["score"] >= LEVELS["watch"]).mean()), 4),
        }
        for zone, (own, calm) in sorted(by_zone.items())
    }
    result = {
        "period": [FIRST_DAY, LAST_DAY],
        "floods": len(peaks),
        "places_with_floods": len(zones),
        "quiet_days": len(quiet),
        "model_levels": {name: level_row("score", value) for name, value in LEVELS.items()},
        "rain_levels": {
            name: level_row("rain_24h_mm", value) for name, value in HEAVY_RAIN_MM.items()
        },
        "auc": {name: round(value, 3) for name, value in areas.items()},
        "auc_95_percent_range": {
            name: [round(float(value), 3) for value in np.percentile(values, [2.5, 97.5])]
            for name, values in samples.items()
        },
        "auc_monsoon_only": {
            name: round(auc(monsoon_peaks, monsoon_quiet, column), 3)
            for column, name in names.items()
        },
        "auc_with_dates_moved_two_weeks": round(auc(moved_peaks, quiet, "score"), 3),
        "median_rain_24h_on_flood_days_mm": round(float(peaks["rain_24h_mm"].median()), 1),
        "places": per_zone,
    }
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
