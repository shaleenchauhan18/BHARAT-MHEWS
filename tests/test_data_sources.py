import time

import pytest

from backend import config, data_sources, database
from backend.schemas import Provenance

FAILURES = ["timeout", "bad_json", "server_error", "wrong_shape"]
FEEDS = {
    "weather": data_sources.get_weather,
    "earthquakes": data_sources.get_earthquakes,
}


@pytest.mark.parametrize("name", FEEDS)
def test_first_load_is_live_then_reused(upstream, name):
    assert FEEDS[name]().status == Provenance.live_api
    calls = upstream.calls
    assert FEEDS[name]().status == Provenance.live_api
    assert upstream.calls == calls


@pytest.mark.parametrize("name", FEEDS)
@pytest.mark.parametrize("mode", FAILURES)
def test_failure_without_cache_uses_sample(upstream, name, mode):
    upstream.mode = mode
    feed = FEEDS[name]()
    assert feed.status == Provenance.sample_fallback
    assert feed.fetched_at is None


@pytest.mark.parametrize("name", FEEDS)
@pytest.mark.parametrize("mode", FAILURES)
def test_failure_with_old_cache_uses_cache(upstream, name, mode):
    payload = FEEDS[name]().payload
    database.write_cache(name, payload, time.time() - 3600)
    upstream.mode = mode
    feed = FEEDS[name]()
    assert feed.status == Provenance.cached_api
    assert feed.payload == payload
    assert feed.age_seconds >= 3600


def test_failure_is_not_retried_immediately_but_recovers(upstream):
    upstream.mode = "timeout"
    data_sources.get_weather()
    assert upstream.calls == config.HTTP_ATTEMPTS
    data_sources.get_weather()
    assert upstream.calls == config.HTTP_ATTEMPTS
    upstream.mode = "ok"
    data_sources.reset_failures()
    assert data_sources.get_weather().status == Provenance.live_api


def test_weather_cache_that_no_longer_covers_the_forecast_is_rejected(upstream):
    payload = data_sources.sample_weather()
    for series in payload.values():
        series["time"] = [moment - 5 * 86400 for moment in series["time"]]
    database.write_cache("weather", payload, time.time() - 5 * 86400)
    upstream.mode = "timeout"
    assert data_sources.get_weather().status == Provenance.sample_fallback


def test_simulated_sensors_are_repeatable_and_bounded():
    from backend.zones import ZONES

    for zone in ZONES:
        first = data_sources.simulated_basin_saturation(zone, 0.3, 100)
        assert first == data_sources.simulated_basin_saturation(zone, 0.3, 100)
        assert 0 <= first <= 1
        assert data_sources.simulated_basin_saturation(zone, 0.6, 900) <= 1
        assert data_sources.simulated_pore_pressure(zone, 0, 0) >= 0
