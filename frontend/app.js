import { HAZARDS, SOURCES, TIERS, api, el, formatTime, tierFor, wholeScore } from "./api.js";
import { createAlerts } from "./alerts.js";
import { drawDominant, drawTrajectory } from "./charts.js";
import { createMap, reportPin } from "./map.js";
import { createQueue } from "./queue.js";
import { createReplay } from "./replay.js";
import { createReports } from "./reports.js";
import { createSimulator } from "./simulator.js";
import { createSituationReport } from "./sitrep.js";

const REFRESH_MS = 5 * 60 * 1000;
const byId = (id) => document.getElementById(id);
const state = { hazard: "all", scenario: null, feed: null, map: null, zoneId: null, forecast: null, drawerForecast: null, request: 0, replay: null, earthquakes: null, metrics: null, zones: [], reports: [], showReports: true };
const alertFeed = createAlerts();
const drawer = byId("drawer");

const showError = (message) => {
  byId("error").textContent = message || "";
  byId("error").hidden = !message;
};

const isDark = () => {
  const chosen = document.documentElement.dataset.theme;
  return chosen ? chosen === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
};

const applyTheme = () => {
  document.documentElement.toggleAttribute("data-dark-map", isDark());
  byId("theme-toggle").setAttribute("aria-label", isDark() ? "Switch to light mode" : "Switch to dark mode");
  byId("theme-toggle").title = isDark() ? "Light mode" : "Dark mode";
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

const headline = (counts, total) => {
  const hazard = state.hazard === "all" ? "" : `${HAZARDS[state.hazard].toLowerCase()} `;
  const zones = (count) => `${count} ${count === 1 ? "zone" : "zones"}`;
  const suffix = hazard ? ` for ${hazard.trim()}` : "";
  if (counts.red) return `${zones(counts.red)} ${counts.red === 1 ? "needs" : "need"} action${suffix}`;
  if (counts.orange) return `${zones(counts.orange)} on alert${suffix}`;
  if (counts.yellow) return `${zones(counts.yellow)} to watch${suffix}`;
  return `All ${total} zones are at normal ${hazard}risk`;
};

const renderSummary = () => {
  const { summary, zones } = state.feed;
  const top = zoneById(summary.highest_zone_id);
  const order = ["red", "orange", "yellow", "green"];
  byId("overview-title").textContent = headline(summary.tier_counts, zones.length);
  byId("overview-note").textContent = `Highest is ${top.name} at ${wholeScore(top.display_score)}. ${state.replay ? "Scenario" : "National"} average ${Math.round(summary.average_score)}.`;
  byId("cells").replaceChildren(...zones.map((zone) => el("i", { class: `tier-${zone.tier}`, title: `${zone.name}: ${wholeScore(zone.display_score)}` })));
  byId("cells").setAttribute("aria-label", order.map((tier) => `${TIERS[tier].label}: ${summary.tier_counts[tier]}`).join(", "));
  byId("tiers").replaceChildren(
    ...order.map((tier) => el("div", { class: `tier-${tier}` }, el("dt", {}, TIERS[tier].label, el("small", { textContent: TIERS[tier].range })), el("dd", { textContent: summary.tier_counts[tier] }))),
  );
};

const renderQueue = () => {
  byId("queue-note").textContent =
    state.hazard === "all" ? "Sorted by composite risk, highest first" : `Sorted by ${HAZARDS[state.hazard].toLowerCase()} risk, highest first`;
  byId("queue").replaceChildren(
    ...state.feed.zones.map((zone) => {
      const change = zone.affected ? ` (${zone.delta >= 0 ? "+" : "−"}${Math.abs(Math.round(zone.delta))} composite)` : "";
      const button = el(
        "button",
        { type: "button" },
        el("span", { class: `mark tier-${zone.tier}`, textContent: wholeScore(zone.display_score) }),
        el("span", {}, zone.name, el("small", { textContent: `${zone.state} · ${HAZARDS[zone.dominant_hazard]}${change}` })),
        el("span", { class: "level", textContent: TIERS[zone.tier].label }),
      );
      button.addEventListener("click", () => openDrawer(zone.id));
      return el("li", {}, button);
    }),
  );
};

const projectFrame = (feed) => {
  if (state.hazard === "all") return feed;
  const zones = feed.zones
    .map((zone) => ({ ...zone, display_score: zone.scores[state.hazard], tier: tierFor(zone.scores[state.hazard]) }))
    .sort((a, b) => b.display_score - a.display_score);
  const tierCounts = Object.fromEntries(Object.keys(TIERS).map((tier) => [tier, zones.filter((zone) => zone.tier === tier).length]));
  const average = zones.reduce((sum, zone) => sum + zone.display_score, 0) / zones.length;
  return {
    ...feed,
    zones,
    alerts: feed.alerts.filter((alert) => alert.hazard === state.hazard),
    summary: { ...feed.summary, average_score: average, highest_zone_id: zones[0].id, tier_counts: tierCounts },
  };
};

const renderReports = () => {
  const queued = queue.items().map((item) => ({ ...item, queued: true, has_photo: Boolean(item.photo) }));
  const reports = [...state.reports, ...queued].filter((report) => state.hazard === "all" || report.hazard === state.hazard);
  state.map?.renderReports(state.showReports && !state.replay ? reports : []);
  byId("report-legend").hidden = Boolean(state.replay);
};

const loadReports = async () => {
  try {
    state.reports = (await api.reports()).reports;
  } catch {}
  renderReports();
};

const render = () => {
  const simulated = state.feed.simulated;
  byId("sim-banner").hidden = !simulated && !state.replay;
  byId("banner-title").textContent = state.replay ? "Historical replay" : "Simulated scenario";
  byId("banner-text").textContent = state.replay
    ? `${state.replay.title}. These are past conditions, not current ones.`
    : "These scores are hypothetical, not current conditions.";
  byId("banner-reset").textContent = state.replay ? "Exit replay" : "Reset to current conditions";
  byId("trajectory-title").textContent = state.replay ? "The 24 hours before, in" : "Next 24 hours in";
  byId("alerts-count").textContent = state.feed.alerts.length;
  byId("assumptions").replaceChildren(...(state.feed.assumptions ?? []).map((text) => el("li", { textContent: text })));
  renderFeeds();
  renderSummary();
  renderQueue();
  state.map?.render(state.feed.zones);
  drawDominant(state.feed.summary.dominant_hazard_counts);
  alertFeed.render(state.feed.alerts, state.replay ? "replay" : simulated ? "simulated" : "live");
};

const loadFeed = async () => {
  if (state.replay) {
    state.feed = projectFrame(state.replay.frames[state.replay.index].feed);
    render();
    return;
  }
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

const topHazard = (zoneId) => (state.hazard === "all" ? zoneById(zoneId)?.dominant_hazard : state.hazard);

const renderTrajectory = () => {
  drawTrajectory("trajectory-chart", state.forecast, topHazard(state.forecast.zone_id));
  byId("trajectory-note").textContent = state.replay
    ? "Archive weather for the 24 hours before the event, times in IST"
    : state.scenario
    ? "Uses current conditions. The scenario is not applied here."
    : `${SOURCES[state.forecast.source_status]} weather data, times in IST`;
};

const replayForecast = (zoneId) => ({
  zone_id: zoneId,
  points: state.replay.frames.map(({ time, feed }) => {
    const { scores, composite } = feed.zones.find((zone) => zone.id === zoneId);
    return { time, scores, composite };
  }),
});

const setTrajectoryZones = (zones, selected) => {
  const select = byId("trajectory-zone");
  select.replaceChildren(...[...zones].sort((a, b) => a.name.localeCompare(b.name)).map((zone) => new Option(zone.name, zone.id)));
  state.zoneId = select.value = selected;
};

const loadTrajectory = async () => {
  const zoneId = state.zoneId;
  if (state.replay) {
    state.forecast = replayForecast(zoneId);
    renderTrajectory();
    return;
  }
  try {
    const forecast = await api.forecast(zoneId);
    if (zoneId !== state.zoneId || state.replay) return;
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
      return el("div", { class: `bar-row tier-${tierFor(score)}` }, HAZARDS[hazard], el("div", { class: "track" }, fill), el("b", { textContent: wholeScore(score) }));
    });
  const rows = Object.values(zone.inputs).map((input) =>
    el("tr", {}, el("td", { textContent: input.label }), el("td", { textContent: `${input.value} ${input.unit === "0–1" ? "" : input.unit}` }), el("td", { textContent: SOURCES[input.source] })),
  );
  const forecastNote = el("p", { class: "note", textContent: "Loading forecast…" });
  byId("drawer-body").replaceChildren(
    ...(state.feed.simulated ? [el("p", {}, el("strong", { textContent: "Simulated scenario" }))] : []),
    ...(state.replay ? [el("p", {}, el("strong", { textContent: `Historical replay, ${formatTime(state.feed.generated_at)} IST` }))] : []),
    el("p", { class: "verdict" }, el("span", { class: `mark tier-${compositeTier}`, textContent: wholeScore(zone.composite) }), `${TIERS[compositeTier].label}. Composite risk out of 100.`),
    ...(zone.advisory ? [el("p", { class: "advisory", textContent: zone.advisory })] : []),
    el("h3", { textContent: "Risk by hazard" }),
    ...bars,
    el("h3", { textContent: state.replay ? "24 hours before the event" : "Next 24 hours" }),
    forecastNote,
    el("div", { class: "chart" }, el("canvas", { id: "drawer-chart" })),
    el("h3", { textContent: "Inputs and their sources" }),
    el("div", { class: "scroll" }, el("table", {}, el("tbody", {}, ...rows))),
  );
  state.drawerForecast = null;
  if (!drawer.open) drawer.showModal();
  drawer.scrollTop = 0;
  if (state.replay) {
    state.drawerForecast = replayForecast(zoneId);
    forecastNote.textContent = "Archive weather, scored by the current models.";
    renderDrawerChart();
    return;
  }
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
    state.earthquakes = feed;
    byId("quakes-note").textContent = `${SOURCES[feed.source_status]} data, last 7 days, India and nearby regions. ${feed.note}`;
    byId("quakes").replaceChildren(
      ...feed.events.slice(0, 6).map((event) =>
        el(
          "li",
          {},
          el("strong", { textContent: `M${event.magnitude.toFixed(1)}` }),
          el("span", {}, event.place, el("small", { textContent: `${formatTime(event.time)} IST · ${Math.round(event.depth_km)} km deep · ${Math.round(event.nearest_zone_km)} km from ${state.zones.find((zone) => zone.id === event.nearest_zone_id)?.name ?? event.nearest_zone_id}` })),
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
    state.metrics = metrics;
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
      renderReports();
      await loadFeed();
      if (state.forecast) renderTrajectory();
    });
    return button;
  });
  byId("pills").replaceChildren(...buttons);
};

