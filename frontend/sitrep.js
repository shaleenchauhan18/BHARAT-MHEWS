import { HAZARDS, SEVERITIES, SOURCES, TIERS, el, formatTime, tierFor, wholeScore } from "./api.js";
import { locale, t, tr } from "./i18n.js";

const QUEUE_LIMIT = 10;
const REPORT_LIMIT = 5;
const EARTHQUAKE_LIMIT = 4;
const DESCRIPTION_LIMIT = 110;
const REPORT_DAYS = 7;
const byId = (id) => document.getElementById(id);

const shorten = (text) => (text.length > DESCRIPTION_LIMIT ? `${text.slice(0, DESCRIPTION_LIMIT - 1)}…` : text);
const tierLabel = (tier) => el("span", { class: `tier-${tier}` }, el("i", { class: "dot" }), TIERS[tier].label);
const section = (title, ...children) => el("section", {}, el("h2", { textContent: title }), ...children);
const note = (textContent) => el("p", { class: "note", textContent });

const table = (headings, rows, numeric = []) => {
  const cell = (tag) => (content, index) => el(tag, { class: numeric.includes(index) ? "number" : "" }, content);
  return el(
    "table",
    {},
    el("thead", {}, el("tr", {}, ...headings.map(cell("th")))),
    el("tbody", {}, ...rows.map((row) => el("tr", {}, ...row.map(cell("td"))))),
  );
};

const withOfficialRain = (zone) => {
  if (!zone.local_rain?.official) return zone;
  const scores = { ...zone.scores };
  for (const [hazard, score] of Object.entries(zone.local_rain.scores)) scores[hazard] = Math.max(scores[hazard], score);
  const [first, second] = Object.values(scores).sort((a, b) => b - a);
  const dominant = Object.keys(scores).reduce((best, hazard) => (scores[hazard] > scores[best] ? hazard : best));
  return { ...zone, scores, composite: first + (0.15 * second * (100 - first)) / 100, dominant_hazard: dominant };
};

const zoneScores = (zones, hazard, tier) =>
  zones
    .filter((zone) => tierFor(zone.scores[hazard]) === tier)
    .sort((a, b) => b.scores[hazard] - a.scores[hazard])
    .map((zone) => `${zone.name} ${wholeScore(zone.scores[hazard])}`)
    .join(", ") || t("None");

const hazardSection = (zones) => {
  const active = Object.keys(HAZARDS).filter((hazard) => zones.some((zone) => zone.scores[hazard] >= 50));
  const quiet = Object.keys(HAZARDS).filter((hazard) => !active.includes(hazard)).map((hazard) => HAZARDS[hazard]);
  return section(
    t("Red and Orange zones by hazard"),
    ...(active.length
      ? [table([t("Hazard"), el("span", {}, t("Red: "), tierLabel("red")), el("span", {}, t("Orange: "), tierLabel("orange"))], active.map((hazard) => [HAZARDS[hazard], zoneScores(zones, hazard, "red"), zoneScores(zones, hazard, "orange")]))]
      : []),
    note(active.length ? (quiet.length ? tr`No Red or Orange zones for: ${quiet.join(", ")}.` : "") : t("No zone is Red or Orange for any single hazard.")),
  );
};

const queueSection = (zones) =>
  section(
    t("Emergency priority queue"),
    table(
      ["#", t("Zone"), t("Composite"), t("Tier"), t("Main hazard")],
      zones.slice(0, QUEUE_LIMIT).map((zone, index) => [
        String(index + 1),
        zone.name === zone.state ? zone.name : `${zone.name}, ${zone.state}`,
        String(wholeScore(zone.composite)),
        tierLabel(tierFor(zone.composite)),
        `${HAZARDS[zone.dominant_hazard]} (${wholeScore(zone.scores[zone.dominant_hazard])})`,
      ]),
      [2],
    ),
    ...(zones.length > QUEUE_LIMIT ? [note(tr`Top ${QUEUE_LIMIT} of ${zones.length} zones, by composite risk.`)] : []),
  );

