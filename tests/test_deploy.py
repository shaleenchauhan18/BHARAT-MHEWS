import joblib
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import config, main, ml_model

ORIGIN = "https://dashboard.example"


@pytest.fixture
def model_store(tmp_path, monkeypatch):
    current = ml_model.get_bundle()
    monkeypatch.setattr(config, "MODEL_PATH", tmp_path / "models" / "hazard_models.pkl")
    monkeypatch.setattr(ml_model, "_bundle", None)
    trainings = []

    def train():
        trainings.append(1)
        return current

    monkeypatch.setattr(ml_model, "train_all", train)
    return trainings


def cors_client(origins):
    application = FastAPI()
    main.allow_origins(application, origins)
    application.get("/api/ready")(lambda: {"status": "ready"})
    application.post("/api/simulate")(lambda: {})
    return TestClient(application)


def test_ready_makes_no_upstream_calls(client, upstream):
    before = upstream.calls
    assert client.get("/api/ready").json() == {"status": "ready"}
    assert upstream.calls == before


def test_ready_reports_unavailable_before_models_load(upstream, monkeypatch):
    monkeypatch.setattr(ml_model, "_bundle", None)
    assert TestClient(main.app).get("/api/ready").status_code == 503


@pytest.mark.parametrize("saved", [None, b"truncated file", ["not a bundle"], {"version": -1}])
def test_startup_trains_and_saves_when_models_are_unusable(upstream, model_store, saved):
    if saved is not None:
        config.MODEL_PATH.parent.mkdir(parents=True)
        if isinstance(saved, bytes):
            config.MODEL_PATH.write_bytes(saved)
        else:
            joblib.dump(saved, config.MODEL_PATH)
    with TestClient(main.app) as client:
        assert client.get("/api/ready").status_code == 200
        assert client.get("/api/zones").status_code == 200
    assert len(model_store) == 1
    assert ml_model.bundle_is_current(joblib.load(config.MODEL_PATH))


def test_startup_reuses_saved_models(upstream, model_store):
    ml_model.save_bundle(ml_model.train_all())
    model_store.clear()
    with TestClient(main.app) as client:
        assert client.get("/api/ready").status_code == 200
    assert model_store == []


def test_only_listed_origins_are_allowed():
    client = cors_client([ORIGIN])
    allowed = client.get("/api/ready", headers={"Origin": ORIGIN})
    assert allowed.headers["access-control-allow-origin"] == ORIGIN
    refused = client.get("/api/ready", headers={"Origin": "https://other.example"})
    assert "access-control-allow-origin" not in refused.headers
    preflight = {"Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"}
    assert client.options("/api/simulate", headers={"Origin": ORIGIN, **preflight}).status_code == 200
    blocked = client.options("/api/simulate", headers={"Origin": "https://other.example", **preflight})
    assert blocked.status_code == 400


def test_cross_origin_access_is_off_by_default():
    reply = cors_client([]).get("/api/ready", headers={"Origin": ORIGIN})
    assert reply.status_code == 200 and "access-control-allow-origin" not in reply.headers