const buildReportLegend = () => {
  const toggle = el("input", { type: "checkbox", checked: true });
  toggle.addEventListener("change", () => {
    state.showReports = toggle.checked;
    renderReports();
  });
  const entry = (kind, label) => el("span", {}, reportPin(null, kind), label);
  byId("report-legend").replaceChildren(
    el("label", { class: "check" }, toggle, "Show field reports"),
    entry("confirmed", "Official"),
    entry("unverified", "Citizen"),
    entry("queued", "Waiting to send"),
  );
};

const queue = createQueue({
  onChange: () => renderReports(),
  onSent: () => Promise.all([loadReports(), state.replay ? null : loadFeed()]),
});

const setUpTabs = () => {
  const tabs = [...byId("tabs").children];
  const show = (chosen) => {
    for (const tab of tabs) {
      const active = tab === chosen;
      tab.setAttribute("aria-selected", String(active));
      tab.tabIndex = active ? 0 : -1;
      byId(tab.getAttribute("aria-controls")).hidden = !active;
    }
  };
  for (const [index, tab] of tabs.entries()) {
    tab.addEventListener("click", () => show(tab));
    tab.addEventListener("keydown", (event) => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (!step) return;
      const next = tabs[(index + step + tabs.length) % tabs.length];
      show(next);
      next.focus();
    });
  }
};

