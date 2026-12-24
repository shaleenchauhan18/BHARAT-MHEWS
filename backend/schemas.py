from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Hazard(StrEnum):
    flood = "flood"
    cyclone = "cyclone"
    landslide = "landslide"
    heatwave = "heatwave"
    earthquake = "earthquake"
    wildfire = "wildfire"


class HazardFilter(StrEnum):
    all = "all"
    flood = "flood"
    cyclone = "cyclone"
    landslide = "landslide"
    heatwave = "heatwave"
    earthquake = "earthquake"
    wildfire = "wildfire"


class Tier(StrEnum):
    green = "green"
    yellow = "yellow"
    orange = "orange"
    red = "red"


class Provenance(StrEnum):
    live_api = "live_api"
    cached_api = "cached_api"
    static_reference = "static_reference"
    simulated_sensor = "simulated_sensor"
    sample_fallback = "sample_fallback"
    scenario_override = "scenario_override"
    historical_archive = "historical_archive"


class Severity(StrEnum):
    minor = "minor"
    moderate = "moderate"
    severe = "severe"
    extreme = "extreme"


class AlertStage(StrEnum):
    watch = "watch"
    alert = "alert"
    action = "action"


class Verification(StrEnum):
    unverified = "unverified"
    confirmed = "confirmed_by_field_report"


class InputValue(BaseModel):
    label: str
    value: float | str
    unit: str
    source: Provenance


class LocalRain(BaseModel):
    """Rain measured on the ground, and the scores it would give."""

    official: bool
    rain_mm: float
    readings: int
    latest_at: datetime
    model_rain_mm: float | None
    scores: dict[Hazard, float]


class ZoneRisk(BaseModel):
    id: str
    name: str
    state: str
    region: str
    lat: float
    lon: float
    seismic_zone: str
    scores: dict[Hazard, float]
    composite: float
    dominant_hazard: Hazard
    display_score: float
    tier: Tier
    tier_label: str
    advisory: str | None = None
    inputs: dict[str, InputValue]
    data_sources: dict[str, Provenance]
    local_rain: LocalRain | None = None


class FeedSummary(BaseModel):
    zone_count: int
    average_score: float
    highest_zone_id: str
    tier_counts: dict[Tier, int]
    dominant_hazard_counts: dict[Hazard, int]


class FeedState(BaseModel):
    status: Provenance
    fetched_at: datetime | None
    age_seconds: int | None


class CapFields(BaseModel):
    identifier: str
    sent: datetime
    expires: datetime
    status: str
    msg_type: str = "Alert"
    category: str
    event: str
    urgency: str
    severity: str
    certainty: str
    area_desc: str
    headline: str


class Alert(BaseModel):
    zone_id: str
    zone_name: str
    hazard: Hazard
    stage: AlertStage
    tier: Tier
    score: float
    source: str
    verification: Verification
    confirmed_at: datetime | None
    citizen_reports: int
    first_shown_at: datetime | None = None
    seen_at: datetime | None = None
    cap: CapFields
    advice: dict[str, str]
    sms: dict[str, str]


class ZoneFeed(BaseModel):
    generated_at: datetime
    hazard: HazardFilter
    simulated: bool = False
    summary: FeedSummary
    feeds: dict[str, FeedState]
    zones: list[ZoneRisk]
    alerts: list[Alert] = []
    disclaimer: str


class SimulationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hazard: HazardFilter = HazardFilter.all
    zone_ids: list[str] | None = Field(default=None, min_length=1, max_length=24)
    rainfall_24h_mm: float | None = Field(default=None, ge=0, le=1000)
    temperature_c: float | None = Field(default=None, ge=-30, le=55)
    wind_speed_kmh: float | None = Field(default=None, ge=0, le=350)
    soil_moisture: float | None = Field(default=None, ge=0, le=0.6)
    seismic_magnitude: float | None = Field(default=None, ge=3, le=9.5)

    @model_validator(mode="after")
    def require_override(self) -> "SimulationRequest":
        values = (
            self.rainfall_24h_mm,
            self.temperature_c,
            self.wind_speed_kmh,
            self.soil_moisture,
            self.seismic_magnitude,
        )
        if all(value is None for value in values):
            raise ValueError("Provide at least one scenario value")
        return self


class SimulatedZoneRisk(ZoneRisk):
    affected: bool
    baseline_composite: float
    delta: float


class SimulationFeed(ZoneFeed):
    zones: list[SimulatedZoneRisk]
    assumptions: list[str]


class EarthquakeEvent(BaseModel):
    id: str
    magnitude: float
    depth_km: float
    place: str
    time: datetime
    lat: float
    lon: float
    url: str
    tsunami_flag: bool
    nearest_zone_id: str
    nearest_zone_km: float


class EarthquakeFeed(BaseModel):
    source_status: Provenance
    fetched_at: datetime | None
    count: int
    events: list[EarthquakeEvent]
    note: str


class ForecastPoint(BaseModel):
    time: datetime
    scores: dict[Hazard, float]
    composite: float
    tier: Tier


class ZoneForecast(BaseModel):
    zone_id: str
    zone_name: str
    source_status: Provenance
    points: list[ForecastPoint]
    note: str


class Report(BaseModel):
    id: int
    hazard: Hazard
    description: str
    lat: float
    lon: float
    has_photo: bool
    status: str
    zone_id: str
    severity: Severity
    reporter_role: str
    observed_at: datetime
    created_at: datetime


class ReportList(BaseModel):
    count: int
    reports: list[Report]


class ReplayScenario(BaseModel):
    id: str
    title: str
    summary: str
    hazard: Hazard
    lead_zone_id: str
    zone_ids: list[str]
    end_time: datetime


class ReplayList(BaseModel):
    replays: list[ReplayScenario]


class ReplayFrame(BaseModel):
    offset_hours: int
    time: datetime
    feed: ZoneFeed


class Replay(ReplayScenario):
    frames: list[ReplayFrame]
    limits: list[str]


class HeatLevel(StrEnum):
    fine = "fine"
    breaks = "breaks"
    avoid = "avoid"
    unknown = "unknown"


class LightningLevel(StrEnum):
    unlikely = "unlikely"
    possible = "possible"
    likely = "likely"
    unknown = "unknown"


class OutdoorHour(BaseModel):
    time: datetime
    wbgt_c: float | None
    heat: HeatLevel
    lightning: LightningLevel


class OutdoorZone(BaseModel):
    zone_id: str
    zone_name: str
    state: str
    hours: list[OutdoorHour]


class OutdoorFeed(BaseModel):
    source_status: Provenance
    fetched_at: datetime | None
    zones: list[OutdoorZone]
    notes: list[str]


class RainReading(BaseModel):
    id: int
    zone_id: str
    rain_mm: float
    official: bool
    distance_km: float
    used: bool
    observed_at: datetime


class AlertSeen(BaseModel):
    zone_id: str
    hazard: Hazard
    seen_at: datetime
