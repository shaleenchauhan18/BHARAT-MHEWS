"""Download real records of hazards in India and the weather around them, 2014-2023.

| Hazard    | What counts as an event                          | Source                           |
|-----------|--------------------------------------------------|----------------------------------|
| Flood     | Recorded flood or heavy rain damage in a district | India Flood Inventory, IIT Delhi |
| Landslide | Recorded landslide in a district                 | India Flood Inventory, IIT Delhi |
| Cyclone   | Storm of 34 knots or more passing nearby         | NOAA IBTrACS                     |
| Heatwave  | Station maximum that meets the IMD definition    | NOAA Global Summary of the Day   |
| Wildfire  | Unusually many satellite fire detections         | NASA FIRMS, MODIS                |

Weather comes from the Open-Meteo archive. Files are kept in data-cache, which Git ignores.
"""

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import numpy as np
import pandas as pd

from backend import config
from backend.zones import ZONES, ZONES_BY_ID, Zone

CACHE = config.ROOT / "data-cache"
FIRST_DAY, LAST_DAY = "2014-01-01", "2023-12-31"
YEARS = range(2014, 2024)
WEATHER = [
    "temperature_2m",
    "relative_humidity_2m",
    "precipitation",
    "pressure_msl",
    "wind_speed_10m",
    "wind_gusts_10m",
    "soil_moisture_7_to_28cm",
    "vapour_pressure_deficit",
]
# The archive allows about 600 location-fortnights a minute, so requests are small and spaced out.
PERIODS = {"early": ("2014-01-01", "2017-12-31", 5), "late": ("2018-01-01", "2023-12-31", 3)}
PAUSE_SECONDS = 61
IST_OFFSET = pd.Timedelta(hours=5, minutes=30)
ATTEMPTS = 40
TRACKS_URL = (
    "https://www.ncei.noaa.gov/data/international-best-track-archive-for-climate-stewardship-"
    "ibtracs/v04r01/access/csv/ibtracs.NI.list.v04r01.csv"
)
FIRES_URL = "https://firms.modaps.eosdis.nasa.gov/data/country/modis/{year}/modis_{year}_India.csv"
INVENTORY_URL = (
    "https://zenodo.org/api/records/16994648/files/India_Flood_Inventory_v3.csv/content"
)


STATIONS = {
    "guwahati": "42410", "imphal": "42623", "gangtok": "42299", "dehradun": "42111",
    "srinagar": "42027", "shimla": "42083", "delhi": "42182", "jaipur": "42348",
    "ahmedabad": "42647", "bhuj": "42634", "patna": "42492", "varanasi": "42479",
    "kolkata": "42809", "puri": "43053", "visakhapatnam": "43149", "chennai": "43279",
    "mumbai": "43003", "nagpur": "42867", "bengaluru": "43295", "kochi": "43353",
    "nicobar": "43367",
}  # fmt: skip
STATION_URL = (
    "https://www.ncei.noaa.gov/data/global-summary-of-the-day/access/{year}/{station}099999.csv"
)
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
}  # fmt: skip
GALE_KNOTS = 34
CYCLONE_RADIUS_KM = 200
CYCLONE_WATCH_KM = 500
FIRE_RADIUS_KM = 50
FIRE_CONFIDENCE = 50
FIRES_A_DAY = 5
HILL_STATION_M = 600
HEATWAVE_DEPARTURE_C = 4.5
HEATWAVE_MAXIMUM_C = 45.0
EXACT_RECORD_DAYS = 3
EPISODE_GAP_DAYS = 2


def create_client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(120, connect=15), follow_redirects=True)


def save_file(client: httpx.Client, url: str, name: str) -> None:
    path = CACHE / name
    if path.exists():
        return
    for attempt in range(4):
        try:
            content = client.get(url).raise_for_status().content
            path.write_bytes(content)
            return
        except httpx.HTTPError as error:
            if attempt == 3:
                raise
            print(f"{name}: {type(error).__name__}, trying again", flush=True)
            time.sleep(3)


def save_records(client: httpx.Client) -> None:
    files = {
        "india_flood_inventory.csv": INVENTORY_URL,
        "cyclone_tracks.csv": TRACKS_URL,
        **{f"fires_{year}.csv": FIRES_URL.format(year=year) for year in YEARS},
        **{
            f"station_{zone}_{year}.csv": STATION_URL.format(year=year, station=station)
            for zone, station in STATIONS.items()
            for year in YEARS
            # These stations have no file for 2014.
            if not (year == 2014 and zone in ("gangtok", "puri", "shimla", "visakhapatnam"))
        },
    }
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda item: save_file(client, item[1], item[0]), files.items()))


