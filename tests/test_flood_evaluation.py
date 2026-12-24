import pandas as pd

from backend.zones import ZONES
from scripts import evaluate_floods as evaluation


def records(*rows):
    table = pd.DataFrame(rows, columns=["zone", "start", "end"])
    return table.assign(start=pd.to_datetime(table["start"]), end=pd.to_datetime(table["end"]))


def days(values, zone="puri", first="2020-07-01"):
    index = pd.MultiIndex.from_product(
        [[zone], pd.date_range(first, periods=len(values))], names=["zone", "day"]
    )
    return pd.DataFrame({"score": values}, index=index, dtype=float)


def test_every_place_has_a_district():
    assert set(evaluation.DISTRICTS) == {zone.id for zone in ZONES}


def test_close_records_count_as_one_flood_and_long_ones_are_left_out():
    table = evaluation.episodes(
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


def test_days_near_any_record_are_not_quiet():
    quiet = evaluation.label_days(days([0] * 31), records(("puri", "2020-07-10", "2020-07-12")))
    busy = [day.day for (_, day), value in quiet.items() if not value]
    assert busy == list(range(7, 16))


def test_a_flood_is_judged_from_the_day_before_to_its_end():
    table = days([90, 10, 40, 20, 95])
    peaks = evaluation.flood_peaks(table, records(("puri", "2020-07-03", "2020-07-04")))
    assert peaks["score"].tolist() == [40]


def test_quiet_days_get_the_same_two_day_window():
    table = pd.concat([days([5, 60, 10, 0]), days([80, 0], zone="mumbai")])
    peaks = evaluation.two_day_peaks(table)
    assert peaks.loc["puri", "score"].tolist() == [5, 60, 60, 10]
    assert peaks.loc["mumbai", "score"].tolist() == [80, 80]


def test_neighbouring_flagged_days_are_one_alarm_per_place():
    flagged = pd.concat([days([1, 1, 0, 1]), days([1, 0], zone="mumbai")])["score"] > 0
    assert evaluation.alarm_runs(flagged) == 3
