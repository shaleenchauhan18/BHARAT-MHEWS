import { HAZARDS, SEVERITIES, el, formatTime } from "./api.js";
import { pinIcon, rainIcon } from "./map.js";
import { StorageError } from "./queue.js";
import { t, tr } from "./i18n.js";

const MAX_PHOTO_SIDE = 1280;
const CONFIRMATION_RADIUS_KM = 100;
const RAIN_RADIUS_KM = 30;
const byId = (id) => document.getElementById(id);

const distanceKm = (latA, lonA, latB, lonB) => {
  const radians = Math.PI / 180;
  const value =
    Math.sin(((latB - latA) * radians) / 2) ** 2 +
    Math.cos(latA * radians) * Math.cos(latB * radians) * Math.sin(((lonB - lonA) * radians) / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.min(1, Math.sqrt(value)));
};

const newId = () => {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  return [...bytes].map((byte) => byte.toString(16).padStart(2, "0")).join("").replace(/^(.{8})(.{4})(.{4})(.{4})/, "$1-$2-$3-$4-");
};

const shrinkPhoto = async (file) => {
  let image;
  try {
    image = await createImageBitmap(file);
  } catch {
    throw new Error(t("This photo could not be read. Use a JPEG, PNG or WebP file."));
  }
  const scale = Math.min(1, MAX_PHOTO_SIDE / Math.max(image.width, image.height));
  const canvas = el("canvas", { width: Math.max(1, Math.round(image.width * scale)), height: Math.max(1, Math.round(image.height * scale)) });
  const context = canvas.getContext("2d");
  context.fillStyle = "#fff";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(image, 0, 0, canvas.width, canvas.height);
  image.close();
  return canvas.toDataURL("image/jpeg", 0.75);
};

export const nearestZone = (zones, lat, lon) => {
  const zone = zones.reduce((best, item) => (distanceKm(lat, lon, item.lat, item.lon) < distanceKm(lat, lon, best.lat, best.lon) ? item : best));
  return { zone, distance: Math.round(distanceKm(lat, lon, zone.lat, zone.lon)) };
};

export const inIndia = ({ latitude, longitude }) => latitude >= 6 && latitude <= 37.5 && longitude >= 68 && longitude <= 97.5;