def request_weather(client: httpx.Client, parameters: dict[str, Any]) -> list[dict[str, Any]]:
    for _ in range(ATTEMPTS):
        try:
            response = client.get(config.ARCHIVE_URL, params=parameters)
            if response.status_code == 429:
                reason = response.json().get("reason", "")
                print(f"The archive asked us to slow down: {reason}", flush=True)
                time.sleep(PAUSE_SECONDS * (5 if "ourly" in reason else 1))
                if "aily" in reason:
                    raise SystemExit("The daily limit is used up. Run this again tomorrow.")
                continue
            return json.loads(response.raise_for_status().content)
        except httpx.HTTPError as error:
            print(f"Weather: {type(error).__name__}, trying again", flush=True)
            time.sleep(PAUSE_SECONDS)
    raise SystemExit("The weather archive did not answer.")


def save_weather(client: httpx.Client) -> None:
    for period, (start, end, batch_size) in PERIODS.items():
        waiting = [z for z in ZONES if not (CACHE / f"weather_{period}_{z.id}.csv.gz").exists()]
        for first in range(0, len(waiting), batch_size):
            batch = waiting[first : first + batch_size]
            began = time.monotonic()
            answers = request_weather(
                client,
                {
                    "latitude": ",".join(str(zone.lat) for zone in batch),
                    "longitude": ",".join(str(zone.lon) for zone in batch),
                    "hourly": ",".join(WEATHER),
                    "start_date": start,
                    "end_date": end,
                    "timezone": "Asia/Kolkata",
                    "wind_speed_unit": "kmh",
                },
            )
            for zone, answer in zip(batch, answers, strict=True):
                table = pd.DataFrame(answer["hourly"])
                table.to_csv(CACHE / f"weather_{period}_{zone.id}.csv.gz", index=False)
            print(f"Weather, {period} years: {first + len(batch)}/{len(waiting)}", flush=True)
            time.sleep(max(0, PAUSE_SECONDS - (time.monotonic() - began)))


def load_weather() -> dict[str, pd.DataFrame]:
    result = {}
    for zone in ZONES:
        parts = [
            pd.read_csv(CACHE / f"weather_{period}_{zone.id}.csv.gz", parse_dates=["time"])
            for period in PERIODS
        ]
        result[zone.id] = pd.concat(parts, ignore_index=True)
    return result


def distance_km(table: pd.DataFrame, zone: Zone, lat: str, lon: str) -> pd.Series:
    north = np.radians(table[lat] - zone.lat)
    east = np.radians(table[lon] - zone.lon) * np.cos(np.radians(zone.lat))
    return 6371 * np.hypot(north, east)


def day_events(days: dict[str, pd.DatetimeIndex]) -> pd.DataFrame:
    rows = [(zone, day, day) for zone, index in days.items() for day in index]
    return pd.DataFrame(rows, columns=["zone", "start", "end"])


def district_records() -> pd.DataFrame:
    """Read every record that names a district of one of the places."""
    table = pd.read_csv(CACHE / "india_flood_inventory.csv")
    dates = {"format": "%d-%m-%Y %H:%M", "errors": "coerce"}
    rows = []
    for districts, state, cause, start, end in zip(
        table["Districts"].fillna("").str.lower(),
        table["State"].fillna("").str.lower(),
        table["Main Cause"].fillna("").str.lower(),
        pd.to_datetime(table["Start Date"], **dates),
        pd.to_datetime(table["End Date"], **dates),
        strict=True,
    ):
        names = {name.strip() for name in re.split(r"[,;/&]| and ", districts)}
        landslide = bool(re.search(r"land ?sl|mudsl", cause))
        flood = bool(re.search(r"rain|flood|cloud", cause)) or not landslide
        for zone, accepted in DISTRICTS.items():
            found = bool(names & accepted)
            if zone == "gangtok":
                found = found and "sikkim" in state
            if zone == "delhi":
                found = found or "delhi" in state
            if found and pd.notna(start) and pd.notna(end) and end >= start:
                rows.append((zone, start, end, flood, landslide))
    columns = ["zone", "start", "end", "flood", "landslide"]
    records = pd.DataFrame(rows, columns=columns).drop_duplicates()
    first, last = pd.Timestamp(FIRST_DAY), pd.Timestamp(LAST_DAY)
    return records[(records["end"] >= first) & (records["start"] <= last)]


