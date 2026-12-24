import subprocess
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import config, hazard_models, main

ORIGIN = "https://dashboard.example"


@pytest.fixture
def fresh_models():
    hazard_models.load_models.cache_clear()
    yield
    hazard_models.load_models.cache_clear()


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


@pytest.mark.parametrize("content", [None, "", "{}", '{"hazards": 1'])
def test_ready_reports_unusable_models(tmp_path, monkeypatch, fresh_models, content):
    path = tmp_path / "models.json"
    if content is not None:
        path.write_text(content, encoding="utf-8")
    monkeypatch.setattr(config, "HAZARD_MODELS_PATH", path)
    assert TestClient(main.app).get("/api/ready").status_code == 503


def test_the_app_starts_without_training_libraries():
    code = (
        "import sys; blocked = ('sklearn', 'pandas', 'scipy', 'joblib');"
        "sys.modules.update(dict.fromkeys(blocked));"
        "from backend import hazard_models, main; hazard_models.load_models()"
    )
    subprocess.run([sys.executable, "-c", code], check=True, cwd=config.ROOT, timeout=60)


def test_live_requirements_leave_out_training_libraries():
    listed = (config.BACKEND / "requirements.txt").read_text(encoding="utf-8")
    assert "fastapi" in listed and "scikit" not in listed and "pandas" not in listed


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
