import { HAZARDS, SOURCES, TIERS, api, el, formatTime, tierFor } from "./api.js";
import { drawDominant, drawTrajectory } from "./charts.js";
import { createMap } from "./map.js";
import { createSimulator } from "./simulator.js";

const REFRESH_MS = 5 * 60 * 1000;
const byId = (id) => document.getElementById(id);
const state = { hazard: "all", scenario: null, feed: null, map: null, zoneId: null, forecast: null, drawerForecast: null, request: 0 };
const drawer = byId("drawer");

const showError = (message) => {
  byId("error").textContent = message || "";
  byId("error").hidden = !message;
};

const tierBadge = (tier) => el("span", { class: `tier-${tier}` }, el("i", { class: "dot" }), TIERS[tier].label);

const isDark = () => {
  const chosen = document.documentElement.dataset.theme;
  return chosen ? chosen === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
};

const applyTheme = () => {
  document.documentElement.toggleAttribute("data-dark-map", isDark());
  byId("theme-toggle").textContent = isDark() ? "Light mode" : "Dark mode";
  if (state.feed) render();
  if (state.forecast) renderTrajectory();
  if (drawer.open && state.drawerForecast) renderDrawerChart();
};

const zoneById = (id) => state.feed.zones.find((zone) => zone.id === id);

const renderFeeds = () => {
  const names = { weather: "Weather", earthquakes: "Earthquakes" };
  const items = Object.entries(state.feed.feeds).map(([key, feed]) => {
    const when = feed.fetched_at ? ` · ${formatTime(feed.fetched_at)}` : "";
    return el("span", { textContent: `${names[key]}: ${SOURCES[feed.status]}${when}` });
  });
  byId("feeds").replaceChildren(...items);
};

const renderCards = () => {
  const { summary } = state.feed;
  const top = zoneById(summary.highest_zone_id);
  const card = (value, ...label) => el("div", { class: "card" }, el("b", { textContent: value }), el("span", {}, ...label));
  byId("cards").replaceChildren(
    card(Math.round(top.display_score), `Highest: ${top.name}`),
    card(Math.round(summary.average_score), "National average"),
    ...["red", "orange", "yellow", "green"].map((tier) => card(summary.tier_counts[tier], tierBadge(tier))),
  );
};

const renderQueue = () => {
  byId("queue-note").textContent =
    state.hazard === "all" ? "Sorted by composite risk, highest first" : `Sorted by ${HAZARDS[state.hazard].toLowerCase()} risk, highest first`;
  byId("queue").replaceChildren(
    ...state.feed.zones.map((zone, position) => {
      const change = zone.affected ? ` (${zone.delta >= 0 ? "+" : "−"}${Math.abs(Math.round(zone.delta))} composite)` : "";
      const button = el(
        "button",
        { type: "button" },
        el("span", { textContent: position + 1 }),
        el("span", {}, zone.name, el("small", { textContent: `${zone.state} · ${HAZARDS[zone.dominant_hazard]}${change}` })),
        el("span", { class: "score" }, String(Math.round(zone.display_score)), el("small", {}, tierBadge(zone.tier))),
      );
      button.addEventListener("click", () => openDrawer(zone.id));
      return el("li", {}, button);
    }),
  );
};

const render = () => {
  const simulated = state.feed.simulated;
  byId("sim-banner").hidden = !simulated;
  byId("assumptions").replaceChildren(...(state.feed.assumptions ?? []).map((text) => el("li", { textContent: text })));
  renderFeeds();
  renderCards();
  renderQueue();
  state.map?.render(state.feed.zones);
  drawDominant(state.feed.summary.dominant_hazard_counts);
};

const loadFeed = async () => {
  const request = ++state.request;
  try {
    const feed = state.scenario
      ? await api.simulate({ ...state.scenario, hazard: state.hazard })
      : await api.zones(state.hazard);
    if (request !== state.request) return;
    state.feed = feed;
    render();
    showError("");
  } catch (error) {
    if (request === state.request) showError(`Could not update risk scores. ${error.message}.`);
  }
};

const topHazard = (zoneId) => (state.hazard === "all" ? zoneById(zoneId).dominant_hazard : state.hazard);

const renderTrajectory = () => {
  drawTrajectory("trajectory-chart", state.forecast, topHazard(state.forecast.zone_id));
  byId("trajectory-note").textContent = state.scenario
    ? "Uses current conditions. The scenario is not applied here."
    : `${SOURCES[state.forecast.source_status]} weather data, times in IST`;
};

const loadTrajectory = async () => {
  const zoneId = state.zoneId;
  try {
    const forecast = await api.forecast(zoneId);
    if (zoneId !== state.zoneId) return;
    state.forecast = forecast;
    renderTrajectory();
  } catch (error) {
    byId("trajectory-note").textContent = `Could not load the forecast. ${error.message}.`;
  }
};

const renderDrawerChart = () =>
  drawTrajectory("drawer-chart", state.drawerForecast, topHazard(state.drawerForecast.zone_id));