def join_records(records: pd.DataFrame) -> pd.DataFrame:
    """Join records of one place that touch or nearly touch, so one event counts once.

    Records of three days or more are left out, because their dates are too vague to test.
    """
    exact = records[(records["end"] - records["start"]).dt.days < EXACT_RECORD_DAYS]
    rows: list[list[Any]] = []
    for zone, start, end in (
        exact[["zone", "start", "end"]].sort_values(["zone", "start"]).itertuples(index=False)
    ):
        if rows and rows[-1][0] == zone and (start - rows[-1][2]).days <= EPISODE_GAP_DAYS:
            rows[-1][2] = max(rows[-1][2], end)
        else:
            rows.append([zone, start, end])
    return pd.DataFrame(rows, columns=["zone", "start", "end"])


def cyclone_days() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return days with a storm within 200 km, and days with one within 500 km."""
    table = pd.read_csv(CACHE / "cyclone_tracks.csv", skiprows=[1], low_memory=False)
    for name in ("LAT", "LON", "USA_WIND", "NEWDELHI_WIND"):
        table[name] = pd.to_numeric(table[name], errors="coerce")
    table["day"] = (pd.to_datetime(table["ISO_TIME"]) + IST_OFFSET).dt.normalize()
    table["wind"] = table[["USA_WIND", "NEWDELHI_WIND"]].max(axis=1)
    strong = table[
        table["day"].between(FIRST_DAY, LAST_DAY) & (table["wind"] >= GALE_KNOTS)
    ]
    near, around = {}, {}
    for zone in ZONES:
        distance = distance_km(strong, zone, "LAT", "LON")
        near[zone.id] = pd.DatetimeIndex(strong["day"][distance <= CYCLONE_RADIUS_KM].unique())
        around[zone.id] = pd.DatetimeIndex(strong["day"][distance <= CYCLONE_WATCH_KM].unique())
    return day_events(near), day_events(around)


def station_maximums() -> pd.DataFrame:
    parts = []
    for zone in STATIONS:
        for path in sorted(CACHE.glob(f"station_{zone}_*.csv")):
            table = pd.read_csv(path, usecols=["DATE", "MAX", "ELEVATION"], parse_dates=["DATE"])
            table["zone"] = zone
            parts.append(table[table["MAX"] < 200])
    result = pd.concat(parts, ignore_index=True)
    result["maximum"] = (result["MAX"] - 32) * 5 / 9
    return result


def heatwave_days() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Apply the India Meteorological Department definition to station maximums.

    A day counts if the maximum is at least 40 C on the plains, 37 C on the coast or 30 C in the
    hills, and 4.5 C or more above normal. A maximum of 45 C or more always counts on the plains.
    """
    hot, measured = {}, {}
    for zone_id, table in station_maximums().groupby("zone"):
        zone = ZONES_BY_ID[zone_id]
        series = table.set_index("DATE")["maximum"]
        by_day = series.groupby(series.index.dayofyear).mean().reindex(range(1, 367)).interpolate()
        around = pd.concat([by_day, by_day, by_day])
        normal = around.rolling(31, center=True).mean().iloc[366:732]
        normal.index = range(1, 367)
        departure = series - normal.reindex(series.index.dayofyear).to_numpy()
        hill = zone.elevation_m >= HILL_STATION_M and zone.id != "bengaluru"
        base = 30 if hill else 37 if zone.is_coastal else 40
        is_hot = (series >= base) & (departure >= HEATWAVE_DEPARTURE_C)
        if not hill:
            is_hot |= series >= HEATWAVE_MAXIMUM_C
        hot[zone_id] = series.index[is_hot]
        measured[zone_id] = series.index
    return day_events(hot), day_events(measured)


def fire_days() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return days with at least five vegetation fires within 50 km, and days with any."""
    parts = []
    for year in YEARS:
        table = pd.read_csv(CACHE / f"fires_{year}.csv", parse_dates=["acq_date"])
        parts.append(table[(table["type"] == 0) & (table["confidence"] >= FIRE_CONFIDENCE)])
    fires = pd.concat(parts, ignore_index=True)
    many, some = {}, {}
    for zone in ZONES:
        near = fires[distance_km(fires, zone, "latitude", "longitude") <= FIRE_RADIUS_KM]
        counts = near.groupby("acq_date").size()
        many[zone.id] = counts.index[counts >= FIRES_A_DAY]
        some[zone.id] = counts.index
    return day_events(many), day_events(some)


def main() -> None:
    CACHE.mkdir(exist_ok=True)
    with create_client() as client:
        if "--weather" not in sys.argv:
            save_records(client)
        save_weather(client)


if __name__ == "__main__":
    main()
