import { HAZARDS, SEVERITIES, TIERS, el, formatTime, wholeScore } from "./api.js";
import { locale, t, tr } from "./i18n.js";

const INDIA = [[6.6, 68], [37.3, 97.4]];

const reportState = (report) => (report.queued ? "queued" : report.status === "confirmed" ? "confirmed" : "unverified");

const REPORT_STATES = {
  confirmed: t("Confirmed by a field official"),
  unverified: t("Unverified citizen report"),
  queued: t("Waiting on this device, not sent yet"),
};

export const reportPin = (hazard, state) => {
  const letter = el("b", { textContent: hazard ? HAZARDS[hazard][0] : "" });
  return el("span", { class: `report-pin ${state}` }, letter);
};

export const pinIcon = (hazard, state, lift = 0) =>
  L.divIcon({ html: reportPin(hazard, state), className: "", iconSize: [28, 28], iconAnchor: [14, 28 + lift], popupAnchor: [0, -26 - lift] });

const MARK_SIZES = { green: 16, yellow: 34, orange: 36, red: 40 };
const NAMES_ON_LEFT = new Set(["shimla", "dehradun", "delhi", "jaipur", "bhuj", "mumbai", "wayanad", "kochi", "varanasi", "bengaluru", "nicobar"]);
const NAMES_FROM_ZOOM = 4;

const SATELLITE = "https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/";
const IMAGE_CREDIT = '<a href="https://earthdata.nasa.gov/gibs">NASA GIBS</a>';
const HOURS_UNTIL_READY = 14;
const MODES = { satellite: t("Satellite"), clouds: t("Clouds"), plain: t("Map") };
const MODE_KEY = "mhews-map";

const isoDay = (time) => new Date(time).toISOString().slice(0, 10);
// The satellite passes over India in the early afternoon and the picture is ready some hours later.
const latestDay = () => isoDay(Date.now() - HOURS_UNTIL_READY * 3600000);

const satelliteTiles = (path, options) => L.tileLayer(SATELLITE + path, { attribution: IMAGE_CREDIT, crossOrigin: true, minZoom: 2, maxZoom: 8, keepBuffer: 4, ...options });
const landscape = () => satelliteTiles("BlueMarble_ShadedRelief_Bathymetry/default/GoogleMapsCompatible_Level8/{z}/{y}/{x}.jpg", { maxNativeZoom: 8 });
const cloudsOn = (day) => satelliteTiles(`VIIRS_NOAA20_CorrectedReflectance_TrueColor/default/${day}/GoogleMapsCompatible_Level9/{z}/{y}/{x}.jpg`, { maxNativeZoom: 8 });

const savedMode = () => {
  try {
    const mode = localStorage.getItem(MODE_KEY);
    return mode in MODES ? mode : "satellite";
  } catch {
    return "satellite";
  }
};

const drawLand = async (map) => {
  const response = await fetch("map-data.json");
  if (!response.ok) throw new Error(tr`The server returned ${response.status} for the map outline`);
  const land = await response.json();
  const renderer = L.svg({ padding: 0.6 });
  // The first two layers are wide, pale outlines that sit under the land and shade the sea near the coast.
  for (const [name, shape] of [["shelf-far", "india"], ["shelf-near", "india"], ["neighbours", "neighbours"], ["india", "india"], ["states", "states"]]) {
    L.geoJSON(land[shape], { renderer, interactive: false, style: { className: `land-${name}`, weight: 1 }, attribution: t("Natural Earth") }).addTo(map);
  }
};

export const rainIcon = () =>
  L.divIcon({ html: el("span", { class: "report-pin unverified" }, el("b", { textContent: "R" })), className: "", iconSize: [28, 28], iconAnchor: [14, 28] });

