import copy
import time

import pytest

from backend import config, data_sources, database
from tests.conftest import weather_response


@pytest.fixture(autouse=True)
def refused(upstream):
    """The weather service refuses the server, as it can on shared hosting."""
    upstream.mode = "server_error"
    data_sources._visitor_weather.clear()


def stormy():
    results = weather_response()
    for result in results:
        hourly = result["hourly"]
        hourly["precipitation"] = [20.0] * len(hourly["time"])
        hourly["soil_moisture_9_to_27cm"] = [0.45] * len(hourly["time"])
    return results


def send(client, results):
    return client.post("/api/weather", json=results)


def status(client, headers=None):
    return client.get("/api/zones", headers=headers).json()["feeds"]["weather"]["status"]


def test_browser_weather_is_used_only_for_that_visitor(client):
    before = client.get("/api/zones").json()
    assert before["feeds"]["weather"]["status"] == "sample_fallback"
    reply = send(client, stormy())
    assert reply.status_code == 201
    headers = {"X-Weather-Key": reply.json()["key"]}
    mine = client.get("/api/zones", headers=headers).json()
    assert mine["feeds"]["weather"]["status"] == "live_api"
    assert mine["summary"]["tier_counts"]["red"] > 0
    assert client.get("/api/zones/puri/forecast", headers=headers).json()["source_status"] == "live_api"
    assert client.get("/api/outdoors", headers=headers).json()["source_status"] == "live_api"
    simulated = client.post("/api/simulate", json={"temperature_c": 30}, headers=headers).json()
    assert simulated["feeds"]["weather"]["status"] == "live_api"
    after = client.get("/api/zones").json()
    assert after["feeds"]["weather"]["status"] == "sample_fallback"
    assert after["summary"] == before["summary"]


def test_invented_weather_cannot_fill_the_shared_alert_log(client):
    key = send(client, stormy()).json()["key"]
    alerts = client.get("/api/zones", headers={"X-Weather-Key": key}).json()["alerts"]
    assert alerts and all(alert["first_shown_at"] is None for alert in alerts)
    with database.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM alert_log").fetchone()[0] == 0


def test_the_servers_own_live_weather_comes_first(client, upstream):
    key = send(client, stormy()).json()["key"]
    upstream.mode = "ok"
    data_sources.reset_failures()
    feed = client.get("/api/zones", headers={"X-Weather-Key": key}).json()
    assert feed["feeds"]["weather"]["status"] == "live_api"
    assert feed["summary"]["tier_counts"]["red"] == 0


def test_unknown_and_old_keys_are_ignored(client, monkeypatch):
    assert status(client, {"X-Weather-Key": "guess"}) == "sample_fallback"
    key = send(client, weather_response()).json()["key"]
    assert status(client, {"X-Weather-Key": key}) == "live_api"
    now = time.time()
    monkeypatch.setattr(data_sources.time, "time", lambda: now + config.VISITOR_WEATHER_SECONDS + 1)
    assert data_sources.weather_for(key).from_visitor is False


def broken(change):
    results = copy.deepcopy(weather_response())
    change(results)
    return results


@pytest.mark.parametrize(
    "change",
    [
        lambda results: results.pop(),
        lambda results: results[0].pop("hourly"),
        lambda results: results[0]["hourly"].pop("cape"),
        lambda results: results[0]["hourly"]["temperature_2m"].__setitem__(5, 500),
        lambda results: results[0]["hourly"]["temperature_2m"].__setitem__(5, "hot"),
        lambda results: results[0]["hourly"]["precipitation"].pop(),
        lambda results: results[0]["hourly"]["time"].__setitem__(5, 0),
    ],
)
def test_weather_that_cannot_be_real_is_refused(client, change):
    assert send(client, broken(change)).status_code == 422


@pytest.mark.parametrize("content", [b"", b"[]", b"{}", b"null", b"not json", b"[NaN]"])
def test_other_content_is_refused(client, content):
    assert client.post("/api/weather", content=content).status_code == 422


def test_size_and_number_of_copies_are_limited(client, monkeypatch):
    monkeypatch.setattr(config, "VISITOR_WEATHER_LIMIT", 2)
    keys = [send(client, weather_response()).json()["key"] for _ in range(3)]
    assert list(data_sources._visitor_weather) == keys[1:]
    monkeypatch.setattr(config, "VISITOR_WEATHER_MAX_BYTES", 1000)
    assert send(client, weather_response()).status_code == 413


def test_browser_is_told_where_to_get_the_weather(client):
    url = client.get("/api/weather/source").json()["url"]
    assert url.startswith("https://api.open-meteo.com/v1/forecast?")
    assert "shortwave_radiation" in url and "past_days=7" in url
