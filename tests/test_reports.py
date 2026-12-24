import pytest

from backend import config, database
from backend.main import to_report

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


def test_new_fields_have_defaults_and_are_returned(client):
    body = client.post("/api/reports", data=FORM).json()
    assert (body["zone_id"], body["severity"], body["reporter_role"]) == ("mumbai", "moderate", "citizen")
    chosen = {**FORM, "zone_id": "nagpur", "severity": "extreme", "observed_at": "2026-01-02T03:04:05Z"}
    body = client.post("/api/reports", data=chosen).json()
    assert (body["zone_id"], body["severity"]) == ("nagpur", "extreme")
    assert body["observed_at"].startswith("2026-01-02T03:04:05")


@pytest.mark.parametrize(
    "change",
    [
        {"zone_id": "atlantis"},
        {"severity": "huge"},
        {"client_id": "not-a-uuid"},
        {"observed_at": "2999-01-01T00:00:00Z"},
        {"observed_at": "2026-01-01T00:00:00"},
    ],
)
def test_invalid_new_fields_are_rejected(client, change):
    assert client.post("/api/reports", data={**FORM, **change}).status_code == 422
    assert client.get("/api/reports").json()["count"] == 0


def test_repeated_client_id_stores_one_report_and_one_photo(client):
    data = {**FORM, "client_id": "7f9c24e5-2f43-4b1c-9f3e-0d9c1b6a7e55"}
    replies = [
        client.post("/api/reports", data=data, files={"photo": ("a.png", PNG, "image/png")})
        for _ in range(2)
    ]
    assert [reply.status_code for reply in replies] == [201, 200]
    assert replies[0].json() == replies[1].json()
    assert client.get("/api/reports").json()["count"] == 1
    assert len(list(config.UPLOADS_PATH.iterdir())) == 1


def test_simultaneous_duplicates_keep_one_report_and_photo(client, monkeypatch):
    data = {**FORM, "client_id": "7f9c24e5-2f43-4b1c-9f3e-0d9c1b6a7e55"}
    first = client.post("/api/reports", data=data).json()
    find, calls = database.find_report, []

    def miss_once(client_id):
        calls.append(client_id)
        return None if len(calls) == 1 else find(client_id)

    monkeypatch.setattr(database, "find_report", miss_once)
    reply = client.post("/api/reports", data=data, files={"photo": ("a.png", PNG, "image/png")})
    assert reply.status_code == 200 and reply.json() == first
    assert list(config.UPLOADS_PATH.iterdir()) == []


@pytest.mark.parametrize(
    ("configured", "sent", "status"),
    [
        ("long-enough", "long-enough", 201),
        ("long-enough", "wrong", 403),
        ("long-enough", "कोड", 403),
        ("", "anything-at-all", 403),
        ("short", "short", 403),
    ],
)
def test_official_code(client, monkeypatch, configured, sent, status):
    monkeypatch.setattr(config, "OFFICIAL_CODE", configured)
    files = {"official_code": (None, sent), **{key: (None, str(value)) for key, value in FORM.items()}}
    reply = client.post("/api/reports", files=files)
    assert reply.status_code == status
    if status == 201:
        assert reply.json()["status"] == "confirmed" and reply.json()["reporter_role"] == "official"
    else:
        assert client.get("/api/reports").json()["count"] == 0


def test_blank_official_code_is_never_confirmed(client, monkeypatch):
    for configured in ("", "long-enough"):
        monkeypatch.setattr(config, "OFFICIAL_CODE", configured)
        files = {"official_code": (None, ""), **{key: (None, str(value)) for key, value in FORM.items()}}
        assert client.post("/api/reports", files=files).json()["status"] == "unverified"


def test_phase_one_database_is_upgraded_without_losing_reports(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "old.db")
    with database.connect() as connection:
        connection.executescript(database.SCHEMA)
        connection.execute(
            "INSERT INTO reports (hazard, description, lat, lon, created_at) "
            "VALUES ('flood', 'Old report', 19.07, 72.87, '2026-01-01T00:00:00+00:00')"
        )
    database.initialise()
    database.initialise()
    (row,) = database.list_reports(None, 10)
    report = to_report(row)
    assert (report.description, report.zone_id, report.reporter_role) == ("Old report", "mumbai", "citizen")
    assert report.observed_at == report.created_at
