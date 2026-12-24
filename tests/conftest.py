import httpx
import pytest
from fastapi.testclient import TestClient

from backend import config, data_sources, database
from backend.zones import ZONES


def weather_response() -> list[dict]:
    payload = data_sources.sample_weather()
    return [{"hourly": payload[zone.id]} for zone in ZONES]


def earthquake_response(events: list[dict] | None = None) -> dict:
    return {
        "features": [
            {
                "id": event["id"],
                "properties": {
                    "mag": event["magnitude"],
                    "place": event["place"],
                    "time": event["time"] * 1000,
                    "url": "https://example.test/event",
                    "tsunami": int(event["tsunami_flag"]),
                    "type": "earthquake",
                },
                "geometry": {"coordinates": [event["lon"], event["lat"], event["depth_km"]]},
            }
            for event in events or []
        ]
    }


class FakeUpstream:
    def __init__(self) -> None:
        self.mode = "ok"
        self.events: list[dict] = []
        self.calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.mode == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        if self.mode == "bad_json":
            return httpx.Response(200, text="<html>")
        if self.mode == "server_error":
            return httpx.Response(503)
        if self.mode == "wrong_shape":
            return httpx.Response(200, json={"unexpected": []})
        if request.url.host == "api.open-meteo.com":
            return httpx.Response(200, json=weather_response())
        return httpx.Response(200, json=earthquake_response(self.events))


@pytest.fixture
def upstream(tmp_path, monkeypatch) -> FakeUpstream:
    fake = FakeUpstream()
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "UPLOADS_PATH", tmp_path / "uploads")
    monkeypatch.setattr(
        data_sources, "create_client", lambda: httpx.Client(transport=httpx.MockTransport(fake))
    )
    data_sources.reset_failures()
    database.initialise()
    return fake


@pytest.fixture
def client(upstream):
    from backend.main import app

    with TestClient(app) as test_client:
        yield test_client
