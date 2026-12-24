import { isConfirmed } from "./alerts.js";
import { HAZARDS, TIERS, api, el, tierFor } from "./api.js";
import { inIndia, nearestZone } from "./reports.js";

const KEY = "mhews-area";
const FAR_KM = 60;
const ORDER = ["green", "yellow", "orange", "red"];
const byId = (id) => document.getElementById(id);

const MEANING = {
  green: "Today's scores show nothing unusual here.",
  yellow: "Conditions could turn risky.",
  orange: "Conditions are risky.",
  red: "Conditions are dangerous.",
};

const raisedBy = (zone, alerts) => {
  const alert = alerts.find(isConfirmed);
  return alert.source === "rain_gauge"
    ? `An official measured ${zone.local_rain.rain_mm} mm of rain in 24 hours. The main concern is ${HAZARDS[alert.hazard].toLowerCase()}.`
    : `An official has reported this hazard here: ${HAZARDS[alert.hazard].toLowerCase()}.`;
};

const clock = (time) => new Date(time).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric" });

const outlook = ({ points }, current) => {
  const worst = points.reduce((best, point) => (point.composite > best.composite ? point : best));
  const tier = tierFor(worst.composite);
  if (ORDER.indexOf(tier) > ORDER.indexOf(current)) return `It may reach ${TIERS[tier].label} around ${clock(worst.time)}.`;
  if (current === "green") return "The scores stay normal for the next 24 hours.";
  return "The scores do not rise further in the next 24 hours.";
};

export const createFinder = ({ zones, getFeed, onOpen, outdoors }) => {
  const select = byId("area");
  let distance = null;
  let request = 0;

  const remember = (id) => {
    try {
      localStorage.setItem(KEY, id);
    } catch {}
  };

  const answer = async () => {
    const turn = ++request;
    const feed = getFeed();
    const zone = feed.zones.find((item) => item.id === select.value);
    if (!zone) {
      byId("area-answer").replaceChildren();
      return;
    }
    const { tier } = zone;
    const alerts = feed.alerts.filter((alert) => alert.zone_id === zone.id);
    const next = el("p", { textContent: "Checking the next 24 hours…" });
    const more = el("button", { type: "button", class: "link", textContent: `See details for ${zone.name}` });
    more.addEventListener("click", () => onOpen(zone.id));
    byId("area-answer").replaceChildren(
      el(
        "div",
        { class: `answer tier-${tier}` },
        el("p", { class: "answer-level", textContent: TIERS[tier].label }),
        el("p", { textContent: zone.raised ? raisedBy(zone, alerts) : `${MEANING[tier]}${tier === "green" ? "" : ` The main concern is ${HAZARDS[zone.dominant_hazard].toLowerCase()}.`}` }),
        ...(alerts.length ? [el("p", { class: "do" }, el("strong", { textContent: "What to do: " }), alerts[0].advice)] : []),
        next,
        ...(tier === "green" ? [el("p", { class: "note" }, "Normal does not mean safe. In a test, our flood scores missed more than half of real floods. ", el("a", { href: "#data", textContent: "See the test" }))] : []),
        ...outdoors.summary(zone.id),
        ...(distance > FAR_KM ? [el("p", { class: "note", textContent: `${zone.name} is the nearest place we watch, but it is ${distance} km from you. This may not match your area.` })] : []),
        more,
      ),
    );
    try {
      const forecast = await api.forecast(zone.id);
      if (turn !== request) return;
      next.textContent = zone.raised ? "The 24-hour forecast does not include what the official reported, so stay alert." : outlook(forecast, tier);
    } catch {
      if (turn === request) next.textContent = "The 24-hour outlook is not available.";
    }
  };

  select.replaceChildren(
    new Option("Choose a place", ""),
    ...[...zones].sort((a, b) => a.name.localeCompare(b.name)).map((zone) => new Option(zone.name === zone.state ? zone.name : `${zone.name}, ${zone.state}`, zone.id)),
  );
  try {
    select.value = localStorage.getItem(KEY) ?? "";
  } catch {}
  if (select.selectedIndex < 0) select.value = "";
  select.addEventListener("change", () => {
    distance = null;
    remember(select.value);
    if (select.value) outdoors.choose(select.value);
    answer();
  });
  if (select.value) outdoors.choose(select.value);

  byId("area-locate").addEventListener("click", () => {
    const say = (textContent) => byId("area-answer").replaceChildren(el("p", { class: "note", textContent }));
    if (!navigator.geolocation) {
      say("This browser cannot share a location. Choose a place instead.");
      return;
    }
    say("Finding your location…");
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        if (!inIndia(coords)) {
          say("Your location is outside India. Choose a place instead.");
          return;
        }
        const nearest = nearestZone(zones, coords.latitude, coords.longitude);
        select.value = nearest.zone.id;
        distance = nearest.distance;
        outdoors.choose(nearest.zone.id);
        answer();
      },
      () => say("Your location is not available. Choose a place instead."),
      { timeout: 10000 },
    );
  });

  return {
    answer,
    choose(id) {
      select.value = id;
      distance = null;
      remember(id);
    },
  };
};