const weatherSection = (zones, feed) => {
  const highest = (key, label, unit) => {
    const known = zones.filter((zone) => typeof zone.inputs[key].value === "number");
    if (!known.length) return tr`${label}: unavailable`;
    const top = known.reduce((best, zone) => (zone.inputs[key].value > best.inputs[key].value ? zone : best));
    return tr`${label}: ${top.inputs[key].value} ${unit} at ${top.name}`;
  };
  const { status, fetched_at: fetched } = feed.feeds.weather;
  const lines = [
    highest("rain_24h_mm", t("Most rain in 24h"), "mm"),
    highest("temperature_c", t("Highest temperature"), "°C"),
    highest("wind_gust_kmh", t("Strongest gust"), "km/h"),
    ...zones.filter((zone) => zone.local_rain).slice(0, 4).map(({ name, local_rain: rain }) => tr`Rain measured at ${name}: ${rain.rain_mm} mm in 24h, ${rain.official ? t("official") : t("volunteers, not checked")}`),
  ];
  return section(t("Weather notes"), note(tr`${SOURCES[status]} data, Open-Meteo${fetched ? tr`, ${formatTime(fetched)} IST` : ""}${feed.simulated ? t(", with scenario values applied") : ""}`), el("ul", {}, ...lines.map((textContent) => el("li", { textContent }))));
};

const seismicSection = (zones, earthquakes) => {
  if (!earthquakes) return section(t("Seismic notes"), note(t("The earthquake feed is unavailable.")));
  const ids = new Set(zones.map((zone) => zone.id));
  const events = earthquakes.events.filter((event) => ids.has(event.nearest_zone_id));
  const strongest = [...events].sort((a, b) => b.magnitude - a.magnitude).slice(0, EARTHQUAKE_LIMIT);
  const advisories = zones.filter((zone) => zone.advisory).map((zone) => `${zone.name}: ${zone.advisory}`);
  const sample = earthquakes.source_status === "sample_fallback";
  const lines = strongest.map((event) => tr`M${event.magnitude.toFixed(1)}, ${event.place}, ${formatTime(event.time)} IST`);
  return section(
    t("Seismic notes"),
    note(sample ? t("Sample data: historical events, not recent ones") : tr`${SOURCES[earthquakes.source_status]} data, USGS, last 7 days. ${events.length} ${events.length === 1 ? t("event") : t("events")} nearest to these zones${events.length > 1 ? t(", strongest first") : ""}.`),
    el("ul", {}, ...[...advisories, ...lines].map((textContent) => el("li", { textContent }))),
  );
};

const reportsSection = (zones, reports) => {
  const ids = new Set(zones.map((zone) => zone.id));
  const oldest = Date.now() - REPORT_DAYS * 86400000;
  const recent = reports
    .filter((report) => ids.has(report.zone_id) && new Date(report.observed_at) >= oldest)
    .sort((a, b) => (b.status === "confirmed") - (a.status === "confirmed") || new Date(b.observed_at) - new Date(a.observed_at));
  const title = tr`Field reports, last ${REPORT_DAYS} days`;
  if (!recent.length) return section(title, note(t("No reports for this area.")));
  const confirmed = recent.filter((report) => report.status === "confirmed").length;
  const names = new Map(zones.map((zone) => [zone.id, zone.name]));
  return section(
    title,
    table(
      [t("Zone"), t("Hazard"), t("Report"), t("Observed (IST)"), t("Status")],
      recent.slice(0, REPORT_LIMIT).map((report) => [
        names.get(report.zone_id),
        `${HAZARDS[report.hazard]}, ${SEVERITIES[report.severity].toLowerCase()}`,
        el("span", { class: "free-text", textContent: shorten(report.description) }),
        formatTime(report.observed_at),
        report.status === "confirmed" ? t("Confirmed by official") : t("Unverified citizen"),
      ]),
    ),
    note(tr`${recent.length} in total: ${confirmed} from officials, ${recent.length - confirmed} unverified from citizens.${recent.length > REPORT_LIMIT ? tr` Showing ${REPORT_LIMIT}.` : ""}`),
  );
};

