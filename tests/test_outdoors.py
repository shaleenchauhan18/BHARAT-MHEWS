import math

import httpx
import pytest

from backend import data_sources, database, outdoors
from tests.conftest import earthquake_response, weather_response

NAN = math.nan


def serve(monkeypatch, change):
    def reply(request):
        if request.url.host != "api.open-meteo.com":
            return httpx.Response(200, json=earthquake_response())
        results = weather_response()
        for result in results:
            change(result["hourly"])
        return httpx.Response(200, json=results)

    monkeypatch.setattr(
        data_sources, "create_client", lambda: httpx.Client(transport=httpx.MockTransport(reply))
    )


def fill(**values):
    def change(hourly):
        for name, value in values.items():
            hourly[name] = [value] * len(hourly["time"])

    return change


def test_wbgt_matches_the_published_equation():
    # 22.05 + 2.618 + 6.132 + 3.8095 - 1.13925 - 0.1144 - 4.064
    assert outdoors.wbgt_c(30, 70, 500, 7.2) == pytest.approx(29.29185)


def test_sun_and_humidity_raise_wbgt_and_wind_lowers_it():
    base = outdoors.wbgt_c(32, 50, 300, 5)
    assert outdoors.wbgt_c(32, 50, 800, 5) > base
    assert outdoors.wbgt_c(32, 80, 300, 5) > base
    assert outdoors.wbgt_c(32, 50, 300, 30) < base


def test_heat_limits_follow_niosh_and_edges_are_cautious():
    light, heavy = outdoors.heat_limit_c(180), outdoors.heat_limit_c(415)
    assert (round(light, 1), round(heavy, 1)) == (30.8, 26.6)
    assert outdoors.heat_level(heavy - 0.01) == "fine"
    assert outdoors.heat_level(heavy) == "breaks"
    assert outdoors.heat_level(light - 0.01) == "breaks"
    assert outdoors.heat_level(light) == "avoid"
    assert outdoors.heat_level(NAN) == "unknown"


@pytest.mark.parametrize(
    ("code", "cape", "rain", "level"),
    [
        (95, 0, 0, "likely"),
        (99, NAN, NAN, "likely"),
        (61, 1000, 0.5, "possible"),
        (NAN, 2000, 3, "possible"),
        (61, 999, 5, "unlikely"),
        (0, 3000, 0.4, "unlikely"),
        (NAN, 10, 0, "unknown"),
        (0, NAN, 0, "unknown"),
        (0, 10, NAN, "unknown"),
    ],
)
def test_lightning_levels_never_call_missing_data_safe(code, cape, rain, level):
    assert outdoors.lightning_level(code, cape, rain) == level


def test_outdoor_feed_covers_the_next_24_hours(client):
    feed = client.get("/api/outdoors").json()
    assert feed["source_status"] == "live_api" and feed["notes"]
    assert len(feed["zones"]) == 24
    for zone in feed["zones"]:
        times = [hour["time"] for hour in zone["hours"]]
        assert len(times) == 24 and times == sorted(times)


def test_outdoor_feed_reports_storms_and_heat(client, monkeypatch):
    serve(monkeypatch, fill(weather_code=95, temperature_2m=40, relative_humidity_2m=60))
    hours = client.get("/api/outdoors").json()["zones"][0]["hours"]
    assert {hour["lightning"] for hour in hours} == {"likely"}
    assert {hour["heat"] for hour in hours} == {"avoid"}


def test_missing_values_are_unknown(client, monkeypatch):
    serve(monkeypatch, fill(weather_code=None, shortwave_radiation=None))
    hours = client.get("/api/outdoors").json()["zones"][0]["hours"]
    assert {(hour["heat"], hour["lightning"], hour["wbgt_c"]) for hour in hours} == {
        ("unknown", "unknown", None)
    }


def test_outage_is_labelled_as_sample_data(client, upstream):
    upstream.mode = "timeout"
    assert client.get("/api/outdoors").json()["source_status"] == "sample_fallback"


def test_weather_saved_by_an_older_version_is_replaced(client):
    old = data_sources.sample_weather()
    for series in old.values():
        del series["weather_code"], series["shortwave_radiation"]
    database.write_cache("weather", old)
    assert client.get("/api/outdoors").json()["source_status"] == "live_api"
    assert client.get("/api/zones").status_code == 200
