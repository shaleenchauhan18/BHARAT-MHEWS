import { HAZARDS, TIERS, cssColor, el } from "./api.js";

export const createMap = (settings, onSelect) => {
  const map = L.map("map", { minZoom: 3, maxZoom: 10, zoomSnap: 0.5 });
  map.fitBounds([[7, 68], [36, 97]]);
  L.tileLayer(settings.tile_url, { attribution: settings.attribution }).addTo(map);
  const markers = new Map();

  return {
    render(zones) {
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
            `${zone.name}: ${Math.round(zone.display_score)}, ${TIERS[zone.tier].label}. Main hazard: ${HAZARDS[zone.dominant_hazard]}`,
          ),
        );
      }
    },
  };
};
