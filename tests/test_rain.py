from datetime import UTC, datetime, timedelta

import pytest

from backend import config, database

CODE = "test-only-code"
WAYANAD = {"rain_mm": 300, "lat": 11.61, "lon": 76.08}
RANK = {"watch": 1, "alert": 2, "action": 3}


@pytest.fixture(autouse=True)
def official_code(monkeypatch):
    monkeypatch.setattr(config, "OFFICIAL_CODE", CODE)


def wayanad(client):
    feed = client.get("/api/zones").json()
    zone = next(item for item in feed["zones"] if item["id"] == "wayanad")
    return zone, {item["hazard"]: item for item in feed["alerts"] if item["zone_id"] == "wayanad"}


def send(client, **changes):
    return client.post("/api/rain", data={**WAYANAD, **changes})


def test_volunteer_rain_is_shown_but_never_raises_an_alert(client):
    before, _ = wayanad(client)
    for rain in (250, 300, 900):
        assert send(client, rain_mm=rain).status_code == 201
    zone, alerts = wayanad(client)
    rain = zone["local_rain"]
    assert (rain["official"], rain["rain_mm"], rain["readings"]) == (False, 300, 3)
    assert rain["model_rain_mm"] == 0 and rain["scores"]["landslide"] >= 75
    assert zone["scores"] == before["scores"] and zone["tier"] == before["tier"]
    assert alerts == {}


def test_official_rain_raises_a_confirmed_alert(client):
    send(client, rain_mm=5)
    send(client, official_code=CODE)
    zone, alerts = wayanad(client)
    assert zone["local_rain"]["official"] and zone["local_rain"]["rain_mm"] == 300
    alert = alerts["landslide"]
    assert (alert["stage"], alert["source"]) == ("action", "rain_gauge")
    assert alert["verification"] == "confirmed_by_field_report" and alert["confirmed_at"]
    assert alert["score"] == zone["local_rain"]["scores"]["landslide"]
    assert set(alerts) <= {"landslide", "flood"}


def test_newest_official_reading_counts(client):
    earlier = (datetime.now(UTC) - timedelta(hours=3)).isoformat()
    send(client, official_code=CODE, rain_mm=2)
    send(client, official_code=CODE, rain_mm=300, observed_at=earlier)
    zone, alerts = wayanad(client)
    assert zone["local_rain"]["rain_mm"] == 2 and alerts == {}


@pytest.mark.parametrize(
    "changes",
    [
        {"lat": 12.5, "zone_id": "wayanad"},
        {"observed_at": (datetime.now(UTC) - timedelta(hours=25)).isoformat()},
    ],
    ids=["too-far", "too-old"],
)
def test_far_or_old_readings_are_stored_but_not_used(client, changes):
    assert send(client, official_code=CODE, **changes).status_code == 201
    zone, alerts = wayanad(client)
    assert zone["local_rain"] is None and alerts == {}


def test_reading_reports_its_distance_and_repeats_are_stored_once(client):
    key = "7f9c24e5-2f43-4b1c-9f3e-0d9c1b6a7e55"
    first, second = send(client, client_id=key).json(), send(client, client_id=key).json()
    assert first == second and first["used"] is True and first["zone_id"] == "wayanad"
    assert len(database.rain_since(datetime(2020, 1, 1, tzinfo=UTC))) == 1
    far = send(client, lat=12.5, zone_id="wayanad").json()
    assert far["used"] is False and far["distance_km"] > 90


@pytest.mark.parametrize(
    "changes",
    [{"rain_mm": -1}, {"rain_mm": 1001}, {"rain_mm": "nan"}, {"lat": 51}, {"zone_id": "atlantis"}],
)
def test_invalid_readings_are_rejected(client, changes):
    assert send(client, **changes).status_code == 422
    assert database.rain_since(datetime(2020, 1, 1, tzinfo=UTC)) == []


def test_wrong_code_is_rejected(client):
    assert send(client, official_code="wrong").status_code == 403


def test_readings_do_not_affect_scenarios_or_replays(client):
    send(client, official_code=CODE)
    scenario = client.post("/api/simulate", json={"temperature_c": 20}).json()
    assert all(zone["local_rain"] is None for zone in scenario["zones"])


def see(client, **changes):
    data = {"zone_id": "wayanad", "hazard": "landslide", "official_code": CODE, **changes}
    return client.post("/api/alerts/seen", data=data)


def test_official_marks_an_alert_as_seen(client):
    send(client, official_code=CODE)
    _, alerts = wayanad(client)
    assert alerts["landslide"]["seen_at"] is None and alerts["landslide"]["first_shown_at"]
    assert see(client).status_code == 200
    _, again = wayanad(client)
    assert again["landslide"]["seen_at"]
    assert again["landslide"]["first_shown_at"] == alerts["landslide"]["first_shown_at"]


def test_seen_needs_the_code_and_a_current_alert(client):
    assert see(client).status_code == 404
    send(client, official_code=CODE)
    wayanad(client)
    assert see(client, official_code="wrong").status_code == 403
    assert see(client, hazard="cyclone").status_code == 404
    _, alerts = wayanad(client)
    assert alerts["landslide"]["seen_at"] is None


def test_a_more_serious_level_must_be_seen_again(upstream):
    now = datetime.now(UTC)
    key = ("puri", "cyclone")
    database.log_alerts(now, [(*key, RANK["watch"])])
    assert database.mark_alert_seen(*key, now)
    row = database.log_alerts(now, [(*key, RANK["action"])])[key]
    assert row["seen_at"] and row["seen_rank"] < row["stage_rank"]


def test_a_gap_starts_a_new_unseen_episode(upstream):
    now = datetime.now(UTC)
    key = ("puri", "cyclone")
    database.log_alerts(now - timedelta(hours=7), [(*key, 3)])
    assert not database.mark_alert_seen(*key, now)
    row = database.log_alerts(now, [(*key, 3)])[key]
    assert row["seen_at"] is None and row["first_shown_at"] == database.timestamp(now)
