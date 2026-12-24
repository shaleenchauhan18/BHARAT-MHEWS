import json
from datetime import datetime, timedelta
from functools import lru_cache
from typing import Any

from backend import config, hazards
from backend.schemas import (
    Alert,
    AlertStage,
    CapFields,
    HazardFilter,
    Verification,
    ZoneRisk,
)

STAGES = {"yellow": AlertStage.watch, "orange": AlertStage.alert, "red": AlertStage.action}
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


def sms_text(language: str, zone_id: str, hazard: str, stage: str, confirmed: bool) -> str:
    words = load_messages()[language]
    action = words["watch"] if stage == "watch" else words[stage][hazard]
    return words["template"].format(
        zone=words["zones"][zone_id],
        hazard=words["hazards"][hazard],
        stage=words["stages"][stage],
        action=action,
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
    score = zone.scores[hazard]
    matches = matching_reports(zone, hazard, reports)
    confirmations = [report for report in matches if report["status"] == "confirmed"]
    from_model = score >= config.ALERT_MINIMUM_SCORE
    if not from_model and not confirmations:
        return None
    tier = hazards.tier_for(score) if from_model else "yellow"
    stage = STAGES[tier]
    confirmed = bool(confirmations)
    english = load_messages()["en"]
    event = f"{english['hazards'][hazard]} {english['stages'][stage]}"
    return Alert(
        zone_id=zone.id,
        zone_name=zone.name,
        hazard=hazard,
        stage=stage,
        tier=tier,
        score=score,
        source="model" if from_model else "field_report",
        verification=Verification.confirmed if confirmed else Verification.unverified,
        confirmed_at=max(report["observed_at"] for report in confirmations) if confirmed else None,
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
