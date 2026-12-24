from datetime import UTC, datetime, timedelta

import pytest

from backend import alerts, config
from backend.hazards import HAZARDS
from backend.zones import ZONES

CODE = "test-only-code"
PURI = {"hazard": "cyclone", "description": "Trees down", "lat": 19.81, "lon": 85.83, "zone_id": "puri"}


@pytest.fixture(autouse=True)
def official_code(monkeypatch):
    monkeypatch.setattr(config, "OFFICIAL_CODE", CODE)


def puri_alerts(client):
    found = client.get("/api/zones").json()["alerts"]
    return [item for item in found if item["zone_id"] == "puri" and item["hazard"] == "cyclone"]


def test_alerts_match_scores_and_stages(client):
    body = {"hazard": "all", "rainfall_24h_mm": 180, "wind_speed_kmh": 90}
    feed = client.post("/api/simulate", json=body).json()
    expected = {
        (zone["id"], hazard)
        for zone in feed["zones"]
        for hazard, score in zone["scores"].items()
        if score >= 30
    }
    assert expected and {(item["zone_id"], item["hazard"]) for item in feed["alerts"]} == expected
    stages = {"yellow": "watch", "orange": "alert", "red": "action"}
    for item in feed["alerts"]:
        assert item["stage"] == stages[item["tier"]]
        assert item["advice"].keys() == item["sms"].keys()
        assert all(text and text in item["sms"][name] for name, text in item["advice"].items())
        assert item["cap"]["status"] == "Exercise" and item["cap"]["certainty"] == "Possible"
    order = [["action", "alert", "watch"].index(item["stage"]) for item in feed["alerts"]]
    assert order == sorted(order)


def test_official_report_confirms_and_citizen_reports_only_count(client):
    client.post("/api/reports", data=PURI)
    assert puri_alerts(client) == []
    client.post("/api/reports", data={**PURI, "official_code": CODE})
    (alert,) = puri_alerts(client)
    assert alert["verification"] == "confirmed_by_field_report"
    assert alert["source"] == "field_report" and alert["stage"] == "watch"
    assert alert["citizen_reports"] == 1
    assert alert["cap"]["status"] == "Test" and alert["cap"]["certainty"] == "Observed"


def official_row(**changes):
    row = {**PURI, "status": "confirmed", "observed_at": "2026-01-01T00:00:00+00:00"}
    return {**row, **changes}


def build(client, reports):
    from backend.schemas import HazardFilter, ZoneRisk

    body = {"hazard": "all", "wind_speed_kmh": 160}
    zones = [ZoneRisk(**zone) for zone in client.post("/api/simulate", json=body).json()["zones"]]
    found = alerts.build_alerts(zones, HazardFilter.cyclone, datetime.now(UTC), reports)
    return next(item for item in found if item.zone_id == "puri")


@pytest.mark.parametrize(
    ("changes", "verification"),
    [
        ({}, "confirmed_by_field_report"),
        ({"status": "unverified"}, "unverified"),
        ({"hazard": "flood"}, "unverified"),
        ({"zone_id": "kolkata"}, "unverified"),
        ({"lat": 21.0}, "unverified"),
    ],
    ids=["match", "citizen", "other-hazard", "other-zone", "too-far"],
)
def test_confirmation_rules_never_change_the_stage(client, changes, verification):
    alert = build(client, [official_row(**changes)])
    assert alert.verification == verification
    assert alert.stage == "action" and alert.source == "model"


def test_old_official_reports_do_not_confirm(client):
    old = (datetime.now(UTC) - timedelta(hours=25)).isoformat()
    client.post("/api/reports", data={**PURI, "official_code": CODE, "observed_at": old})
    assert puri_alerts(client) == []


@pytest.mark.parametrize("language", ["en", "hi", "ta", "bn", "as"])
def test_every_message_is_complete(language):
    assert set(alerts.load_messages()) == {"en", "hi", "ta", "bn", "as"}
    demo = alerts.load_messages()[language]["template"].split(",")[0]
    for zone in ZONES:
        for hazard in HAZARDS:
            for stage in ("watch", "alert", "action"):
                pair = {alerts.sms_text(language, zone.id, hazard, stage, value) for value in (True, False)}
                assert len(pair) == 2
                for text in pair:
                    assert text.startswith(demo) and "{" not in text and "  " not in text
                    assert text.isascii() == (language == "en")
