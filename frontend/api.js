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

export const api = {
  zones: (hazard) => request(`/api/zones?hazard=${encodeURIComponent(hazard)}`),
  earthquakes: () => request("/api/earthquakes/live"),
  forecast: (id) => request(`/api/zones/${encodeURIComponent(id)}/forecast`),
  metrics: () => request("/api/model/metrics"),
  metadata: () => request("/api/metadata"),
  replays: () => request("/api/replays"),
  replay: (id) => request(`/api/replays/${encodeURIComponent(id)}`),
  reports: () => request("/api/reports?limit=200"),
  sendReport: (body) => request("/api/reports", { method: "POST", body, signal: AbortSignal.timeout(20000) }),
  sendRain: (body) => request("/api/rain", { method: "POST", body, signal: AbortSignal.timeout(20000) }),
  markSeen: (body) => request("/api/alerts/seen", { method: "POST", body, signal: AbortSignal.timeout(20000) }),
  outdoors: () => request("/api/outdoors"),
  simulate: (body) =>
    request("/api/simulate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
};
