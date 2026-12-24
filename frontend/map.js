import { HAZARDS, SEVERITIES, TIERS, cssColor, el, formatTime, wholeScore } from "./api.js";

const INDIA = [[7, 68], [36, 97]];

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

export const pinIcon = (hazard, state) =>
  L.divIcon({ html: reportPin(hazard, state), className: "", iconSize: [28, 28], iconAnchor: [14, 28], popupAnchor: [0, -26] });

export const createMap = (settings, onSelect) => {
  const map = L.map("map", { minZoom: 3, maxZoom: 10, zoomSnap: 0.5 });
  map.fitBounds(INDIA);
  L.tileLayer(settings.tile_url, { attribution: settings.attribution }).addTo(map);
  const markers = new Map();
  const reportLayer = L.layerGroup().addTo(map);

  return {
    focus(zones) {
      if (zones) map.fitBounds(zones.map((zone) => [zone.lat, zone.lon]), { padding: [60, 60], maxZoom: 7 });
      else map.fitBounds(INDIA);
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
        L.marker([report.lat, report.lon], { icon: pinIcon(report.hazard, state), title, alt: title, riseOnHover: true })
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
      const outline = cssColor("ink");
      for (const zone of [...zones].reverse()) {
        const style = {
          radius: 9 + zone.display_score / 7,
          fillColor: cssColor(zone.tier),
          fillOpacity: 0.8,
          color: outline,
          weight: 1.5,
        };
        let marker = markers.get(zone.id);
        if (!marker) {
          marker = L.circleMarker([zone.lat, zone.lon], style).addTo(map);
          marker.on("click", () => onSelect(zone.id));
          marker.bindTooltip("");
          markers.set(zone.id, marker);
        }
        marker.setRadius(style.radius);
        marker.setStyle(style);
        marker.bringToFront();
        marker.setTooltipContent(
          el(
            "span",
            {},
            `${zone.name}: ${wholeScore(zone.display_score)}, ${TIERS[zone.tier].label}. Main hazard: ${HAZARDS[zone.dominant_hazard]}`,
          ),
        );
      }
    },
  };
};
