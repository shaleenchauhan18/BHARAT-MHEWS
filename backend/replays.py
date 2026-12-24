import json
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from typing import Any

from backend import alerts, config, services
from backend.data_sources import IST, Feed
from backend.schemas import (
    HazardFilter,
    Provenance,
    Replay,
    ReplayFrame,
    ReplayScenario,
    ZoneFeed,
)
from backend.zones import ZONES_BY_ID

REPLAY_HOURS = 24
SCENARIOS = {
    scenario.id: scenario
    for scenario in (
        ReplayScenario(
            id="cyclone-fani-2019",
            title="Cyclone Fani, Odisha 2019",
            summary="Landfall near Puri on the morning of 3 May 2019.",
            hazard="cyclone",
            lead_zone_id="puri",
            zone_ids=["puri", "visakhapatnam", "kolkata"],
            end_time=datetime(2019, 5, 3, 9, 30, tzinfo=IST),
        ),
        ReplayScenario(
            id="uttarakhand-monsoon-2013",
            title="Uttarakhand floods and landslides 2013",
            summary="Extreme early monsoon rain during the Kedarnath disaster, 16–17 June 2013.",
            hazard="flood",
            lead_zone_id="dehradun",
            zone_ids=["dehradun", "joshimath", "shimla"],
            end_time=datetime(2013, 6, 17, 10, 30, tzinfo=IST),
        ),
        ReplayScenario(
            id="north-india-heatwave-2024",
            title="North India heatwave 2024",
            summary="Severe heat across the northern plains in late May 2024.",
            hazard="heatwave",
            lead_zone_id="varanasi",
            zone_ids=["varanasi", "delhi", "jaipur", "patna"],
            end_time=datetime(2024, 5, 24, 14, 30, tzinfo=IST),
        ),
    )
}
LIMITS = [
    "Weather comes from a modelled archive, not station readings.",
    "Scores are not adjusted, so some zones start above Green or dip overnight.",
    "The archive has no storm energy (CAPE), so the heatwave model uses its training median.",
    "Temperatures are compared with 2021–2025 normals, not the normals of that time.",
    "Earthquake scores show only the seismic-zone baseline.",
    "The models are trained on synthetic data. This replay is not proof of forecasting skill.",
]


@lru_cache(maxsize=1)
def load_archive() -> dict[str, dict[str, Any]]:
    return json.loads(config.REPLAYS_PATH.read_text(encoding="utf-8"))["replays"]


@lru_cache(maxsize=len(SCENARIOS))
def build_replay(replay_id: str) -> Replay:
    scenario = SCENARIOS[replay_id]
    weather = Feed(load_archive()[replay_id], Provenance.historical_archive, None)
    earthquakes = Feed([], Provenance.static_reference, None)
    offsets = range(-REPLAY_HOURS, 1)
    moments = [(scenario.end_time + timedelta(hours=offset)).astimezone(UTC) for offset in offsets]
    assessed = services.assess_moments(
        weather,
        earthquakes,
        [moment.timestamp() for moment in moments],
        HazardFilter.all,
        tuple(ZONES_BY_ID[zone_id] for zone_id in scenario.zone_ids),
    )
    feeds = {
        "weather": services.feed_state(weather),
        "earthquakes": services.feed_state(earthquakes),
    }
    frames = [
        ReplayFrame(
            offset_hours=offset,
            time=moment,
            feed=ZoneFeed(
                generated_at=moment,
                hazard=HazardFilter.all,
                summary=services.summarise(zones),
                feeds=feeds,
                zones=zones,
                alerts=alerts.build_alerts(zones, HazardFilter.all, moment, exercise=True),
                disclaimer=config.DISCLAIMER,
            ),
        )
        for offset, moment, zones in zip(offsets, moments, assessed, strict=True)
    ]
    return Replay(**scenario.model_dump(), frames=frames, limits=LIMITS)
