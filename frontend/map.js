import { HAZARDS, SEVERITIES, TIERS, el, formatTime, wholeScore } from "./api.js";

const INDIA = [[6.6, 68], [37.3, 97.4]];

const reportState = (report) => (report.queued ? "queued" : report.status === "confirmed" ? "confirmed" : "unverified");

const REPORT_STATES = {
  confirmed: "Confirmed by a field official",
  unverified: "Unverified citizen report",
  queued: "Waiting on this device, not sent yet",
};

export const reportPin = (hazard, state) => {
  const letter = el("b", { textContent: hazard ? HAZARDS[hazard][0] : "" });
  return el("span", { class: `report-pin ${state}` }, letter);
};

export const pinIcon = (hazard, state, lift = 0) =>
  L.divIcon({ html: reportPin(hazard, state), className: "", iconSize: [28, 28], iconAnchor: [14, 28 + lift], popupAnchor: [0, -26 - lift] });

const MARK_SIZES = { green: 28, yellow: 32, orange: 36, red: 38 };
const NAMES_ON_LEFT = new Set(["shimla", "dehradun", "delhi", "jaipur", "bhuj", "mumbai", "wayanad", "kochi", "varanasi", "bengaluru"]);
const NAMES_FROM_ZOOM = 4.5;

const drawLand = async (map) => {
  const response = await fetch("map-data.json");
  if (!response.ok) throw new Error(`The server returned ${response.status} for the map outline`);
  const land = await response.json();
  const renderer = L.svg({ padding: 0.6 });
  for (const name of ["neighbours", "india", "states"]) {
    L.geoJSON(land[name], { renderer, interactive: false, style: { className: `land-${name}`, weight: 1 }, attribution: "Natural Earth" }).addTo(map);
  }
};

export const createMap = (onSelect) => {
  const map = L.map("map", { minZoom: 3.5, maxZoom: 8, zoomSnap: 0.25, zoomControl: false, maxBounds: [[-14, 40], [50, 125]] });
  map.attributionControl.setPrefix('<a href="https://leafletjs.com">Leaflet</a>');
  L.control.zoom({ position: "topright" }).addTo(map);
  const padding = () => {
    const overlays = map.getSize().x > 760 || getComputedStyle(document.querySelector(".dock")).position === "absolute";
    const dock = document.querySelector(".dock").offsetHeight + 40;
    return { animate: false, paddingTopLeft: overlays ? [250, 24] : [10, 10], paddingBottomRight: overlays ? [40, dock] : [10, 10] };
  };
  let shownZones = null;
  let moved = false;
  const fit = () => {
    if (!shownZones) {
      map.fitBounds(INDIA, padding());
      return;
    }
    const { paddingTopLeft, paddingBottomRight } = padding();
    const wide = paddingTopLeft[0] > 10;
    map.fitBounds(shownZones.map((zone) => [zone.lat, zone.lon]), {
      paddingTopLeft: [paddingTopLeft[0] + 70, 50],
      paddingBottomRight: wide ? [110, paddingBottomRight[1] + 20] : [60, 30],
      animate: false,
      maxZoom: 6.5,
    });
  };
  fit();
  const container = map.getContainer();
  for (const gesture of ["wheel", "dblclick", "pointerdown", "keydown"]) {
    container.addEventListener(gesture, () => { moved = true; }, { passive: true });
  }
  new ResizeObserver(() => {
    map.invalidateSize({ pan: false });
    if (!moved) fit();
  }).observe(container);
  drawLand(map).catch(() => map.attributionControl.addAttribution("Map outline unavailable"));
  const markers = new Map();
  const drawn = new Map();
  const reportLayer = L.layerGroup().addTo(map);
  const showNames = () => map.getContainer().classList.toggle("no-names", map.getZoom() < NAMES_FROM_ZOOM);
  map.on("zoomend", showNames);
  showNames();

  return {
    focus(zones) {
      shownZones = zones;
      moved = false;
      fit();
    },
    renderReports(reports) {
      reportLayer.clearLayers();
      for (const report of reports) {
        const state = reportState(report);
        const title = `${HAZARDS[report.hazard]} report, ${SEVERITIES[report.severity].toLowerCase()}. ${REPORT_STATES[state]}`;
        const popup = el(
          "div",
          { class: "report-popup" },
          el("strong", { textContent: `${HAZARDS[report.hazard]} · ${SEVERITIES[report.severity]}` }),
          el("p", { textContent: report.description }),
          el("small", { textContent: `${REPORT_STATES[state]} · ${formatTime(report.observed_at)} IST${report.has_photo ? " · Photo attached" : ""}` }),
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
        const look = `${zone.tier}:${score}`;
        let marker = markers.get(zone.id);
        if (!marker) {
          marker = L.marker([zone.lat, zone.lon]).addTo(map);
          marker.on("click", () => onSelect(zone.id));
          marker.on("keypress", ({ originalEvent }) => originalEvent.key === "Enter" && onSelect(zone.id));
          marker.bindTooltip("", { direction: "top", offset: [0, -14] });
          markers.set(zone.id, marker);
        }
        const description = `${zone.name}: ${score}, ${TIERS[zone.tier].label}. Main hazard: ${HAZARDS[zone.dominant_hazard]}`;
        if (drawn.get(zone.id) !== look) {
          const size = MARK_SIZES[zone.tier];
          const mark = el("span", { class: `mark tier-${zone.tier}`, textContent: score });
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
