import pytest

from backend import replays
from backend.data_sources import WEATHER_VARIABLES

TIERS = ["green", "yellow", "orange", "red"]


@pytest.mark.parametrize("replay_id", replays.SCENARIOS)
def test_replay_contract_and_lead_zone_escalation(client, upstream, replay_id):
    upstream.mode = "timeout"
    calls = upstream.calls
    replay = client.get(f"/api/replays/{replay_id}").json()
    assert upstream.calls == calls
    assert [frame["offset_hours"] for frame in replay["frames"]] == list(range(-24, 1))
    path = []
    for frame in replay["frames"]:
        zones = {zone["id"]: zone for zone in frame["feed"]["zones"]}
        assert set(zones) == set(replay["zone_ids"])
        assert frame["feed"]["feeds"]["weather"]["status"] == "historical_archive"
        assert all(alert["cap"]["status"] == "Exercise" for alert in frame["feed"]["alerts"])
        assert all(alert["verification"] == "unverified" for alert in frame["feed"]["alerts"])
        path.append(TIERS.index(zones[replay["lead_zone_id"]]["tier"]))
    # Scores may waver between Normal and Watch at first, but from Alert on they only rise.
    from_alert = path[path.index(2) :]
    assert from_alert == sorted(from_alert)
    assert set(path) == {0, 1, 2, 3} and path[0] < 2 and path[-1] == 3
    final = {zone["id"]: zone for zone in replay["frames"][-1]["feed"]["zones"]}
    assert final[replay["lead_zone_id"]]["dominant_hazard"] == replay["hazard"]


def test_replay_list_and_unknown_replay(client):
    listed = client.get("/api/replays").json()["replays"]
    assert [item["id"] for item in listed] == list(replays.SCENARIOS)
    assert client.get("/api/replays/atlantis").status_code == 404


def test_archive_covers_the_history_each_replay_needs():
    for name, scenario in replays.SCENARIOS.items():
        archive = replays.load_archive()[name]
        assert set(archive) == set(scenario.zone_ids)
        for series in archive.values():
            end = scenario.end_time.timestamp()
            assert series["time"][0] <= end - 96 * 3600 and series["time"][-1] >= end
            assert all(len(series[key]) == len(series["time"]) for key in WEATHER_VARIABLES)
