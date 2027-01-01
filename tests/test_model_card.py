import json

from backend import config

CARD = (config.ROOT / "docs" / "MODEL_CARD.md").read_text(encoding="utf-8")
DOCUMENT = json.loads(config.HAZARD_MODELS_PATH.read_text(encoding="utf-8"))
ORDER = ["cyclone", "heatwave", "wildfire", "landslide", "flood"]


def points(low_high: list[float]) -> str:
    return " to ".join(f"{100 * value:+.1f}" for value in low_high)


def test_results_match_the_saved_models():
    """If this fails after retraining, copy the new numbers into the card."""
    for hazard in ORDER:
        test = DOCUMENT["hazards"][hazard]["test"]
        model = test["methods"]["model"]
        caught = {name: level["caught"] for name, level in model["levels"].items()}
        false_alarms = model["levels"]["watch"]["quiet_days_flagged_share"]
        share = round(100 * caught["watch"] / test["events"])
        assert (
            f"| {hazard.capitalize()} | {test['events']:,} | {caught['watch']} ({share}%) | {caught['alert']} "
            f"| {caught['action']} | {100 * false_alarms:.1f}% | {model['auc']:.2f} |"
        ) in CARD
        gap = test["caught_difference_95_percent_range"]
        assert (
            f"| {hazard.capitalize()} | {points(gap['first_model'])} | {points(gap['simple_rule'])} |"
        ) in CARD


def test_every_model_input_is_listed():
    for hazard in ORDER:
        model = DOCUMENT["hazards"][hazard]
        row = next(line for line in CARD.splitlines() if line.startswith(f"| {hazard.capitalize()} | `"))
        assert all(f"`{name}`" in row for name in model["inputs"])
        unused = [n for n, weight in zip(model["inputs"], model.get("weights", [])) if weight == 0]
        assert row.endswith(f"| {', '.join(f'`{name}`' for name in unused) or 'None'} |")


def test_training_period_is_current():
    first, last = (day[:4] for day in DOCUMENT["period"])
    assert f"{first}–{last}" in CARD
