import { isConfirmed } from "./alerts.js";
import { HAZARDS, TIERS, api, el, formatTime, hasNoRealWeather, isTooOld, tierFor } from "./api.js";
import { inIndia, nearestZone } from "./reports.js";
import { language, locale, t, tr } from "./i18n.js";
import { hazardIcon } from "./icons.js";
import { placeMessage, shareRow, stopSpeaking } from "./share.js";

const KEY = "mhews-area";
const FAR_KM = 60;
const ORDER = ["green", "yellow", "orange", "red"];
const byId = (id) => document.getElementById(id);

const MEANING = {
  green: t("Today's scores show nothing unusual here."),
  yellow: t("Conditions could turn risky."),
  orange: t("Conditions are risky."),
  red: t("Conditions are dangerous."),
};

const raisedBy = (zone, alerts) => {
  const alert = alerts.find(isConfirmed);
  return alert.source === "rain_gauge"
    ? tr`An official measured ${zone.local_rain.rain_mm} mm of rain in 24 hours. The main concern is ${HAZARDS[alert.hazard].toLowerCase()}.`
    : tr`An official has reported this hazard here: ${HAZARDS[alert.hazard].toLowerCase()}.`;
};

const clock = (time) => new Date(time).toLocaleTimeString(locale, { timeZone: "Asia/Kolkata", hour: "numeric" });

const outlook = ({ points }, current) => {
  const worst = points.reduce((best, point) => (point.composite > best.composite ? point : best));
  const tier = tierFor(worst.composite);
  if (ORDER.indexOf(tier) > ORDER.indexOf(current)) return tr`It may reach ${TIERS[tier].label} around ${clock(worst.time)}.`;
  if (current === "green") return t("The scores stay normal for the next 24 hours.");
  return t("The scores do not rise further in the next 24 hours.");
};

// Links make sense on screen but not when read aloud.
const spokenText = (line) => [...line.childNodes].filter((node) => node.nodeName !== "A").map((node) => node.textContent).join("").trim();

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
    stopSpeaking();
    if (hasNoRealWeather(feed)) {
      byId("area-answer").replaceChildren(el("p", { class: "note", textContent: t("There is no live weather for this area right now. Check IMD for warnings.") }));
      return;
    }
    if (isTooOld(feed)) {
      byId("area-answer").replaceChildren(el("p", { class: "note", textContent: t("Connect to the internet to check this area. Old scores could mislead you.") }));
      return;
    }
    const { tier } = zone;
    const alerts = feed.alerts.filter((alert) => alert.zone_id === zone.id);
    const next = el("p", { textContent: t("Checking the next 24 hours…") });
    const more = el("button", { type: "button", class: "link", textContent: tr`See details for ${zone.name}` });
    more.addEventListener("click", () => onOpen(zone.id));
    byId("area-answer").replaceChildren(
      el(
        "div",
        { class: `answer tier-${tier}`, id: "answer-card" },
        el("p", { class: "answer-level" }, ...(tier === "green" ? [] : [hazardIcon(alerts[0]?.hazard ?? zone.dominant_hazard)]), TIERS[tier].label),
        el("p", { textContent: zone.raised ? raisedBy(zone, alerts) : `${MEANING[tier]}${tier === "green" ? "" : tr` The main concern is ${HAZARDS[zone.dominant_hazard].toLowerCase()}.`}` }),
        ...(alerts.length ? [el("p", { class: "do" }, el("strong", { textContent: t("What to do: ") }), alerts[0].advice)] : []),
        next,
        ...(tier === "green" ? [el("p", { class: "note" }, t("Normal does not mean safe. In a test, our flood scores missed about two in three real floods. "), el("a", { href: "#data", textContent: t("See the test") }))] : []),
        ...outdoors.summary(zone.id),
        ...(distance > FAR_KM ? [el("p", { class: "note", textContent: tr`${zone.name} is the nearest place we watch, but it is ${distance} km from you. This may not match your area.` })] : []),
        more,
        shareRow({
          text: alerts.length ? alerts[0].sms[language] : placeMessage(zone.name, TIERS[tier].label, formatTime(feed.generated_at)),
          sentences: () => [zone.name, ...[...byId("answer-card").querySelectorAll(":scope > p")].map(spokenText)],
        }),
      ),
    );
    try {
      const forecast = await api.forecast(zone.id);
      if (turn !== request) return;
      next.textContent = zone.raised ? t("The 24-hour forecast does not include what the official reported, so stay alert.") : outlook(forecast, tier);
    } catch {
      if (turn === request) next.textContent = t("The 24-hour outlook is not available.");
    }
  };

  select.replaceChildren(
    new Option(t("Choose a place"), ""),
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
      say(t("This browser cannot share a location. Choose a place instead."));
      return;
    }
    say(t("Finding your location…"));
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        if (!inIndia(coords)) {
          say(t("Your location is outside India. Choose a place instead."));
          return;
        }
        const nearest = nearestZone(zones, coords.latitude, coords.longitude);
        select.value = nearest.zone.id;
        distance = nearest.distance;
        outdoors.choose(nearest.zone.id);
        answer();
      },
      () => say(t("Your location is not available. Choose a place instead.")),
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