export const createMap = (onSelect) => {
  const container = document.getElementById("map");
  const map = L.map(container, { minZoom: 3.5, maxZoom: 8, zoomSnap: 0.25, zoomControl: false, maxBounds: [[-14, 40], [50, 125]] });
  map.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
  L.control.zoom({ position: "bottomright" }).addTo(map);
  const padding = () => {
    const wide = map.getSize().x > 560;
    return { animate: false, paddingTopLeft: wide ? [40, 56] : [24, 60], paddingBottomRight: wide ? [70, 64] : [34, 70] };
  };
  let mode = savedMode();
  let pastDay = null;
  let picture = null;
  const buttons = new Map();

  const showPicture = () => {
    picture?.remove();
    picture = null;
    container.dataset.mode = mode;
    buttons.forEach((button, name) => button.setAttribute("aria-pressed", String(name === mode)));
    const day = pastDay ?? latestDay();
    buttons.get("clouds").title = tr`NASA satellite picture from ${new Date(`${day}T00:00:00Z`).toLocaleDateString(locale, { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" })}`;
    if (mode === "plain") return;
    picture = mode === "clouds" ? cloudsOn(day) : landscape();
    // Without a connection the drawn map stays visible underneath.
    picture.on("tileload", () => container.classList.add("has-picture"));
    picture.addTo(map);
  };
  const chooseMode = (name) => {
    mode = name;
    container.classList.remove("has-picture");
    showPicture();
  };
  for (const [name, label] of Object.entries(MODES)) {
    const button = el("button", { type: "button", textContent: label });
    button.addEventListener("click", () => {
      chooseMode(name);
      try {
        localStorage.setItem(MODE_KEY, name);
      } catch {}
    });
    buttons.set(name, button);
  }
  document.getElementById("map-modes").replaceChildren(...buttons.values());

  let shownZones = null;
  let moved = false;
  const fit = () => {
    if (!shownZones) {
      map.fitBounds(INDIA, padding());
      return;
    }
    map.fitBounds(shownZones.map((zone) => [zone.lat, zone.lon]), { animate: false, padding: [80, 90], maxZoom: 6.5 });
  };
  fit();
  for (const gesture of ["wheel", "dblclick", "pointerdown", "keydown"]) {
    container.addEventListener(gesture, () => { moved = true; }, { passive: true });
  }
  new ResizeObserver(() => {
    map.invalidateSize({ pan: false });
    if (!moved) fit();
  }).observe(container);
  showPicture();
  drawLand(map).catch(() => map.attributionControl.addAttribution(t("Map outline unavailable")));
  const markers = new Map();
  const drawn = new Map();
  const reportLayer = L.layerGroup().addTo(map);
  const showNames = () => map.getContainer().classList.toggle("no-names", map.getZoom() < NAMES_FROM_ZOOM);
  map.on("zoomend", showNames);
  showNames();

  return {
    // A past event shows the satellite picture taken on that day.
    focus(zones, day = null) {
      shownZones = zones;
      if (day !== pastDay) {
        pastDay = day;
        chooseMode(day ? "clouds" : savedMode());
      }
      moved = false;
      fit();
    },
    renderReports(reports) {
      reportLayer.clearLayers();
      for (const report of reports) {
        const state = reportState(report);
        const title = tr`${HAZARDS[report.hazard]} report, ${SEVERITIES[report.severity].toLowerCase()}. ${REPORT_STATES[state]}`;
        const popup = el(
          "div",
          { class: "report-popup" },
          el("strong", { textContent: `${HAZARDS[report.hazard]} · ${SEVERITIES[report.severity]}` }),
          el("p", { textContent: report.description }),
          el("small", { textContent: tr`${REPORT_STATES[state]} · ${formatTime(report.observed_at)} IST${report.has_photo ? t(" · Photo attached") : ""}` }),
        );
        L.marker([report.lat, report.lon], { icon: pinIcon(report.hazard, state, 16), title, alt: title, riseOnHover: true, zIndexOffset: 4000 })
          .bindPopup(popup)
          .addTo(reportLayer);
      }
    },
    render(zones) {
      const shown = new Set(zones.map((zone) => zone.id));
      for (const [id, marker] of markers) {
        if (!shown.has(id)) marker.remove();
        else if (!map.hasLayer(marker)) marker.addTo(map);
      }
      for (const zone of zones) {
        const score = wholeScore(zone.display_score);
        const text = zone.tier === "green" ? "" : zone.raised ? "!" : String(score);
        const look = `${zone.tier}:${text}`;
        let marker = markers.get(zone.id);
        if (!marker) {
          marker = L.marker([zone.lat, zone.lon]).addTo(map);
          marker.on("click", () => onSelect(zone.id));
          marker.on("keypress", ({ originalEvent }) => originalEvent.key === "Enter" && onSelect(zone.id));
          marker.bindTooltip("", { direction: "top", offset: [0, -14] });
          markers.set(zone.id, marker);
        }
        const description = `${zone.name}: ${TIERS[zone.tier].label}${zone.tier === "green" ? "" : `, ${zone.raised ? t("reported by a field official") : tr`${HAZARDS[zone.dominant_hazard].toLowerCase()} risk, score ${score} of 100`}`}`;
        if (drawn.get(zone.id) !== look) {
          const size = MARK_SIZES[zone.tier];
          const mark = el("span", { class: `mark tier-${zone.tier}`, textContent: text });
          const name = el("span", { class: `zone-name${NAMES_ON_LEFT.has(zone.id) ? " left" : ""}`, textContent: zone.name });
          marker.setIcon(L.divIcon({ html: el("div", { class: "zone" }, mark, name), className: "", iconSize: [size, size] }));
          drawn.set(zone.id, look);
        }
        marker.setZIndexOffset(score * 20);
        marker.getElement()?.setAttribute("aria-label", description);
        marker.setTooltipContent(el("span", {}, description));
      }
    },
  };
};
