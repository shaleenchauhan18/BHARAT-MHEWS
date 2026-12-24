import json
import time
from collections import defaultdict
from statistics import fmean

import httpx

from backend import config
from backend.zones import ZONES

FIRST_YEAR = 2021
LAST_YEAR = 2025
BATCH_SIZE = 4
PAUSE_SECONDS = 61
ATTEMPTS = 5


def monthly_means(times: list[str], values: list[float | None]) -> list[float]:
    groups: dict[int, list[float]] = defaultdict(list)
    for day, value in zip(times, values, strict=True):
        if value is not None:
            groups[int(day[5:7])].append(value)
    return [round(fmean(groups[month]), 1) for month in range(1, 13)]


def fetch_batch(client: httpx.Client, batch: tuple) -> list[dict]:
    parameters = {
        "latitude": ",".join(str(zone.lat) for zone in batch),
        "longitude": ",".join(str(zone.lon) for zone in batch),
        "start_date": f"{FIRST_YEAR}-01-01",
        "end_date": f"{LAST_YEAR}-12-31",
        "daily": "temperature_2m_max,temperature_2m_mean",
        "timezone": "Asia/Kolkata",
    }
    for attempt in range(ATTEMPTS):
        try:
            response = client.get(config.ARCHIVE_URL, params=parameters)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as error:
            print(f"Attempt {attempt + 1} failed: {type(error).__name__}", flush=True)
            if attempt == ATTEMPTS - 1:
                raise
            time.sleep(PAUSE_SECONDS)
    raise RuntimeError("No download attempts were configured")


def main() -> None:
    normals = {}
    with httpx.Client(timeout=120) as client:
        for start in range(0, len(ZONES), BATCH_SIZE):
            if start:
                time.sleep(PAUSE_SECONDS)
            batch = ZONES[start : start + BATCH_SIZE]
            for zone, result in zip(batch, fetch_batch(client, batch), strict=True):
                daily = result["daily"]
                normals[zone.id] = {
                    "max_c": monthly_means(daily["time"], daily["temperature_2m_max"]),
                    "mean_c": monthly_means(daily["time"], daily["temperature_2m_mean"]),
                }
            print(f"{len(normals)}/{len(ZONES)} zones", flush=True)
    document = {
        "source": "Open-Meteo Historical Weather API",
        "period": f"{FIRST_YEAR}-{LAST_YEAR}",
        "zones": normals,
    }
    config.NORMALS_PATH.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
