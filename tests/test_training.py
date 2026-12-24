import numpy as np
import pandas as pd
import pytest

from backend.hazard_models import linear_predictor, tree_predictor
from backend.zones import ZONES
from scripts import hazard_data, train_models


def records(*rows):
    table = pd.DataFrame(rows, columns=["zone", "start", "end"])
    return table.assign(start=pd.to_datetime(table["start"]), end=pd.to_datetime(table["end"]))


def days(values, zone="puri", first="2020-07-01"):
    index = pd.MultiIndex.from_product(
        [[zone], pd.date_range(first, periods=len(values))], names=["zone", "day"]
    )
    return pd.DataFrame({"score": values}, index=index, dtype=float)


def test_every_place_has_a_district_and_real_inputs():
    assert set(hazard_data.DISTRICTS) == {zone.id for zone in ZONES}
    assert set(hazard_data.STATIONS) <= {zone.id for zone in ZONES}


def test_close_records_count_once_and_long_ones_are_left_out():
    table = hazard_data.join_records(
        records(
            ("puri", "2020-07-01", "2020-07-01"),
            ("puri", "2020-07-03", "2020-07-04"),
            ("puri", "2020-07-10", "2020-07-10"),
            ("mumbai", "2020-07-04", "2020-07-04"),
            ("puri", "2020-08-01", "2020-08-20"),
        )
    )
    assert len(table) == 3
    joined = table[table["zone"] == "puri"].iloc[0]
    assert (joined["start"].day, joined["end"].day) == (1, 4)


def test_days_near_an_event_or_without_a_reading_are_not_quiet():
    case = {
        "not_quiet": records(("puri", "2020-07-03", "2020-07-04")),
        "only": records(("puri", "2020-07-01", "2020-07-05")),
    }
    quiet = train_models.quiet_days(days([0] * 6).index, case)
    assert quiet.tolist() == [True, True, False, False, True, False]


def test_events_and_quiet_days_get_the_same_window():
    table = days([90, 10, 40, 20, 95])
    event = records(("puri", "2020-07-03", "2020-07-03"))
    assert train_models.event_peaks(table, event, 1)["score"].tolist() == [40]
    assert train_models.windows(table, 1)["score"].tolist() == [90, 90, 40, 40, 95]
    assert train_models.windows(table, 0)["score"].tolist() == [90, 10, 40, 20, 95]


@pytest.fixture(scope="module")
def example():
    rng = np.random.default_rng(1)
    table = pd.DataFrame({"rain_24h_mm": rng.exponential(30, 4000), "humidity_pct": rng.uniform(5, 100, 4000)})
    chance = 1 / (1 + np.exp(-(table["rain_24h_mm"] / 20 - table["humidity_pct"] / 25)))
    return table, (rng.random(4000) < chance).to_numpy(float), {"rain_24h_mm": 1, "humidity_pct": -1}


def test_weights_keep_their_direction(example):
    table, labels, signs = example
    model = train_models.fit(table, labels, signs)
    assert model["weights"][0] > 0 > model["weights"][1]
    wrong = train_models.fit(table, labels, {"rain_24h_mm": -1, "humidity_pct": 1})
    assert wrong["weights"] == [0, 0]
    low, high = linear_predictor(model, np.array([[0.0, 90], [200, 10]]))
    assert low < high


def test_exported_trees_give_the_same_answer(example):
    table, labels, signs = example
    model = train_models.fit_trees(table, labels, signs)
    exported = train_models.as_arrays(train_models.export_trees(model, table, list(signs)))
    ours = tree_predictor(exported, table.to_numpy())
    assert ours == pytest.approx(model.decision_function(table.to_numpy()), abs=0.02)
