"""Hour-by-hour heat and lightning levels for people who work outside."""

import math
from datetime import UTC, datetime

from backend.data_sources import FORECAST_HOURS, Feed, current_index
from backend.hazards import at
from backend.schemas import HeatLevel, LightningLevel, OutdoorFeed, OutdoorHour, OutdoorZone
from backend.zones import ZONES

THUNDERSTORM_CODES = {95, 96, 99}
STORM_CAPE_JKG = 1000.0
STORM_RAIN_MM = 0.5
LIGHT_WORK_WATTS = 180
HEAVY_WORK_WATTS = 415
NOTES = [
    "Heat uses an estimated wet-bulb globe temperature (WBGT), which combines heat, humidity, sun "
    "and wind. The formula is from Ono and Tonouchi (2014) and was fitted to Japanese cities.",
    "Heat limits come from the NIOSH 2016 formula for healthy workers who are used to the heat. "
    "New, older, pregnant or unwell workers need more care.",
    "Lightning is likely when the weather model forecasts a thunderstorm, and possible when there "
    "is rain with high storm energy. The second rule is this project's own and is untested.",
    "Storms are small and fast. Lightning can strike when the forecast shows none.",
]


def wbgt_c(
    temperature_c: float, humidity_pct: float, sunlight_wm2: float, wind_kmh: float
) -> float:
    """Ono and Tonouchi (2014), equation 3. Sunlight in kW/m2 and wind in m/s."""
    sun = sunlight_wm2 / 1000
    return (
        0.735 * temperature_c
        + 0.0374 * humidity_pct
        + 0.00292 * temperature_c * humidity_pct
        + 7.619 * sun
        - 4.557 * sun**2
        - 0.0572 * wind_kmh / 3.6
        - 4.064
    )


def heat_limit_c(work_watts: float) -> float:
    """NIOSH (2016) recommended exposure limit for acclimatised workers."""
    return 56.7 - 11.5 * math.log10(work_watts)


def heat_level(wbgt: float) -> HeatLevel:
    if math.isnan(wbgt):
        return HeatLevel.unknown
    if wbgt >= heat_limit_c(LIGHT_WORK_WATTS):
        return HeatLevel.avoid
    if wbgt >= heat_limit_c(HEAVY_WORK_WATTS):
        return HeatLevel.breaks
    return HeatLevel.fine


def lightning_level(code: float, cape: float, rain_mm: float) -> LightningLevel:
    if code in THUNDERSTORM_CODES:
        return LightningLevel.likely
    if cape >= STORM_CAPE_JKG and rain_mm >= STORM_RAIN_MM:
        return LightningLevel.possible
    if math.isnan(code) or math.isnan(cape) or math.isnan(rain_mm):
        return LightningLevel.unknown
    return LightningLevel.unlikely


def outdoor_hour(series: dict[str, list], index: int) -> OutdoorHour:
    wbgt = wbgt_c(
        at(series["temperature_2m"], index),
        at(series["relative_humidity_2m"], index),
        at(series["shortwave_radiation"], index),
        at(series["wind_speed_10m"], index),
    )
    return OutdoorHour(
        time=datetime.fromtimestamp(series["time"][index], UTC),
        wbgt_c=None if math.isnan(wbgt) else round(wbgt, 1),
        heat=heat_level(wbgt),
        lightning=lightning_level(
            at(series["weather_code"], index),
            at(series["cape"], index),
            at(series["precipitation"], index),
        ),
    )


def outdoor_feed(weather: Feed, now: float) -> OutdoorFeed:
    zones = []
    for zone in ZONES:
        series = weather.payload[zone.id]
        start = current_index(series["time"], now)
        zones.append(
            OutdoorZone(
                zone_id=zone.id,
                zone_name=zone.name,
                state=zone.state,
                hours=[outdoor_hour(series, start + offset) for offset in range(FORECAST_HOURS)],
            )
        )
    return OutdoorFeed(
        source_status=weather.status,
        fetched_at=weather.fetched_datetime,
        zones=zones,
        notes=NOTES,
    )