export const createReports = ({ zones, settings, officialEnabled, queue }) => {
  const dialog = byId("report-dialog");
  const form = byId("report-form");
  const fields = form.elements;
  const message = byId("report-message");
  let map;
  let pin;
  let draft = null;

  const zoneFor = (id) => zones.find((zone) => zone.id === id);

  const say = (text, { success = false } = {}) => {
    message.textContent = text;
    message.hidden = !text;
    message.style.borderColor = success ? "var(--green)" : "";
  };

  const describePlace = () => {
    const zone = zoneFor(fields.zone_id.value);
    const distance = Math.round(distanceKm(zone.lat, zone.lon, Number(fields.lat.value), Number(fields.lon.value)));
    const rain = fields.kind.value === "rain";
    const far = rain && distance > RAIN_RADIUS_KM
      ? tr` Readings over ${RAIN_RADIUS_KM} km away are saved but not used.`
      : distance > CONFIRMATION_RADIUS_KM ? t(" It is too far away to confirm an alert there.") : "";
    byId("report-place").textContent = tr`The pin is ${distance ? tr`${distance} km from` : t("at")} ${zone.name}. Drag it or tap the map to move it.${far}`;
  };

  const movePin = (lat, lon, { chooseZone = true, centre = true } = {}) => {
    fields.lat.value = Number(lat).toFixed(4);
    fields.lon.value = Number(lon).toFixed(4);
    if (chooseZone) {
      fields.zone_id.value = nearestZone(zones, lat, lon).zone.id;
    }
    pin?.setLatLng([lat, lon]);
    if (centre) map?.setView([lat, lon], Math.max(map.getZoom() ?? 0, 7));
    describePlace();
  };

  const moveToZone = () => {
    const zone = zoneFor(fields.zone_id.value);
    movePin(zone.lat, zone.lon, { chooseZone: false });
  };

  const showMap = () => {
    if (!settings || !globalThis.L) return;
    if (map) {
      map.invalidateSize();
      return;
    }
    map = L.map("report-map", { minZoom: 3, maxZoom: 16 }).setView([fields.lat.value, fields.lon.value], 7);
    L.tileLayer(settings.tile_url, { attribution: settings.attribution }).addTo(map);
    pin = L.marker(map.getCenter(), { draggable: true, icon: pinIcon(fields.hazard.value, "unverified"), alt: t("Report location") }).addTo(map);
    const fromMap = ({ lat, lng }) => movePin(lat, lng, { centre: false });
    pin.on("dragend", () => fromMap(pin.getLatLng()));
    map.on("click", (event) => fromMap(event.latlng));
  };

  form.addEventListener("invalid", (event) => {
    if (byId("report-more").contains(event.target)) byId("report-more").open = true;
  }, true);

  const showPinHazard = () => pin?.setIcon(pinIcon(fields.hazard.value, "unverified"));

  const showKind = () => {
    const { value } = fields.kind;
    for (const part of form.querySelectorAll("[data-kind]")) part.hidden = part.dataset.kind !== value;
    fields.rain_mm.required = value === "rain";
    fields.description.required = value === "hazard";
    byId("report-submit").textContent = value === "rain" ? t("Send reading") : t("Send report");
    pin?.setIcon(value === "rain" ? rainIcon() : pinIcon(fields.hazard.value, "unverified"));
    describePlace();
  };

  const showCode = () => {
    const official = fields.official.checked;
    byId("report-code").hidden = !official;
    fields.code.required = official;
  };

  const resetForm = () => {
    form.reset();
    draft = null;
    fields.description.setCustomValidity("");
    byId("report-no-photo").hidden = true;
    showCode();
    moveToZone();
    showKind();
  };

  const send = async (item) => {
    const submit = byId("report-submit");
    submit.disabled = true;
    submit.textContent = "Sending…";
    byId("report-no-photo").hidden = true;
    try {
      const result = await queue.submit(item, fields.code.value);
      resetForm();
      say(result === "sent" ? t("Sent. Thank you.") : t("You appear to be offline. It is saved on this device and will be sent automatically."), { success: true });
    } catch (error) {
      draft = item;
      say(error.message);
      byId("report-no-photo").hidden = !(error instanceof StorageError && item.photo);
    } finally {
      submit.disabled = false;
      showKind();
    }
  };

  const renderBadge = () => {
    const badge = byId("sync-badge");
    const label = queue.status();
    if (badge.textContent !== label) badge.textContent = label;
    badge.hidden = label === t("Online");
    renderQueue();
  };

  const renderQueue = () => {
    const items = queue.items();
    byId("queue-status").textContent = items.length ? t("These reports are not on the server yet.") : t("Every report from this device has been sent.");
    byId("queue-sync").hidden = !items.length;
    byId("queue-code").hidden = !items.some(queue.needsCode);
    byId("queue-items").replaceChildren(
      ...items.map((item) => {
        const removeButton = el("button", { type: "button", textContent: t("Delete") });
        const name = item.kind === "rain" ? tr`Rain reading, ${item.rain_mm} mm` : HAZARDS[item.hazard];
        removeButton.setAttribute("aria-label", tr`Delete ${name}`);
        removeButton.addEventListener("click", () => confirm(t("Delete this report? It has not been sent.")) && queue.remove(item.client_id));
        const note = item.error ? tr`Not accepted: ${item.error}` : queue.needsCode(item) ? t("Needs the field official code") : t("Waiting to send");
        return el(
          "li",
          {},
          el("div", {}, el("strong", { textContent: `${name}, ${zoneFor(item.zone_id)?.name ?? item.zone_id}` }), el("p", { textContent: item.description ?? "" }), el("small", { textContent: tr`${formatTime(item.observed_at)} IST · ${note}` })),
          removeButton,
        );
      }),
    );
  };

  fields.hazard.replaceChildren(...Object.entries(HAZARDS).map(([value, label]) => new Option(label, value)));
  fields.severity.replaceChildren(...Object.entries(SEVERITIES).map(([value, label]) => new Option(label, value, value === "moderate", value === "moderate")));
  fields.zone_id.replaceChildren(...[...zones].sort((a, b) => a.name.localeCompare(b.name)).map((zone) => new Option(`${zone.name}, ${zone.state}`, zone.id)));
  fields.official.disabled = !officialEnabled;
  if (!officialEnabled) fields.official.parentElement.append(t(" (not enabled on this server)"));
  moveToZone();

  byId("report-open").disabled = false;
  byId("report-open").addEventListener("click", () => {
    say("");
    dialog.showModal();
    showMap();
  });
  byId("report-close").addEventListener("click", () => dialog.close());
  fields.zone_id.addEventListener("change", moveToZone);
  fields.hazard.addEventListener("change", showPinHazard);
  fields.official.addEventListener("change", showCode);
  form.querySelectorAll('[name="kind"]').forEach((radio) => radio.addEventListener("change", showKind));
  for (const field of [fields.lat, fields.lon]) {
    field.addEventListener("change", () => fields.lat.checkValidity() && fields.lon.checkValidity() && movePin(Number(fields.lat.value), Number(fields.lon.value)));
  }
  byId("report-locate").addEventListener("click", () => {
    const place = byId("report-place");
    if (!navigator.geolocation) {
      place.textContent = t("This browser cannot share a location. Place the pin yourself.");
      return;
    }
    place.textContent = t("Finding your location…");
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        if (inIndia(coords)) movePin(coords.latitude, coords.longitude);
        else place.textContent = t("Your location is outside India. Place the pin yourself.");
      },
      () => { place.textContent = t("Your location is not available. Place the pin yourself."); },
      { timeout: 10000 },
    );
  });
  fields.description.addEventListener("input", () => fields.description.setCustomValidity(""));

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const shared = {
      client_id: newId(),
      observed_at: new Date().toISOString(),
      zone_id: fields.zone_id.value,
      lat: Number(fields.lat.value),
      lon: Number(fields.lon.value),
      official: fields.official.checked,
      error: null,
    };
    if (fields.kind.value === "rain") {
      say("");
      await send({ ...shared, kind: "rain", rain_mm: Number(fields.rain_mm.value) });
      return;
    }
    const description = fields.description.value.trim();
    if (description.length < 5) {
      fields.description.setCustomValidity(t("Write at least 5 characters."));
      fields.description.reportValidity();
      return;
    }
    say("");
    byId("report-submit").disabled = true;
    let photo = null;
    try {
      const [file] = fields.photo.files;
      if (file) photo = await shrinkPhoto(file);
    } catch (error) {
      byId("report-submit").disabled = false;
      say(error.message);
      return;
    }
    await send({
      ...shared,
      kind: "hazard",
      hazard: fields.hazard.value,
      severity: fields.severity.value,
      description,
      photo,
    });
  });
  byId("report-no-photo").addEventListener("click", () => send({ ...draft, photo: null }));

  byId("sync-badge").addEventListener("click", () => {
    renderQueue();
    byId("queue-dialog").showModal();
  });
  byId("queue-close").addEventListener("click", () => byId("queue-dialog").close());
  byId("queue-sync").addEventListener("click", () => queue.sync());
  byId("queue-code").addEventListener("submit", (event) => {
    event.preventDefault();
    const input = event.target.elements.code;
    queue.useCode(input.value);
    input.value = "";
  });
  queue.subscribe(renderBadge);
  renderBadge();
};