const metricsSection = (metrics) => {
  if (!metrics) return section(t("Model metrics"), note(t("Model metrics are unavailable.")));
  return section(
    t("Model metrics"),
    table(
      [t("Hazard"), t("Recall"), t("Precision"), "F1", t("ROC AUC")],
      Object.entries(metrics.hazards).map(([hazard, values]) =>
        values.method === "ml"
          ? [HAZARDS[hazard], ...["recall", "precision", "f1", "roc_auc"].map((key) => values[key].toFixed(2))]
          : [HAZARDS[hazard], t("Rules"), "–", "–", "–"]),
      [1, 2, 3, 4],
    ),
    note(tr`${metrics.caveat} In that test the flood model reached Watch for ${metrics.flood_test.methods.new.levels.watch.floods_caught} of ${metrics.flood_test.test_floods} floods.`),
  );
};

const modeOf = (state) => {
  if (state.replay) return tr`HISTORICAL REPLAY: ${state.replay.title}, conditions at ${formatTime(state.feed.generated_at)} IST. Not current. Live earthquakes and field reports are left out.`;
  if (state.feed.simulated) return t("SIMULATED SCENARIO: hypothetical scores, not current conditions. Live earthquakes and field reports are left out.");
  return null;
};

export const createSituationReport = (state) => {
  const dialog = byId("sitrep-dialog");
  const scope = byId("sitrep-scope");
  let pageTitle = document.title;

  const zonesFor = (area) =>
    state.feed.zones.filter((zone) => !area || zone.state === area).map(withOfficialRain).sort((a, b) => b.composite - a.composite);

  const describe = () => {
    const count = zonesFor(scope.value).length;
    const mode = modeOf(state);
    byId("sitrep-note").textContent = count
      ? tr`${mode ?? t("Live conditions.")} Covers ${count} monitoring ${count === 1 ? t("zone") : t("zones")}. In the print window, choose "Save as PDF".`
      : t("The current replay has no zones in this state. Choose another area.");
    byId("sitrep-form").querySelector("button").disabled = !count;
  };

  const build = () => {
    if (!zonesFor(scope.value).length) scope.value = "";
    const area = scope.value || t("All India");
    const zones = zonesFor(scope.value);
    const mode = modeOf(state);
    const counts = Object.keys(TIERS).reverse().map((tier) =>
      el("div", { class: `tier-${tier}` }, el("b", { textContent: zones.filter((zone) => tierFor(zone.composite) === tier).length }), ` ${TIERS[tier].label}`));
    const now = new Date();
    byId("sitrep").replaceChildren(
      el(
        "header",
        {},
        el("div", {}, el("h1", { textContent: t("Situation report") }), el("strong", { textContent: tr`${area} · ${scope.value ? t("State") : t("National")} brief` })),
        el("p", {}, el("strong", { textContent: "Bharat-MHEWS" }), el("br"), tr`Generated ${now.toLocaleString(locale, { timeZone: "Asia/Kolkata", dateStyle: "long", timeStyle: "short" })} IST`),
      ),
      ...(mode ? [el("p", { class: "mode", textContent: mode })] : []),
      el("p", { class: "disclaimer", textContent: state.feed.disclaimer }),
      el("div", { class: "totals" }, ...counts),
      hazardSection(zones),
      queueSection(zones),
      el("div", { class: "columns" }, weatherSection(zones, state.feed), ...(mode ? [] : [seismicSection(zones, state.earthquakes)])),
      ...(mode ? [] : [reportsSection(zones, state.reports)]),
      metricsSection(state.metrics),
    );
    pageTitle = document.title;
    const date = now.toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
    const kind = state.replay ? "replay-" : state.feed.simulated ? "simulated-" : "";
    document.title = `bharat-mhews-${kind}situation-report-${area.toLowerCase().replace(/[^\p{L}\p{M}]+/gu, "-")}-${date}`;
  };

  const states = [...new Set(state.zones.map((zone) => zone.state))].sort();
  scope.replaceChildren(new Option(t("All India"), ""), ...states.map((name) => new Option(name, name)));
  scope.addEventListener("change", describe);
  byId("sitrep-open").disabled = false;
  byId("sitrep-open").addEventListener("click", () => {
    describe();
    dialog.showModal();
  });
  byId("sitrep-close").addEventListener("click", () => dialog.close());
  byId("sitrep-form").addEventListener("submit", (event) => {
    event.preventDefault();
    dialog.close();
    print();
  });
  addEventListener("beforeprint", build);
  addEventListener("afterprint", () => {
    document.title = pageTitle;
  });
};
