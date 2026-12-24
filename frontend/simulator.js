import { el } from "./api.js";
import { t } from "./i18n.js";
import { hazardIcon } from "./icons.js";

const CONTROLS = [
  { key: "rainfall_24h_mm", label: t("Rainfall, 24h"), unit: "mm", min: 0, max: 500, step: 5, start: 0 },
  { key: "temperature_c", label: t("Temperature"), unit: "°C", min: -10, max: 52, step: 1, start: 25 },
  { key: "wind_speed_kmh", label: t("Wind speed"), unit: "km/h", min: 0, max: 250, step: 5, start: 10 },
  { key: "soil_moisture", label: t("Soil moisture"), unit: "m³/m³", min: 0, max: 0.6, step: 0.01, start: 0.25 },
  { key: "seismic_magnitude", label: t("Earthquake magnitude"), unit: "M", min: 3, max: 9, step: 0.1, start: 3 },
];
const PRESETS = [
  { label: t("Cyclone on the east coast"), hazard: "cyclone", region: "East Coast", values: { rainfall_24h_mm: 200, wind_speed_kmh: 140 } },
  { label: t("Extreme rain on the west coast"), hazard: "flood", region: "West Coast", values: { rainfall_24h_mm: 250, soil_moisture: 0.45 } },
  { label: t("Severe heat on the Ganga plain"), hazard: "heatwave", region: "Gangetic Plain", values: { temperature_c: 46 } },
  { label: t("Magnitude 7 earthquake in the Himalaya"), hazard: "earthquake", region: "Himalaya", values: { seismic_magnitude: 7 } },
];

export const createSimulator = (onChange) => {
  const form = document.getElementById("simulator");
  const scope = document.getElementById("scope");
  const holder = document.getElementById("controls");
  const active = new Map();
  let timer;
  const presetButtons = new Map();

  const inputs = CONTROLS.map((control) => {
    const input = el("input", { type: "range", id: `sim-${control.key}` });
    Object.assign(input, { min: control.min, max: control.max, step: control.step });
    input.value = control.start;
    const output = el("output", { textContent: t("As it is now") });
    output.htmlFor = input.id;
    const row = el("div", { class: "control" }, el("div", {}, el("label", { htmlFor: input.id, textContent: control.label }), output), input);
    input.addEventListener("input", () => {
      active.set(control.key, Number(input.value));
      refresh();
      schedule();
    });
    holder.append(row);
    return { control, input, output, row };
  });

  const refresh = () => {
    for (const [{ values }, button] of presetButtons) {
      const names = Object.keys(values);
      button.setAttribute("aria-pressed", String(names.length === active.size && names.every((name) => active.get(name) === values[name])));
    }
    for (const { control, input, output, row } of inputs) {
      const isActive = active.has(control.key);
      row.classList.toggle("active", isActive);
      output.textContent = isActive ? `${active.get(control.key)} ${control.unit}` : t("As it is now");
      input.value = isActive ? active.get(control.key) : control.start;
    }
  };

  const body = () =>
    active.size === 0
      ? null
      : { ...Object.fromEntries(active), ...(scope.value ? { zone_ids: scope.value.split(",") } : {}) };

  const schedule = () => {
    clearTimeout(timer);
    timer = setTimeout(() => onChange(body()), 250);
  };

  const clear = () => {
    clearTimeout(timer);
    active.clear();
    scope.value = "";
    refresh();
  };

  const reset = () => {
    clear();
    onChange(null);
  };

  for (const preset of PRESETS) {
    const button = el("button", { type: "button" }, hazardIcon(preset.hazard), preset.label);
    presetButtons.set(preset, button);
    button.addEventListener("click", () => {
      active.clear();
      Object.entries(preset.values).forEach(([key, value]) => active.set(key, value));
      scope.value = [...scope.options].find((option) => option.text === t(preset.region))?.value ?? "";
      refresh();
      schedule();
    });
    document.getElementById("presets").append(button);
  }
  scope.addEventListener("change", () => active.size && schedule());
  form.addEventListener("submit", (event) => event.preventDefault());
  form.addEventListener("reset", (event) => {
    event.preventDefault();
    reset();
  });

  return {
    clear,
    reset,
    setZones(zones) {
      const regions = Map.groupBy(zones, (zone) => zone.region);
      const regionGroup = el("optgroup", { label: t("Regions") });
      const zoneGroup = el("optgroup", { label: t("Places") });
      for (const [region, members] of [...regions].sort((a, b) => a[0].localeCompare(b[0]))) {
        if (members.length > 1) regionGroup.append(new Option(region, members.map((zone) => zone.id).join(",")));
      }
      for (const zone of [...zones].sort((a, b) => a.name.localeCompare(b.name))) {
        zoneGroup.append(new Option(zone.name, zone.id));
      }
      scope.replaceChildren(new Option(t("All of India"), ""), regionGroup, zoneGroup);
    },
  };
};
