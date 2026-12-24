import { alertSections, isConfirmed } from "./alerts.js";
import { HAZARDS, SOURCES, TIERS, api, el, formatTime, isTooOld, tierFor, wholeScore } from "./api.js";
import { drawTrajectory } from "./charts.js";
import { createFinder } from "./finder.js";
import { createMap, reportPin } from "./map.js";
import { createOutdoors } from "./outdoors.js";
import { createQueue } from "./queue.js";
import { createReplay } from "./replay.js";
import { createReports } from "./reports.js";
import { createSimulator } from "./simulator.js";
import { createSituationReport } from "./sitrep.js";
import { fullStop, language, switchLanguage, t, tr } from "./i18n.js";
import { hazardIcon } from "./icons.js";
import { stopSpeaking } from "./share.js";

const REFRESH_MS = 5 * 60 * 1000;
const SHORT_LIST = 5;
const VIEWS = ["now", "outside", "past", "whatif", "about", "data", "terms", "privacy"];
const PAGES = ["outside", "about", "data", "terms", "privacy"];
const byId = (id) => document.getElementById(id);
const state = { view: null, hazard: "all", scenario: null, live: null, allHazards: null, feed: null, map: null, drawerForecast: null, request: 0, replay: null, earthquakes: null, metrics: null, zones: [], reports: [], showAll: false };
const drawer = byId("drawer");
let finder = null;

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
  byId("theme-toggle").textContent = isDark() ? t("Light mode") : t("Dark mode");
  if (drawer.open && state.drawerForecast) renderDrawerChart();
};

const zoneById = (id) => state.feed.zones.find((zone) => zone.id === id);

