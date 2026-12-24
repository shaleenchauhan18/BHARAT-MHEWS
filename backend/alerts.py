import json
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any

from backend import config, database, hazards
from backend.schemas import (
    Alert,
    AlertStage,
    CapFields,
    HazardFilter,
    Verification,
    ZoneRisk,
)

STAGES = {"yellow": AlertStage.watch, "orange": AlertStage.alert, "red": AlertStage.action}
STAGE_RANK = {AlertStage.watch: 1, AlertStage.alert: 2, AlertStage.action: 3}
STAGE_ORDER = {AlertStage.action: 0, AlertStage.alert: 1, AlertStage.watch: 2}
CAP_CATEGORY = {"earthquake": "Geo", "landslide": "Geo", "wildfire": "Fire"}
CAP_URGENCY = {
    AlertStage.watch: "Future",
    AlertStage.alert: "Expected",
    AlertStage.action: "Immediate",
}
CAP_SEVERITY = {
    AlertStage.watch: "Moderate",
    AlertStage.alert: "Severe",
    AlertStage.action: "Extreme",
}


@lru_cache(maxsize=1)
def load_messages() -> dict[str, dict[str, Any]]:
    return json.loads(config.MESSAGES_PATH.read_text(encoding="utf-8"))


def advice_text(language: str, hazard: str, stage: str) -> str:
    words = load_messages()[language]
    return words["watch"] if stage == "watch" else words[stage][hazard]


def sms_text(language: str, zone_id: str, hazard: str, stage: str, confirmed: bool) -> str:
    words = load_messages()[language]
    return words["template"].format(
        zone=words["zones"][zone_id],
        hazard=words["hazards"][hazard],
        stage=words["stages"][stage],
        action=advice_text(language, hazard, stage),
        verification=words["confirmed" if confirmed else "unverified"],
    )


def matching_reports(zone: ZoneRisk, hazard: str, reports: list[Any]) -> list[Any]:
    return [
        report
        for report in reports
        if report["zone_id"] == zone.id
        and report["hazard"] == hazard
        and hazards.distance_km(zone.lat, zone.lon, report["lat"], report["lon"])
        <= config.CONFIRMATION_RADIUS_KM
    ]


def build_alert(
    zone: ZoneRisk, hazard: str, now: datetime, reports: list[Any], exercise: bool
) -> Alert | None:
    model_score = zone.scores[hazard]
    matches = matching_reports(zone, hazard, reports)
    confirmations = [report for report in matches if report["status"] == "confirmed"]
    confirmed_times = [datetime.fromisoformat(report["observed_at"]) for report in confirmations]
    gauge = zone.local_rain if zone.local_rain and zone.local_rain.official else None
    gauge_score = gauge.scores.get(hazard, 0.0) if gauge else 0.0
    minimum = config.ALERT_MINIMUM_SCORE
    score = max(model_score, gauge_score)
    if score < minimum and not confirmations:
        return None
    tier = hazards.tier_for(score) if score >= minimum else "yellow"
    if gauge and gauge_score >= minimum and hazards.tier_for(gauge_score) == tier:
        confirmed_times.append(gauge.latest_at)
    if model_score >= minimum and hazards.tier_for(model_score) == tier:
        source = "model"
    else:
        source = "rain_gauge" if score >= minimum else "field_report"
    stage = STAGES[tier]
    confirmed = bool(confirmed_times)
    english = load_messages()["en"]
    event = f"{english['hazards'][hazard]} {english['stages'][stage]}"
    return Alert(
        zone_id=zone.id,
        zone_name=zone.name,
        hazard=hazard,
        stage=stage,
        tier=tier,
        score=score,
        source=source,
        verification=Verification.confirmed if confirmed else Verification.unverified,
        confirmed_at=max(confirmed_times) if confirmed else None,
        citizen_reports=len(matches) - len(confirmations),
        cap=CapFields(
            identifier=f"MHEWS-DEMO-{zone.id}-{hazard}-{now:%Y%m%dT%H%MZ}",
            sent=now,
            expires=now + timedelta(hours=config.ALERT_VALID_HOURS),
            status="Exercise" if exercise else "Test",
            category=CAP_CATEGORY.get(hazard, "Met"),
            event=event,
            urgency=CAP_URGENCY[stage],
            severity=CAP_SEVERITY[stage],
            certainty="Observed" if confirmed else "Possible",
            area_desc=f"{zone.name}, {zone.state}",
            headline=f"{event} for {zone.name}",
        ),
        advice={
            language: advice_text(language, hazard, stage) for language in load_messages()
        },
        sms={
            language: sms_text(language, zone.id, hazard, stage, confirmed)
            for language in load_messages()
        },
    )


def build_alerts(
    zones: list[ZoneRisk],
    hazard: HazardFilter,
    now: datetime,
    reports: list[Any] | None = None,
    exercise: bool = False,
) -> list[Alert]:
    names = hazards.HAZARDS if hazard == HazardFilter.all else (hazard.value,)
    found = [
        alert
        for zone in zones
        for name in names
        if (alert := build_alert(zone, name, now, reports or [], exercise))
    ]
    return sorted(found, key=lambda alert: (STAGE_ORDER[alert.stage], -alert.score))


def track_alerts(
    alerts: list[Alert], now: datetime, from_visitor: bool = False
) -> list[Alert]:
    """Add when each alert was first shown, and whether an official has seen it at this level.

    The log is shared by everyone. With weather from a visitor's browser, only alerts that an
    official confirmed are logged, so invented weather can never fill it.
    """
    logged = [alert for alert in alerts if not from_visitor or alert.confirmed_at]
    log = database.log_alerts(
        now, [(alert.zone_id, alert.hazard.value, STAGE_RANK[alert.stage]) for alert in logged]
    )
    for alert in logged:
        row = log[alert.zone_id, alert.hazard.value]
        alert.first_shown_at = datetime.fromisoformat(row["first_shown_at"])
        if row["seen_at"] and row["seen_rank"] >= STAGE_RANK[alert.stage]:
            alert.seen_at = datetime.fromisoformat(row["seen_at"])
    return alerts
