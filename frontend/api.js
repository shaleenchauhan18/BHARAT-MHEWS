import { language, locale, t, tr } from "./i18n.js";
export const HAZARDS = {
  flood: t("Flood"),
  cyclone: t("Cyclone"),
  landslide: t("Landslide"),
  heatwave: t("Heatwave"),
  earthquake: t("Earthquake"),
  wildfire: t("Wildfire"),
};

export const TIERS = {
  green: { label: t("Normal"), range: "0–29" },
  yellow: { label: t("Watch"), range: "30–49" },
  orange: { label: t("Alert"), range: "50–74" },
  red: { label: t("Take action"), range: "75–100" },
};

export const SOURCES = {
  live_api: t("Live"),
  cached_api: t("Cached"),
  static_reference: t("Reference"),
  simulated_sensor: t("Simulated sensor"),
  sample_fallback: t("Sample"),
  scenario_override: t("Scenario"),
  historical_archive: t("Archive"),
};

export const SEVERITIES = { minor: t("Minor"), moderate: t("Moderate"), severe: t("Severe"), extreme: t("Extreme") };

export const tierFor = (score) =>
  score >= 75 ? "red" : score >= 50 ? "orange" : score >= 30 ? "yellow" : "green";

// Rounds down so that a score of 74.9 never appears as 75, which is the next tier.
export const wholeScore = (score) => Math.floor(score);

export const cssColor = (name) => {
  const probe = document.createElement("span");
  probe.style.color = `var(--${name})`;
  document.body.append(probe);
  const color = getComputedStyle(probe).color;
  probe.remove();
  return color;
};

export const el = (tag, options = {}, ...children) => {
  const { class: className, ...properties } = options;
  const node = Object.assign(document.createElement(tag), properties);
  if (className) node.className = className;
  node.append(...children);
  return node;
};

export const formatTime = (value) =>
  new Date(value).toLocaleString(locale, {
    timeZone: "Asia/Kolkata",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

const errorMessage = async (response, path) => {
  const fallback = tr`The server returned ${response.status} for ${path}`;
  const { detail } = await response.json().catch(() => ({}));
  if (typeof detail === "string") return t(detail);
  if (Array.isArray(detail)) return detail.map((item) => `${item.loc?.at(-1) ?? t("Value")}: ${item.msg}`).join(". ");
  return fallback;
};

const announceConnection = (reachable) => dispatchEvent(new CustomEvent("mhews-connection", { detail: reachable }));

// Server text that people read. Everything else in an answer stays as it was sent.
const READABLE = new Set(["name", "state", "region", "zone_name", "title", "summary", "note", "caveat", "disclaimer", "label", "advisory", "limits", "notes", "assumptions", "event", "headline", "urgency", "severity_label", "certainty", "status_label"]);

const localise = (value, key) => {
  if (key === "advice") return value[language];
  if (typeof value === "string") return READABLE.has(key) ? t(value) : value;
  if (Array.isArray(value)) return value.map((item) => localise(item, key));
  if (value && typeof value === "object") return Object.fromEntries(Object.entries(value).map(([name, item]) => [name, localise(item, name)]));
  return value;
};

const request = async (path, options) => {
  let response;
  try {
    response = await fetch(path, options);
  } catch (error) {
    announceConnection(false);
    throw error;
  }
  const savedAt = response.headers.get("x-saved-at");
  announceConnection(!savedAt && response.status < 500);
  if (!response.ok) throw new ApiError(response.status, await errorMessage(response, path));
  const answer = localise(await response.json());
  return savedAt ? { ...answer, saved_at: savedAt } : answer;
};

// Saved scores older than this are not shown as a result.
const OLDEST_USEFUL_HOURS = 6;
export const isTooOld = ({ saved_at: savedAt }) => Boolean(savedAt) && Date.now() - new Date(savedAt) > OLDEST_USEFUL_HOURS * 3600000;

// Free hosting can be refused by the weather service, because many sites share one address there.
// Then this browser fetches the weather itself, and the server scores it for this visitor only.
const WEATHER_KEEP_MS = 15 * 60 * 1000;
const WEATHER_RETRY_MS = 60 * 1000;
const WEATHER_KEY = "mhews-weather-key";
let weatherKey = null;
let weatherTime = 0;
let weatherJob = null;
try {
  // A reload within 15 minutes can use the weather this visitor already sent.
  const saved = JSON.parse(sessionStorage.getItem(WEATHER_KEY));
  if (saved && Date.now() - saved.time < WEATHER_KEEP_MS) [weatherKey, weatherTime] = [saved.key, saved.time];
} catch {}

const supplyWeather = async () => {
  weatherTime = Date.now();
  weatherKey = null;
  dispatchEvent(new Event("mhews-weather"));
  const { url } = await request("/api/weather/source");
  const response = await fetch(url, { signal: AbortSignal.timeout(30000) });
  if (!response.ok) throw new ApiError(response.status, "weather");
  const answer = await request("/api/weather", { method: "POST", body: await response.text(), signal: AbortSignal.timeout(30000) });
  weatherKey = answer.key;
  try {
    sessionStorage.setItem(WEATHER_KEY, JSON.stringify({ key: weatherKey, time: weatherTime }));
  } catch {}
};

const withKey = (options = {}) => (weatherKey ? { ...options, headers: { ...options.headers, "X-Weather-Key": weatherKey } } : options);
const weatherStatus = (answer) => answer.feeds?.weather.status ?? answer.source_status;

const weatherRequest = async (path, options) => {
  if (weatherKey && Date.now() - weatherTime > WEATHER_KEEP_MS) weatherKey = null;
  const usedKey = weatherKey;
  const answer = await request(path, withKey(options));
  if (answer.saved_at || weatherStatus(answer) === "live_api") return answer;
  const mayTry = usedKey || weatherJob || Date.now() - weatherTime > WEATHER_RETRY_MS || weatherKey;
  if (!mayTry) return answer;
  try {
    if (!weatherKey || weatherKey === usedKey) {
      weatherJob ??= supplyWeather().finally(() => { weatherJob = null; });
      await weatherJob;
    }
    return await request(path, withKey(options));
  } catch {
    return answer;
  }
};

export const hasNoRealWeather = (feed) => !feed.simulated && feed.feeds.weather.status === "sample_fallback";

export const api = {
  zones: (hazard) => weatherRequest(`/api/zones?hazard=${encodeURIComponent(hazard)}`),
  earthquakes: () => request("/api/earthquakes/live"),
  forecast: (id) => weatherRequest(`/api/zones/${encodeURIComponent(id)}/forecast`),
  metrics: () => request("/api/model/metrics"),
  metadata: () => request("/api/metadata"),
  replays: () => request("/api/replays"),
  replay: (id) => request(`/api/replays/${encodeURIComponent(id)}`),
  reports: () => request("/api/reports?limit=200"),
  sendReport: (body) => request("/api/reports", { method: "POST", body, signal: AbortSignal.timeout(20000) }),
  sendRain: (body) => request("/api/rain", { method: "POST", body, signal: AbortSignal.timeout(20000) }),
  markSeen: (body) => request("/api/alerts/seen", { method: "POST", body, signal: AbortSignal.timeout(20000) }),
  outdoors: () => weatherRequest("/api/outdoors"),
  simulate: (body) =>
    weatherRequest("/api/simulate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
};