const openDrawer = async (zoneId) => {
  const zone = zoneById(zoneId);
  byId("drawer-title").textContent = zone.name;
  byId("drawer-place").textContent = `${zone.state} · ${zone.region} · Seismic zone ${zone.seismic_zone}`;
  const compositeTier = tierFor(zone.composite);
  const bars = Object.entries(zone.scores)
    .sort((a, b) => b[1] - a[1])
    .map(([hazard, score]) => {
      const fill = el("i");
      fill.style.width = `${score}%`;
      return el("div", { class: `bar tier-${tierFor(score)}` }, HAZARDS[hazard], el("div", { class: "track" }, fill), el("b", { textContent: Math.round(score) }));
    });
  const rows = Object.values(zone.inputs).map((input) =>
    el("tr", {}, el("td", { textContent: input.label }), el("td", { textContent: `${input.value} ${input.unit === "0–1" ? "" : input.unit}` }), el("td", { textContent: SOURCES[input.source] })),
  );
  const forecastNote = el("p", { class: "note", textContent: "Loading forecast…" });
  byId("drawer-body").replaceChildren(
    ...(state.feed.simulated ? [el("p", {}, el("strong", { textContent: "Simulated scenario" }))] : []),
    el("p", { class: "verdict" }, `Composite risk ${Math.round(zone.composite)} · `, tierBadge(compositeTier)),
    ...(zone.advisory ? [el("p", { class: "advisory", textContent: zone.advisory })] : []),
    el("h3", { textContent: "Risk by hazard" }),
    ...bars,
    el("h3", { textContent: "Next 24 hours" }),
    forecastNote,
    el("div", { class: "chart" }, el("canvas", { id: "drawer-chart" })),
    el("h3", { textContent: "Inputs and their sources" }),
    el("div", { class: "scroll" }, el("table", {}, el("tbody", {}, ...rows))),
  );
  state.drawerForecast = null;
  if (!drawer.open) drawer.showModal();
  drawer.scrollTop = 0;
  try {
    const forecast = await api.forecast(zoneId);
    if (!forecastNote.isConnected) return;
    state.drawerForecast = forecast;
    forecastNote.textContent = state.feed.simulated ? `Uses current conditions, not the scenario. ${forecast.note}` : forecast.note;
    renderDrawerChart();
  } catch (error) {
    forecastNote.textContent = `Could not load the forecast. ${error.message}.`;
  }
};

const loadEarthquakes = async () => {
  try {
    const feed = await api.earthquakes();
    byId("quakes-note").textContent = `${SOURCES[feed.source_status]} data, last 7 days, India and nearby regions. ${feed.note}`;
    byId("quakes").replaceChildren(
      ...feed.events.slice(0, 6).map((event) =>
        el(
          "li",
          {},
          el("strong", { textContent: `M${event.magnitude.toFixed(1)}` }),
          el("span", {}, event.place, el("small", { textContent: `${formatTime(event.time)} IST · ${Math.round(event.depth_km)} km deep · ${Math.round(event.nearest_zone_km)} km from ${state.feed ? zoneById(event.nearest_zone_id).name : event.nearest_zone_id}` })),
        ),
      ),
    );
  } catch (error) {
    byId("quakes-note").textContent = `Could not load earthquakes. ${error.message}.`;
  }
};

const loadMetrics = async () => {
  try {
    const metrics = await api.metrics();
    byId("metrics-note").textContent = metrics.caveat;
    byId("metrics").replaceChildren(
      ...Object.entries(metrics.hazards).map(([hazard, values]) =>
        values.method === "ml"
          ? el("tr", {}, el("td", { textContent: HAZARDS[hazard] }), ...["recall", "precision", "f1", "roc_auc"].map((key) => el("td", { textContent: values[key].toFixed(2) })))
          : el("tr", {}, el("td", { textContent: HAZARDS[hazard] }), el("td", { colSpan: 4, textContent: "Rule-based, not a prediction" })),
      ),
    );
  } catch (error) {
    byId("metrics-note").textContent = `Could not load model metrics. ${error.message}.`;
  }
};

const buildPills = () => {
  const buttons = Object.entries({ all: "All", ...HAZARDS }).map(([hazard, label]) => {
    const button = el("button", { type: "button", textContent: label });
    button.setAttribute("aria-pressed", String(hazard === state.hazard));
    button.addEventListener("click", async () => {
      state.hazard = hazard;
      buttons.forEach((other) => other.setAttribute("aria-pressed", String(other === button)));
      await loadFeed();
      if (state.forecast) renderTrajectory();
    });
    return button;
  });
  byId("pills").replaceChildren(...buttons);
};

const start = async () => {
  buildPills();
  byId("legend").replaceChildren(
    ...Object.entries(TIERS).map(([tier, { range }]) => el("li", {}, tierBadge(tier), ` ${range}`)),
  );
  byId("theme-toggle").addEventListener("click", () => {
    const theme = isDark() ? "light" : "dark";
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem("mhews-theme", theme);
    } catch {}
    applyTheme();
  });
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyTheme);
  byId("drawer-close").addEventListener("click", () => drawer.close());
  drawer.addEventListener("click", (event) => event.target === drawer && drawer.close());
  applyTheme();

  const simulator = createSimulator(async (scenario) => {
    state.scenario = scenario;
    await loadFeed();
    if (state.forecast) renderTrajectory();
  });
  byId("banner-reset").addEventListener("click", simulator.reset);

  const [metadata] = await Promise.all([api.metadata().catch(() => null), loadFeed()]);
  if (metadata) state.map = createMap(metadata.map, openDrawer);
  if (!state.feed) return;
  state.map?.render(state.feed.zones);
  simulator.setZones(state.feed.zones);

  const select = byId("trajectory-zone");
  select.replaceChildren(...[...state.feed.zones].sort((a, b) => a.name.localeCompare(b.name)).map((zone) => new Option(zone.name, zone.id)));
  state.zoneId = select.value = state.feed.summary.highest_zone_id;
  select.addEventListener("change", () => {
    state.zoneId = select.value;
    loadTrajectory();
  });
  await Promise.all([loadTrajectory(), loadEarthquakes(), loadMetrics()]);

  setInterval(() => {
    if (state.scenario || document.hidden) return;
    loadFeed();
    loadTrajectory();
    loadEarthquakes();
  }, REFRESH_MS);
};

start().catch((error) => showError(`The dashboard could not start. ${error.message}.`));
