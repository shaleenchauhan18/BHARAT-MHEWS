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
};

export const tierFor = (score) =>
  score >= 75 ? "red" : score >= 50 ? "orange" : score >= 30 ? "yellow" : "green";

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

const request = async (path, options) => {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error(`The server returned ${response.status} for ${path}`);
  return response.json();
};

export const api = {
  zones: (hazard) => request(`/api/zones?hazard=${encodeURIComponent(hazard)}`),
  earthquakes: () => request("/api/earthquakes/live"),
  forecast: (id) => request(`/api/zones/${encodeURIComponent(id)}/forecast`),
  metrics: () => request("/api/model/metrics"),
  metadata: () => request("/api/metadata"),
  simulate: (body) =>
    request("/api/simulate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
};
