export const HAZARDS = {
  flood: "Flood",
  cyclone: "Cyclone",
  landslide: "Landslide",
  heatwave: "Heatwave",
  earthquake: "Earthquake",
  wildfire: "Wildfire",
};

export const TIERS = {
  green: { label: "Normal", range: "0–29" },
  yellow: { label: "Watch", range: "30–49" },
  orange: { label: "Alert", range: "50–74" },
  red: { label: "Take action", range: "75–100" },
};

export const SOURCES = {
  live_api: "Live",
  cached_api: "Cached",
  static_reference: "Reference",
  simulated_sensor: "Simulated sensor",
  sample_fallback: "Sample",
  scenario_override: "Scenario",
  historical_archive: "Archive",
};

export const SEVERITIES = { minor: "Minor", moderate: "Moderate", severe: "Severe", extreme: "Extreme" };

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
  new Date(value).toLocaleString("en-IN", {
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
  const fallback = `The server returned ${response.status} for ${path}`;
  const { detail } = await response.json().catch(() => ({}));
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((item) => `${item.loc?.at(-1) ?? "Value"}: ${item.msg}`).join(". ");
  return fallback;
};

const announceConnection = (reachable) => dispatchEvent(new CustomEvent("mhews-connection", { detail: reachable }));

const request = async (path, options) => {
  let response;
  try {
    response = await fetch(path, options);
  } catch (error) {
    announceConnection(false);
    throw error;
  }
  announceConnection(response.status < 500);
  if (!response.ok) throw new ApiError(response.status, await errorMessage(response, path));
  return response.json();
};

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
