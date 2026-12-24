import time

import pytest

from backend.hazards import HAZARDS

ENDPOINTS = [
    "/",
    "/api/health",
    "/api/metadata",
    "/api/zones?hazard=all",
    "/api/earthquakes/live",
    "/api/zones/guwahati/forecast",
    "/api/model/metrics",
    "/api/reports",
]


@pytest.mark.parametrize("path", ENDPOINTS)
def test_endpoints_return_200(client, path):
    assert client.get(path).status_code == 200


@pytest.mark.parametrize("path", ENDPOINTS)
def test_endpoints_survive_an_upstream_outage(client, upstream, path):
    upstream.mode = "timeout"
    assert client.get(path).status_code == 200


@pytest.mark.parametrize("hazard", ["all", *HAZARDS])
def test_zone_feed_contract(client, hazard):
    feed = client.get("/api/zones", params={"hazard": hazard}).json()
    scores = [zone["display_score"] for zone in feed["zones"]]
    assert len(scores) == 24
    assert scores == sorted(scores, reverse=True)
    assert sum(feed["summary"]["tier_counts"].values()) == 24
    for zone in feed["zones"]:
        assert set(zone["scores"]) == set(HAZARDS)
        expected = zone["composite"] if hazard == "all" else zone["scores"][hazard]
        assert zone["display_score"] == expected
        assert zone["scores"][zone["dominant_hazard"]] == max(zone["scores"].values())
        assert zone["inputs"]["basin_saturation"]["source"] == "simulated_sensor"
        assert zone["inputs"]["temperature_c"]["source"] == "live_api"


def test_outage_is_labelled_as_sample_data(client, upstream):
    upstream.mode = "timeout"
    feed = client.get("/api/zones").json()
    assert feed["feeds"]["weather"]["status"] == "sample_fallback"
    assert feed["zones"][0]["inputs"]["temperature_c"]["source"] == "sample_fallback"
    earthquakes = client.get("/api/earthquakes/live").json()
    assert earthquakes["source_status"] == "sample_fallback"
    assert all(event["place"].startswith("SAMPLE") for event in earthquakes["events"])


def test_forecast_contract(client):
    forecast = client.get("/api/zones/puri/forecast").json()
    assert len(forecast["points"]) == 24
    assert len({point["scores"]["earthquake"] for point in forecast["points"]}) == 1
    assert client.get("/api/zones/atlantis/forecast").status_code == 404


def test_earthquake_filters(client, upstream):
    base = {"id": "a", "place": "Test", "depth_km": 10, "tsunami_flag": False, "lat": 28.6, "lon": 77.2}
    upstream.events = [
        {**base, "id": "new", "magnitude": 5.0, "time": time.time() - 3600},
        {**base, "id": "small", "magnitude": 3.2, "time": time.time() - 3600},
        {**base, "id": "old", "magnitude": 6.0, "time": time.time() - 10 * 86400},
    ]
    feed = client.get("/api/earthquakes/live?days=7&min_magnitude=4").json()
    assert [event["id"] for event in feed["events"]] == ["new"]
    assert feed["events"][0]["nearest_zone_id"] == "delhi"


def test_simulation_changes_only_the_chosen_zone_and_is_stateless(client):
    before = {zone["id"]: zone["composite"] for zone in client.get("/api/zones").json()["zones"]}
    body = {"hazard": "flood", "zone_ids": ["mumbai"], "rainfall_24h_mm": 350, "soil_moisture": 0.5}
    result = client.post("/api/simulate", json=body).json()
    assert result["simulated"] is True and result["assumptions"]
    zones = {zone["id"]: zone for zone in result["zones"]}
    assert zones["mumbai"]["tier"] == "red" and zones["mumbai"]["delta"] > 0
    assert zones["mumbai"]["inputs"]["rain_24h_mm"]["source"] == "scenario_override"
    assert all(zone["delta"] == 0 for name, zone in zones.items() if name != "mumbai")
    after = {zone["id"]: zone["composite"] for zone in client.get("/api/zones").json()["zones"]}
    assert after == before


@pytest.mark.parametrize(
    ("override", "hazard", "zone"),
    [
        ({"rainfall_24h_mm": 350}, "landslide", "wayanad"),
        ({"wind_speed_kmh": 160}, "cyclone", "puri"),
        ({"temperature_c": 48}, "heatwave", "nagpur"),
        ({"seismic_magnitude": 7.5}, "earthquake", "shimla"),
    ],
)
def test_each_override_raises_its_hazard(client, override, hazard, zone):
    before = {item["id"]: item for item in client.get("/api/zones").json()["zones"]}
    result = client.post("/api/simulate", json={"hazard": hazard, **override}).json()
    after = {item["id"]: item for item in result["zones"]}
    assert after[zone]["scores"][hazard] > before[zone]["scores"][hazard] + 20


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"hazard": "flood"},
        {"hazard": "volcano", "rainfall_24h_mm": 10},
        {"rainfall_24h_mm": -1},
        {"soil_moisture": 0.9},
        {"seismic_magnitude": 12},
        {"rainfall_24h_mm": 10, "zone_ids": []},
        {"rainfall_24h_mm": 10, "zone_ids": ["atlantis"]},
        {"rainfall_24h_mm": 10, "unknown": 1},
    ],
)
def test_invalid_simulations_are_rejected(client, body):
    assert client.post("/api/simulate", json=body).status_code == 422


def test_invalid_hazard_is_rejected(client):
    assert client.get("/api/zones?hazard=volcano").status_code == 422


def test_metrics_state_their_limits(client):
    metrics = client.get("/api/model/metrics").json()
    assert "synthetic" in metrics["caveat"]
    assert metrics["hazards"]["earthquake"]["method"] == "rule_based"
    assert {name for name, item in metrics["hazards"].items() if item["method"] == "ml"} == set(
        HAZARDS
    ) - {"earthquake"}


def test_metadata_separates_live_and_simulated_feeds(client):
    kinds = {feed["type"] for feed in client.get("/api/metadata").json()["data_feeds"]}
    assert kinds == {"live_open_api", "simulated_ground_sensor", "static_reference"}
