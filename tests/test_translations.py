import json
import re
from html.parser import HTMLParser

import pytest

from backend import alerts, config, data_sources, outdoors, replays, schemas, services
from backend.zones import ZONES

READS_AS_TEXT = re.compile(r"[A-Za-z]{2}")
SAME_IN_HINDI = {"(CC BY 4.0)", "(CC BY-NC 4.0)"}


def template_end(source: str, start: int) -> tuple[str, int]:
    """Read a template literal and number its inserted values, as tr does."""
    text, count, position = "", 0, start
    while source[position] != "`":
        if source.startswith("${", position):
            text += f"{{{count}}}"
            count += 1
            depth, position = 1, position + 2
            while depth:
                if source[position] == "`":
                    _, position = template_end(source, position + 1)
                    continue
                depth += {"{": 1, "}": -1}.get(source[position], 0)
                position += 1
            continue
        text += source[position]
        position += 1
    return text, position + 1


def script_sentences() -> set[str]:
    found = set()
    for path in config.FRONTEND.glob("*.js"):
        if path.name == "i18n.js":
            continue
        source = path.read_text(encoding="utf-8")
        found |= {json.loads(match) for match in re.findall(r'\bt\(("(?:[^"\\]|\\.)*")\)', source)}
        for match in re.finditer(r"\btr`", source):
            found.add(template_end(source, match.end())[0])
    return found


class PageText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.skipped: list[str] = []
        self.found: set[str] = set()

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        self.found.add(values.get("aria-label") or "")
        if self.skipped or tag in ("script", "style") or "data-keep" in values:
            if tag not in ("path", "circle", "br", "input", "link", "meta"):
                self.skipped.append(tag)

    def handle_endtag(self, tag):
        if self.skipped and self.skipped[-1] == tag:
            self.skipped.pop()

    def handle_data(self, data):
        if not self.skipped:
            self.found.add(re.sub(r"\s+", " ", data))


def server_sentences() -> set[str]:
    everything = schemas.SimulationRequest(
        rainfall_24h_mm=1, temperature_c=1, wind_speed_kmh=1, soil_moisture=0.1, seismic_magnitude=5
    ).model_dump(exclude={"hazard", "zone_ids"})
    main = (config.BACKEND / "main.py").read_text(encoding="utf-8")
    hazards = (config.BACKEND / "hazards.py").read_text(encoding="utf-8")
    english = alerts.load_messages()["en"]
    return {
        *(value for zone in ZONES for value in (zone.name, zone.state, zone.region)),
        *(value for item in replays.SCENARIOS.values() for value in (item.title, item.summary)),
        *replays.LIMITS,
        *outdoors.NOTES,
        *services.simulation_assumptions(everything),
        *services.simulation_assumptions({"rainfall_24h_mm": 1}),
        *(label for label, _, _ in services.INPUT_DETAILS.values()),
        "Seismic zone",
        "Scenario magnitude",
        config.DISCLAIMER,
        config.MODEL_CAVEAT,
        *re.findall(r'"(Possible tsunami source[^"]*)"', hazards),
        *re.findall(r'HTTPException\(\d+, "([^"]+)"\)', main),
        "Observed events only. This feed does not predict earthquakes.",
        "No live or cached feed is available. These are historical samples and do not affect scores.",
        *(f"{hazard} {stage}" for hazard in english["hazards"].values() for stage in english["stages"].values()),
        *alerts.CAP_URGENCY.values(),
        *alerts.CAP_SEVERITY.values(),
        "Possible",
        "Observed",
    }


def needed() -> set[str]:
    page = PageText()
    page.feed((config.FRONTEND / "index.html").read_text(encoding="utf-8"))
    sentences = {text.strip() for text in page.found | script_sentences() | server_sentences()}
    plain = {text for text in sentences if READS_AS_TEXT.search(re.sub(r"\{\d+\}", "", text))}
    return plain - SAME_IN_HINDI


@pytest.fixture(scope="module")
def hindi() -> dict[str, str]:
    return json.loads((config.FRONTEND / "hi.json").read_text(encoding="utf-8"))


def test_every_sentence_has_a_hindi_version(hindi):
    assert sorted(needed() - set(hindi)) == []


def test_no_unused_translations(hindi):
    assert sorted(set(hindi) - needed()) == []


def test_inserted_values_are_kept(hindi):
    for english, translated in hindi.items():
        assert set(re.findall(r"\{\d+\}", english)) == set(re.findall(r"\{\d+\}", translated)), english


def test_place_and_hazard_names_match_the_alert_messages(hindi):
    messages = alerts.load_messages()
    for zone in ZONES:
        assert hindi[zone.name] == messages["hi"]["zones"][zone.id]
    for hazard, name in messages["en"]["hazards"].items():
        assert hindi[name] == messages["hi"]["hazards"][hazard]


def test_sample_events_are_the_only_untranslated_server_text():
    assert all(event["place"].startswith("SAMPLE") for event in data_sources.SAMPLE_EARTHQUAKES)
