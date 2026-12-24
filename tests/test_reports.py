import pytest

from backend import config

FORM = {"hazard": "flood", "description": "Road under water", "lat": 19.07654, "lon": 72.87777}
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def test_report_is_stored_as_unverified_with_rounded_location(client):
    created = client.post("/api/reports", data=FORM)
    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "unverified" and body["has_photo"] is False
    assert (body["lat"], body["lon"]) == (19.08, 72.88)
    assert client.get("/api/reports").json()["reports"] == [body]


def test_photo_is_saved_under_a_random_name_and_not_exposed(client):
    files = {"photo": ("../../evil.png", PNG, "image/png")}
    body = client.post("/api/reports", data=FORM, files=files).json()
    saved = list(config.UPLOADS_PATH.iterdir())
    assert body["has_photo"] is True
    assert len(saved) == 1 and saved[0].suffix == ".png" and "evil" not in saved[0].name
    assert saved[0].read_bytes() == PNG
    assert saved[0].name not in str(body)


def test_filter_and_limit(client):
    for hazard in ("flood", "wildfire", "flood"):
        client.post("/api/reports", data={**FORM, "hazard": hazard})
    assert client.get("/api/reports?hazard=flood").json()["count"] == 2
    assert client.get("/api/reports?limit=1").json()["count"] == 1
    assert client.get("/api/reports?limit=0").status_code == 422


@pytest.mark.parametrize(
    "change",
    [
        {"hazard": "volcano"},
        {"hazard": "all"},
        {"description": "   a   "},
        {"description": "x" * 1001},
        {"lat": 51.5},
        {"lon": -0.1},
        {"lat": "nan"},
    ],
)
def test_invalid_reports_are_rejected(client, change):
    assert client.post("/api/reports", data={**FORM, **change}).status_code == 422
    assert client.get("/api/reports").json()["count"] == 0


@pytest.mark.parametrize(
    ("content", "status"),
    [(b"MZ not an image", 415), (PNG + b"0" * config.MAX_PHOTO_BYTES, 413)],
    ids=["wrong-type", "too-large"],
)
def test_bad_photos_are_rejected_and_not_kept(client, content, status):
    files = {"photo": ("photo.png", content, "image/png")}
    assert client.post("/api/reports", data=FORM, files=files).status_code == status
    assert list(config.UPLOADS_PATH.iterdir()) == []
