import { alertSections, isConfirmed } from "./alerts.js";
import { HAZARDS, SOURCES, TIERS, api, el, formatTime, hasNoRealWeather, isTooOld, tierFor, wholeScore } from "./api.js";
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
import { hazardIcon, heartIcon } from "./icons.js";
import { stopSpeaking } from "./share.js";

const REFRESH_MS = 5 * 60 * 1000;
const SHORT_LIST = 8;
const SAVED_KEY = "mhews-saved-places";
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
  byId("overview-title").textContent = waiting ? t("What if a disaster struck today?") : isTooOld(state.feed) ? t("These saved scores are too old to use") : hasNoRealWeather(state.feed) ? t("Live weather is unavailable") : headline(zones);
  const saved = feeds.weather.status === "cached_api" ? t(" Live weather is unavailable, so this uses the last saved reading.") : "";
  const sample = feeds.weather.status === "sample_fallback" ? t(" Live weather is unavailable. These are sample values, not real conditions.") : "";
  byId("overview-note").textContent = {
    now: hasNoRealWeather(state.feed) ? t("We cannot show scores without real weather. This page tries again every five minutes. For warnings, check IMD.") : tr`Scores for flood, cyclone, landslide, heat, earthquake and wildfire, updated ${formatTime(feeds.weather.fetched_at ?? state.feed.generated_at)}.${saved}${sample}`,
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

const readSaved = () => {
  try {
    const saved = JSON.parse(localStorage.getItem(SAVED_KEY));
    return new Set(Array.isArray(saved) ? saved : []);
  } catch {
    return new Set();
  }
};

const savedPlaces = readSaved();

const saveButton = (zone) => {
  const button = el("button", { type: "button", class: "save" }, heartIcon());
  const show = () => {
    const isSaved = savedPlaces.has(zone.id);
    button.setAttribute("aria-pressed", String(isSaved));
    button.setAttribute("aria-label", tr`Keep ${zone.name} at the top`);
    button.title = isSaved ? t("Saved. Shown first") : t("Save this place");
  };
  button.addEventListener("click", () => {
    if (!savedPlaces.delete(zone.id)) savedPlaces.add(zone.id);
    try {
      localStorage.setItem(SAVED_KEY, JSON.stringify([...savedPlaces]));
    } catch {}
    show();
  });
  show();
  return button;
};

const ADVICE = { green: t("Nothing unusual"), yellow: t("Follow official updates"), orange: t("Get ready to act"), red: t("Act now to stay safe") };

const placePhoto = (zone, eager = false) =>
  el("img", { class: "photo", src: `photos/${zone.id}.jpg`, alt: "", width: 800, height: 600, loading: eager ? "eager" : "lazy", decoding: "async", onerror() { this.remove(); } });

// Cards are rebuilt on every update. Keeping their photos avoids a flicker.
const cardPhotos = new Map();
const cardPhoto = (zone) => {
  if (!cardPhotos.has(zone.id)) cardPhotos.set(zone.id, placePhoto(zone));
  return cardPhotos.get(zone.id);
};

const renderPlaces = () => {
  const { zones, alerts } = state.feed;
  const alertsFor = (zone) => alerts.filter((alert) => alert.zone_id === zone.id);
  const urgent = (zone) => (alertsFor(zone).length || needsRainCheck(zone) ? 1 : 0);
  const first = (zone) => (savedPlaces.has(zone.id) ? 1 : 0);
  const sorted = [...zones].sort((a, b) => urgent(b) - urgent(a) || first(b) - first(a) || b.display_score - a.display_score);
  const shown = state.showAll ? sorted : sorted.slice(0, SHORT_LIST);
  byId("results-title").textContent = zones.some((zone) => zone.tier !== "green") ? t("Highest risk first") : t("Places we watch");
  byId("queue").replaceChildren(
    ...shown.map((zone) => {
      const own = alertsFor(zone);
      const names = (own.length ? own.slice(0, 2).map((alert) => alert.hazard) : [state.hazard === "all" ? zone.dominant_hazard : state.hazard])
        .map((hazard, index) => (index ? HAZARDS[hazard].toLowerCase() : HAZARDS[hazard]));
      const check = own.length && state.view === "now" ? (own.some(isConfirmed) ? t("confirmed by a field official") : t("not yet confirmed")) : "";
      const concern = [names.join(t(" and ")), check, needsRainCheck(zone) ? t("volunteers report heavy rain") : ""].filter(Boolean).join(", ");
      const score = wholeScore(zone.display_score);
      const fill = el("i");
      fill.style.width = `${Math.max(2, zone.raised ? 100 : score)}%`;
      const open = el("button", { type: "button", class: "open", textContent: zone.name });
      open.addEventListener("click", () => openDrawer(zone.id));
      return el(
        "li",
        { class: `place tier-${zone.tier}` },
        el("div", { class: "frame" }, cardPhoto(zone)),
        el("div", { class: "place-top" }, el("h4", {}, open), el("span", { class: "level" }, el("i"), TIERS[zone.tier].label)),
        el("p", { class: "where", textContent: zone.state === zone.name ? zone.region : zone.state }),
        el("p", { class: "where concern" }, hazardIcon(own[0]?.hazard ?? (state.hazard === "all" ? zone.dominant_hazard : state.hazard)), concern),
        el("p", { class: "score" }, el("b", { textContent: zone.raised ? "!" : score }), zone.raised ? t("raised by an official") : t("out of 100")),
        el("div", { class: "meter" }, fill),
        el("p", { class: "advice-line", textContent: ADVICE[zone.tier] }),
        saveButton(zone),
      );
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
  const hidden = isTooOld(state.feed) || hasNoRealWeather(state.feed);
  document.querySelector(".results").hidden = hidden || (state.view === "whatif" && !state.scenario);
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
  byId("drawer-photo").replaceChildren(placePhoto(zone, true));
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

const renderTests = (tests) => {
  const caught = (test, method) => test.methods[method].levels.watch.caught;
  const rows = Object.entries(tests).map(([hazard, test]) => {
    const share = Math.round((100 * caught(test, "model")) / test.events);
    const fill = el("i");
    fill.style.width = `${share}%`;
    return el(
      "li",
      {},
      hazardIcon(hazard),
      el("div", {}, el("strong", { textContent: HAZARDS[hazard] }), el("span", { textContent: tr`${caught(test, "model")} of ${test.events} caught` })),
      el("div", { class: "meter" }, fill),
      el("b", { textContent: `${share}%` }),
      el("small", { textContent: tr`First version: ${caught(test, "first_model")}. Watching one reading: ${caught(test, "simple_rule")}.` }),
    );
  });
  byId("test-results").replaceChildren(...rows);
};

const loadPhotoCredits = async () => {
  try {
    const credits = await (await fetch("photos/credits.json")).json();
    byId("photo-credits").replaceChildren(
      ...credits.map(({ zone, subject, author, licence, page }) =>
        el("li", {}, `${state.zones.find((item) => item.id === zone)?.name ?? zone}: `, el("a", { href: page, textContent: subject }), `, ${author} (${licence})`)),
    );
  } catch {}
};

const loadMetrics = async () => {
  try {
    const metrics = await api.metrics();
    state.metrics = metrics;
    byId("metrics-note").textContent = metrics.caveat;
    renderTests(metrics.tests);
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
  const chips = Object.entries({ all: t("All hazards"), ...HAZARDS }).map(([name, label]) => {
    const chip = el("button", { type: "button" }, ...(name === "all" ? [] : [hazardIcon(name)]), label);
    chip.setAttribute("aria-pressed", String(name === state.hazard));
    chip.addEventListener("click", () => {
      state.hazard = name;
      chips.forEach((other) => other.setAttribute("aria-pressed", String(other === chip)));
      renderReports();
      showFeed(state.allHazards);
    });
    return chip;
  });
  byId("hazard").replaceChildren(...chips);
  byId("queue-more").addEventListener("click", () => {
    state.showAll = !state.showAll;
    renderPlaces();
  });
  const meanings = { green: t("A usual day."), yellow: t("The most extreme 3 days in 100."), orange: t("The most extreme 1 day in 100."), red: t("The most extreme 3 days in 1,000.") };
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
  addEventListener("mhews-weather", () => {
    if (!state.feed) byId("overview-title").textContent = t("Getting live weather…");
  });
  setUpInstall();
  buildControls();
  applyTheme();

  const replay = createReplay({
    async onStart(data) {
      state.replay = { ...data, index: 0 };
      state.map?.focus(data.frames[0].feed.zones, data.frames.at(-1).time.slice(0, 10));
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
  await Promise.all([show(viewFromAddress()), loadEarthquakes(), loadMetrics(), loadReports(), loadPhotoCredits(), outdoors.load().then(() => state.view === "now" && finder.answer())]);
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