const start = async () => {
  buildPills();
  buildReportLegend();
  setUpTabs();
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

  const replay = createReplay({
    async onStart(data) {
      simulator.clear();
      state.request += 1;
      state.scenario = null;
      state.replay = { ...data, index: 0 };
      const { zones } = data.frames[0].feed;
      setTrajectoryZones(zones, data.lead_zone_id);
      state.map?.focus(zones);
      renderReports();
      await loadFeed();
      await loadTrajectory();
    },
    onStep(index) {
      state.replay.index = index;
      loadFeed();
    },
    onExit() {
      state.replay = null;
      setTrajectoryZones(state.zones, state.zones[0].id);
      state.map?.focus(null);
      renderReports();
    },
  });

  const simulator = createSimulator(async (scenario) => {
    if (state.replay) {
      replay.exit();
      loadTrajectory();
    }
    state.scenario = scenario;
    await loadFeed();
    if (state.forecast) renderTrajectory();
  });
  const returnToLive = () => simulator.reset();
  byId("replay-exit").addEventListener("click", returnToLive);
  byId("banner-reset").addEventListener("click", returnToLive);

  const [metadata] = await Promise.all([api.metadata().catch(() => null), loadFeed()]);
  if (metadata) state.map = createMap(openDrawer);
  if (!state.feed) return;
  state.map?.render(state.feed.zones);
  state.zones = state.feed.zones;
  simulator.setZones(state.zones);
  createReports({ zones: state.zones, settings: metadata?.map, officialEnabled: metadata?.official_reports_enabled ?? true, queue });
  createSituationReport(state);
  replay.load();

  const select = byId("trajectory-zone");
  setTrajectoryZones(state.zones, state.feed.summary.highest_zone_id);
  select.addEventListener("change", () => {
    state.zoneId = select.value;
    loadTrajectory();
  });
  await Promise.all([loadTrajectory(), loadEarthquakes(), loadMetrics(), loadReports()]);
  queue.sync();

  setInterval(() => {
    if (state.scenario || state.replay || document.hidden) return;
    loadFeed();
    loadTrajectory();
    loadEarthquakes();
    loadReports();
  }, REFRESH_MS);
};

start().catch((error) => showError(`The dashboard could not start. ${error.message}.`));