const listNames = (zones) => {
  const names = zones.map((zone) => zone.name);
  return names.length === 1 ? names[0] : tr`${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
};

const headline = (zones) => {
  for (const [tier, one, many] of [["red", t("needs to act"), t("need to act")], ["orange", t("is on alert"), t("are on alert")], ["yellow", t("is on watch"), t("are on watch")]]) {
    const found = zones.filter((zone) => zone.tier === tier);
    if (found.length) return `${found.length <= 2 ? listNames(found) : tr`${found.length} places`} ${found.length === 1 ? one : many}`;
  }
  return state.hazard === "all"
    ? tr`All ${zones.length} places are at normal risk`
    : tr`All ${zones.length} places are at normal ${HAZARDS[state.hazard].toLowerCase()} risk`;
};

const renderLead = () => {
  const { feeds, zones } = state.feed;
  const waiting = state.view === "whatif" && !state.scenario;
  byId("overview-title").textContent = waiting ? t("What if a disaster struck today?") : isTooOld(state.feed) ? t("These saved scores are too old to use") : headline(zones);
  const saved = feeds.weather.status === "cached_api" ? t(" Live weather is unavailable, so this uses the last saved reading.") : "";
  const sample = feeds.weather.status === "sample_fallback" ? t(" Live weather is unavailable. These are sample values, not real conditions.") : "";
  byId("overview-note").textContent = {
    now: tr`Scores for flood, cyclone, landslide, heat, earthquake and wildfire, updated ${formatTime(feeds.weather.fetched_at ?? state.feed.generated_at)}.${saved}${sample}`,
    past: t("Move through the 24 hours before a real disaster and see how the risk scores changed."),
    whatif: t("Pick an event to see which places would be hit hardest."),
  }[state.view];
  const savedAt = state.feed.saved_at;
  byId("offline").hidden = !savedAt || state.view === "past";
  if (savedAt) byId("offline").textContent = tr`No connection. These scores were saved on ${formatTime(savedAt)} and may be out of date.`;
  const label = byId("map-label");
  label.hidden = !state.replay && !state.scenario;
  label.textContent = state.replay ? t("Past event, not happening now") : t("Imaginary scenario, not real conditions");
};

const renderKey = () => {
  const count = (tier) => state.feed.zones.filter((zone) => zone.tier === tier).length;
  const tiers = Object.entries(TIERS).map(([tier, { label }]) => el("li", { class: `tier-${tier}` }, el("i"), `${label} `, el("b", { textContent: count(tier) })));
  const kinds = new Set(state.view !== "now" ? [] : visibleReports().map((report) => (report.queued ? "queued" : report.status === "confirmed" ? "confirmed" : "unverified")));
  const names = { confirmed: t("Official report"), unverified: t("Citizen report"), queued: t("Waiting to send") };
  byId("key").replaceChildren(...tiers, ...[...kinds].map((kind) => el("li", {}, reportPin(null, kind), names[kind])));
};

const renderPlaces = () => {
  const { zones, alerts } = state.feed;
  const alertsFor = (zone) => alerts.filter((alert) => alert.zone_id === zone.id);
  const urgent = (zone) => (alertsFor(zone).length || needsRainCheck(zone) ? 1 : 0);
  const sorted = [...zones].sort((a, b) => urgent(b) - urgent(a) || b.display_score - a.display_score);
  const shown = state.showAll ? sorted : sorted.slice(0, SHORT_LIST);
  byId("results-title").textContent = zones.some((zone) => zone.tier !== "green") ? t("Highest risk first") : t("Places we watch");
  byId("queue").replaceChildren(
    ...shown.map((zone) => {
      const own = alertsFor(zone);
      const concern = own.length ? own.slice(0, 2).map((alert, index) => (index ? HAZARDS[alert.hazard].toLowerCase() : HAZARDS[alert.hazard])).join(t(" and ")) : zone.tier === "green" ? "" : HAZARDS[zone.dominant_hazard];
      const check = own.length && state.view === "now" ? (own.some(isConfirmed) ? t("confirmed by a field official") : t("not yet confirmed")) : "";
      const detail = [concern, check, needsRainCheck(zone) ? t("volunteers report heavy rain") : ""].filter(Boolean).join(", ") || zone.state;
      const button = el(
        "button",
        { type: "button" },
        el("span", {}, zone.name, el("small", {}, ...(own.length || zone.tier !== "green" ? [hazardIcon(own[0]?.hazard ?? zone.dominant_hazard)] : []), detail)),
        el("span", { class: `level tier-${zone.tier}` }, el("i"), TIERS[zone.tier].label),
      );
      button.addEventListener("click", () => openDrawer(zone.id));
      return el("li", {}, button);
    }),
  );
  byId("queue-more").hidden = sorted.length <= SHORT_LIST;
  byId("queue-more").textContent = state.showAll ? t("Show fewer") : tr`Show all ${sorted.length} places`;
};

// A place is never shown below the level of an alert that an official confirmed.
const TIER_ORDER = Object.keys(TIERS);
const raiseConfirmed = (feed) => ({
  ...feed,
  zones: feed.zones.map((zone) => {
    const levels = feed.alerts.filter((alert) => alert.zone_id === zone.id && isConfirmed(alert)).map((alert) => TIER_ORDER.indexOf(alert.tier));
    const level = Math.max(-1, ...levels);
    return level > TIER_ORDER.indexOf(zone.tier) ? { ...zone, tier: TIER_ORDER[level], raised: true } : zone;
  }),
});

// Volunteers measured enough rain to matter, but no official has checked it.
const needsRainCheck = ({ local_rain: rain, scores }) =>
  Boolean(rain) && !rain.official && Object.entries(rain.scores).some(([hazard, score]) => score >= 50 && tierFor(score) !== tierFor(scores[hazard]));

const projectFrame = (feed) => {
  const all = state.hazard === "all";
  const alerts = feed.alerts.filter((alert) => all || alert.hazard === state.hazard);
  const zones = feed.zones
    .map((zone) => (all ? zone : { ...zone, display_score: zone.scores[state.hazard], tier: tierFor(zone.scores[state.hazard]) }))
    .sort((a, b) => b.display_score - a.display_score);
  return raiseConfirmed({ ...feed, zones, alerts });
};

const visibleReports = () => {
  const queued = queue.items().filter((item) => item.kind !== "rain").map((item) => ({ ...item, queued: true, has_photo: Boolean(item.photo) }));
  return [...state.reports, ...queued].filter((report) => state.hazard === "all" || report.hazard === state.hazard);
};

const renderReports = () => {
  state.map?.renderReports(state.view === "now" ? visibleReports() : []);
  if (state.feed) renderKey();
};

const loadReports = async () => {
  try {
    state.reports = (await api.reports()).reports;
  } catch {}
  renderReports();
};

const render = () => {
  const assumptions = state.feed.assumptions ?? [];
  byId("assumptions-box").hidden = !assumptions.length;
  byId("assumptions").replaceChildren(...assumptions.map((text) => el("li", { textContent: text })));
  byId("feeds").textContent = [[t("Weather"), state.feed.feeds.weather], [t("Earthquakes"), state.feed.feeds.earthquakes]]
    .map(([name, feed]) => `${name}: ${SOURCES[feed.status].toLowerCase()}${feed.fetched_at ? tr`, ${formatTime(feed.fetched_at)} IST` : ""}`)
    .join(`${fullStop} `);
  renderLead();
  renderKey();
  renderPlaces();
  const hidden = isTooOld(state.feed);
  document.querySelector(".results").hidden = hidden;
  byId("key").hidden = hidden;
  state.map?.render(hidden ? [] : state.feed.zones);
  if (state.view === "now") finder?.answer();
};

const showFeed = (feed) => {
  state.allHazards = raiseConfirmed(feed);
  state.feed = projectFrame(feed);
  render();
};

const loadFeed = async () => {
  const request = ++state.request;
  if (state.replay) {
    showFeed(state.replay.frames[state.replay.index].feed);
    return;
  }
  try {
    const feed = state.scenario
      ? await api.simulate(state.scenario)
      : await api.zones("all");
    if (request !== state.request) return;
    if (!state.scenario) state.live = feed;
    showFeed(feed);
    showError("");
  } catch (error) {
    if (request === state.request) showError(tr`Could not update the scores. ${error.message}.`);
  }
};

const topHazard = (zoneId) => (state.hazard === "all" ? zoneById(zoneId)?.dominant_hazard : state.hazard);

const replayForecast = (zoneId) => ({
  zone_id: zoneId,
  points: state.replay.frames.map(({ time, feed }) => {
    const { scores, composite } = feed.zones.find((zone) => zone.id === zoneId);
    return { time, scores, composite };
  }),
});

const renderDrawerChart = () =>
  drawTrajectory("drawer-chart", state.drawerForecast, topHazard(state.drawerForecast.zone_id));

const rainSection = (zone) => {
  const rain = zone.local_rain;
  if (!rain) return [];
  const who = rain.official ? t("An official measured") : rain.readings === 1 ? t("One volunteer measured") : tr`${rain.readings} volunteers measured about`;
  const model = rain.model_rain_mm === null ? "" : tr` The weather model says ${Math.round(rain.model_rain_mm)} mm.`;
  const [hazard, score] = Object.entries(rain.scores).sort((a, b) => b[1] - a[1])[0];
  const meaning = needsRainCheck(zone)
    ? [el("p", {}, el("strong", { textContent: tr`If this is right, ${HAZARDS[hazard].toLowerCase()} risk is at ${TIERS[tierFor(score)].label}.` }), t(" An official needs to check it."))]
    : [];
  return [el("h3", { textContent: t("Rain measured on the ground") }), el("p", { textContent: tr`${who} ${rain.rain_mm} mm in 24 hours.${model}` }), ...meaning];
};

const openDrawer = async (zoneId) => {
  const zone = zoneById(zoneId);
  const { tier } = state.allHazards.zones.find((item) => item.id === zoneId);
  const alerts = state.allHazards.alerts.filter((alert) => alert.zone_id === zoneId);
  byId("drawer-title").textContent = zone.name;
  byId("drawer-place").textContent = zone.state === zone.name ? zone.region : zone.state;
  const bars = Object.entries(zone.scores)
    .sort((a, b) => b[1] - a[1])
    .map(([hazard, score]) => {
      const fill = el("i");
      fill.style.width = `${score}%`;
      return el("div", { class: `bar-row tier-${tierFor(score)}` }, el("span", {}, hazardIcon(hazard), HAZARDS[hazard]), el("div", { class: "track" }, fill), el("b", { textContent: wholeScore(score) }));
    });
  const rows = Object.values(zone.inputs).map((input) =>
    el("tr", {}, el("td", { textContent: input.label }), el("td", { textContent: input.value === "unavailable" ? t("unavailable") : `${input.value} ${input.unit === "0–1" ? "" : input.unit === "days" ? t("days") : input.unit}` }), el("td", { textContent: SOURCES[input.source] })),
  );
  const forecastNote = el("p", { class: "note", textContent: "Loading…" });
  const context = state.feed.simulated ? t("Imaginary scenario, not real conditions") : state.replay ? tr`Past event, ${formatTime(state.feed.generated_at)} IST` : "";
  byId("drawer-body").replaceChildren(
    ...(context ? [el("p", { class: "context", textContent: context })] : []),
    el("p", { class: `verdict tier-${tier}` }, el("i"), el("span", {}, el("strong", { textContent: TIERS[tier].label }), tr`${zone.raised ? t(" Raised by an official. Model score") : t(" Overall risk")} ${wholeScore(zone.composite)} out of 100`)),
    ...(zone.advisory ? [el("p", { class: "advisory", textContent: zone.advisory })] : []),
    ...alertSections(alerts, async () => {
      await loadFeed();
      openDrawer(zoneId);
    }, state.view === "now"),
    ...rainSection(zone),
    el("h3", { textContent: t("Risk by hazard, out of 100") }),
    ...bars,
    el("h3", { textContent: state.replay ? t("The 24 hours before") : t("Next 24 hours") }),
    forecastNote,
    el("div", { class: "chart" }, el("canvas", { id: "drawer-chart" })),
    el("details", {}, el("summary", { textContent: t("All readings and where they come from") }), el("div", { class: "scroll" }, el("table", {}, el("tbody", {}, ...rows)))),
  );
  state.drawerForecast = null;
  if (!drawer.open) drawer.showModal();
  drawer.scrollTop = 0;
  if (state.replay) {
    state.drawerForecast = replayForecast(zoneId);
    forecastNote.textContent = t("Archive weather, scored by today's models.");
    renderDrawerChart();
    return;
  }
  try {
    const forecast = await api.forecast(zoneId);
    if (!forecastNote.isConnected) return;
    state.drawerForecast = forecast;
    forecastNote.textContent = tr`${state.feed.simulated ? t("Based on real conditions, not the scenario. ") : ""}Earthquakes cannot be forecast, so that score stays the same.`;
    renderDrawerChart();
  } catch (error) {
    forecastNote.textContent = tr`Could not load the forecast. ${error.message}.`;
  }
};

const loadEarthquakes = async () => {
  try {
    const feed = await api.earthquakes();
    state.earthquakes = feed;
    byId("quakes-note").textContent = tr`${SOURCES[feed.source_status]} data, last 7 days, India and nearby regions. ${feed.note}`;
    byId("quakes").replaceChildren(
      ...feed.events.slice(0, 6).map((event) =>
        el(
          "li",
          {},
          el("strong", { textContent: event.magnitude.toFixed(1) }),
          el("span", {}, event.place, el("small", { textContent: tr`${formatTime(event.time)} IST, ${Math.round(event.nearest_zone_km)} km from ${state.zones.find((zone) => zone.id === event.nearest_zone_id)?.name ?? event.nearest_zone_id}` })),
        ),
      ),
    );
  } catch (error) {
    byId("quakes-note").textContent = tr`Could not load earthquakes. ${error.message}.`;
  }
};

const renderFloodTest = (test) => {
  const row = (tag, ...cells) => el("tr", {}, ...cells.map((textContent) => el(tag, { textContent })));
  const watch = (method) => test.methods[method].levels.watch;
  const figures = (name, method) => row("td", name, tr`${watch(method).floods_caught} of ${test.test_floods}`, `${(watch(method).quiet_days_flagged_share * 100).toFixed(1)}%`);
  byId("flood-test-summary").textContent = tr`The flood model learned from ${test.training_floods} recorded floods from 2018 to 2021. We then tested it on ${test.test_floods} floods from 2022 and 2023 that it had never seen. Each method was set to raise about the same number of false alarms.`;
  byId("flood-test").replaceChildren(
    el("thead", {}, row("th", t("Method"), t("Floods caught"), t("Quiet days flagged"))),
    el("tbody", {}, figures(t("Flood model on this site"), "new"), figures(t("Our first model, trained on synthetic data"), "old"), figures(t("Rain in 24 hours, nothing else"), "rain")),
  );
  byId("flood-test-meaning").textContent = t("The new model is clearly better than our first one, and about as good as watching rain alone. It still misses more than half of recorded floods, so Normal does not mean safe.");
};

const loadMetrics = async () => {
  try {
    const metrics = await api.metrics();
    state.metrics = metrics;
    byId("metrics-note").textContent = metrics.caveat;
    renderFloodTest(metrics.flood_test);
    byId("metrics").replaceChildren(
      ...Object.entries(metrics.hazards).map(([hazard, values]) =>
        values.method === "ml"
          ? el("tr", {}, el("td", { textContent: HAZARDS[hazard] }), ...["recall", "precision", "f1", "roc_auc"].map((key) => el("td", { textContent: values[key].toFixed(2) })))
          : el("tr", {}, el("td", { textContent: HAZARDS[hazard] }), el("td", { colSpan: 4, textContent: t("Follows rules, predicts nothing") })),
      ),
    );
  } catch (error) {
    byId("metrics-note").textContent = tr`Could not load model metrics. ${error.message}.`;
  }
};

const queue = createQueue({
  onChange: () => renderReports(),
  onSent: () => Promise.all([loadReports(), state.replay ? null : loadFeed()]),
});

const buildControls = () => {
  const hazard = byId("hazard");
  hazard.replaceChildren(new Option(t("all hazards"), "all"), ...Object.entries(HAZARDS).map(([value, label]) => new Option(label.toLowerCase(), value)));
  hazard.addEventListener("change", () => {
    state.hazard = hazard.value;
    renderReports();
    showFeed(state.allHazards);
  });
  byId("queue-more").addEventListener("click", () => {
    state.showAll = !state.showAll;
    renderPlaces();
  });
  const meanings = { green: t("Nothing unusual."), yellow: t("Follow official updates."), orange: t("Get ready to act."), red: t("Act now to stay safe.") };
  byId("levels").replaceChildren(
    ...Object.entries(TIERS).map(([tier, { label, range }]) => el("li", { class: `tier-${tier}` }, el("strong", { textContent: label }), el("span", { textContent: range }), el("p", { textContent: meanings[tier] }))),
  );
  byId("language").textContent = language === "hi" ? "English" : "हिन्दी";
  byId("language").lang = language === "hi" ? "en" : "hi";
  byId("language").addEventListener("click", switchLanguage);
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
};

const setUpInstall = () => {
  let prompt = null;
  addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    prompt = event;
    byId("install").hidden = false;
  });
  byId("install").addEventListener("click", async () => {
    await prompt.prompt();
    byId("install").hidden = true;
  });
  addEventListener("appinstalled", () => { byId("install").hidden = true; });
  navigator.serviceWorker?.register("sw.js").catch(() => {});
};

const start = async () => {
  setUpInstall();
  buildControls();
  applyTheme();

  const replay = createReplay({
    async onStart(data) {
      state.replay = { ...data, index: 0 };
      state.map?.focus(data.frames[0].feed.zones);
      await loadFeed();
    },
    onStep(index) {
      state.replay.index = index;
      loadFeed();
    },
    onExit() {
      state.replay = null;
    },
  });
  const simulator = createSimulator((scenario) => {
    state.scenario = scenario;
    return loadFeed();
  });

  const show = async (view) => {
    if (view === state.view) return;
    const left = state.view;
    state.view = view;
    state.showAll = false;
    if (left === "past") replay.exit();
    simulator.clear();
    state.scenario = null;
    for (const link of byId("nav").children) {
      if (link.hash === `#${view}`) {
        link.setAttribute("aria-current", "page");
        byId("nav").scrollLeft = link.offsetLeft - byId("nav").offsetLeft - 60;
      } else link.removeAttribute("aria-current");
    }
    for (const name of ["now", "past", "whatif"]) byId(`view-${name}`).hidden = name !== view;
    byId("page-live").hidden = PAGES.includes(view);
    for (const page of PAGES) byId(`page-${page}`).hidden = view !== page;
    stopSpeaking();
    document.querySelectorAll("dialog[open]").forEach((dialog) => dialog.close());
    if (left) scrollTo(0, 0);
    state.map?.focus(null);
    renderReports();
    // Show the last live scores at once, so a past or imaginary event never stays on screen.
    if (state.live) showFeed(state.live);
    if (view === "past") await replay.startFirst();
    else await loadFeed();
  };
  const viewFromAddress = () => (VIEWS.includes(location.hash.slice(1)) ? location.hash.slice(1) : "now");

  state.view = "now";
  const [metadata] = await Promise.all([api.metadata().catch(() => null), loadFeed(), replay.load()]);
  state.map = createMap(openDrawer);
  if (!state.feed) return;
  state.zones = state.feed.zones;
  const outdoors = createOutdoors({ zones: state.zones, onArea: (id) => finder.choose(id) });
  finder = createFinder({ zones: state.zones, getFeed: () => state.allHazards, onOpen: openDrawer, outdoors });
  simulator.setZones(state.zones);
  createReports({ zones: state.zones, settings: metadata?.map, officialEnabled: metadata?.official_reports_enabled ?? true, queue });
  createSituationReport(state);
  state.view = null;
  addEventListener("hashchange", () => (!location.hash || VIEWS.includes(location.hash.slice(1))) && show(viewFromAddress()));
  await Promise.all([show(viewFromAddress()), loadEarthquakes(), loadMetrics(), loadReports(), outdoors.load().then(() => state.view === "now" && finder.answer())]);
  queue.sync();

  setInterval(() => {
    if (document.hidden) return;
    outdoors.load();
    if (state.scenario || state.replay) return;
    loadFeed();
    loadEarthquakes();
    loadReports();
  }, REFRESH_MS);
};

start().catch((error) => showError(tr`The page could not start. ${error.message}.`));
