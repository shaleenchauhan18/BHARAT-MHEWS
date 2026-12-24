import json
import time
from datetime import UTC, timedelta

import httpx

from backend import config
from backend.data_sources import WEATHER_VARIABLES
from backend.replays import SCENARIOS
from backend.schemas import ReplayScenario
from backend.zones import ZONES_BY_ID

HISTORY = timedelta(days=5)
ATTEMPTS = 4
ARCHIVE_NAMES = {"soil_moisture_9_to_27cm": "soil_moisture_7_to_28cm"}


def fetch(client: httpx.Client, scenario: ReplayScenario) -> dict[str, dict[str, list]]:
    zones = [ZONES_BY_ID[zone_id] for zone_id in scenario.zone_ids]
    end = scenario.end_time.astimezone(UTC)
    names = {name: ARCHIVE_NAMES.get(name, name) for name in WEATHER_VARIABLES}
    parameters = {
        "latitude": ",".join(str(zone.lat) for zone in zones),
        "longitude": ",".join(str(zone.lon) for zone in zones),
        "hourly": ",".join(names.values()),
        "start_date": f"{end - HISTORY:%Y-%m-%d}",
        "end_date": f"{end:%Y-%m-%d}",
        "timeformat": "unixtime",
        "timezone": "GMT",
        "wind_speed_unit": "kmh",
    }
    for attempt in range(ATTEMPTS):
        try:
            response = client.get(config.ARCHIVE_URL, params=parameters)
            response.raise_for_status()
            break
        except httpx.HTTPError as error:
            print(f"Attempt {attempt + 1} failed: {type(error).__name__}", flush=True)
            if attempt == ATTEMPTS - 1:
                raise
            time.sleep(2**attempt)
    return {
        zone.id: {
            "time": result["hourly"]["time"],
            **{name: result["hourly"][source] for name, source in names.items()},
        }
        for zone, result in zip(zones, response.json(), strict=True)
    }


def main() -> None:
    with httpx.Client(timeout=httpx.Timeout(20, connect=6)) as client:
        replays = {name: fetch(client, scenario) for name, scenario in SCENARIOS.items()}
    document = {
        "source": "Open-Meteo Historical Weather API, CC BY 4.0",
        "note": "Soil moisture is the archive's 7-28 cm layer. CAPE is not available.",
        "replays": replays,
    }
    config.REPLAYS_PATH.write_text(
        json.dumps(document, separators=(",", ":")) + "\n", encoding="utf-8"
    )
    print(f"Saved {config.REPLAYS_PATH}")


if __name__ == "__main__":
    main()
