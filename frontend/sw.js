// Keeps the site usable without a connection. The network always comes first, so saved copies are
// used only when it fails. Saved server answers carry the time they were saved.
const CACHE = "mhews-2";
const PICTURES = "mhews-pictures-1";
const MOST_PICTURES = 400;
const PAGE_TIMEOUT_MS = 6000;
const DATA_TIMEOUT_MS = 12000;
const PAGES = [
  "/", "/style.css", "/app.js", "/i18n.js", "/hi.json", "/api.js", "/icons.js", "/share.js", "/alerts.js", "/charts.js",
  "/finder.js", "/map.js", "/outdoors.js", "/queue.js", "/replay.js", "/reports.js", "/simulator.js", "/sitrep.js",
  "/map-data.json", "/photos/credits.json", "/manifest.json", "/icons/icon.svg", "/icons/icon-192.png", "/preview.jpg",
  "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css",
  "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js",
  "https://cdn.jsdelivr.net/npm/chart.js@4.4.9/dist/chart.umd.js",
];
const DATA = [
  "/api/zones?hazard=all", "/api/outdoors", "/api/metadata", "/api/model/metrics", "/api/earthquakes/live",
  "/api/replays", "/api/reports?limit=200",
];
const PICTURE_HOST = "gibs.earthdata.nasa.gov";
const LIBRARIES = ["unpkg.com", "cdn.jsdelivr.net", "fonts.googleapis.com", "fonts.gstatic.com"];

const withTime = async (response) => {
  const headers = new Headers(response.headers);
  headers.set("x-saved-at", new Date().toISOString());
  headers.delete("content-encoding");
  headers.delete("content-length");
  return new Response(await response.blob(), { status: response.status, headers });
};

const isData = (url) => url.origin === location.origin && url.pathname.startsWith("/api/");

const save = async (request, response) => {
  const cache = await caches.open(CACHE);
  await cache.put(request, isData(new URL(request.url ?? request, location.origin)) ? await withTime(response) : response);
};

const saveAll = async (addresses) =>
  Promise.all(
    addresses.map(async (address) => {
      const request = new Request(address, { cache: "no-cache", mode: address.startsWith("http") ? "cors" : "same-origin" });
      const response = await fetch(request);
      if (!response.ok) throw new Error(`${address}: ${response.status}`);
      await save(request, response);
    }),
  );

const networkFirst = async (event, timeout) => {
  const { request } = event;
  const saved = await caches.match(request, { ignoreVary: true });
  const isOwn = new URL(request.url).origin === location.origin;
  const network = fetch(request, isOwn ? { cache: "no-cache" } : {}).then((response) => {
    if (response.ok || response.type === "opaque") event.waitUntil(save(request, response.clone()));
    return response;
  });
  if (!saved) return network;
  const late = new Promise((resolve) => setTimeout(resolve, timeout, saved));
  return Promise.race([network.catch(() => saved), late]);
};

const savedFirst = async (event) => (await caches.match(event.request, { ignoreVary: true })) ?? networkFirst(event, PAGE_TIMEOUT_MS);

// Satellite pictures never change, so a saved one is used first. The oldest are dropped when there are many.
const pictureFirst = async (event) => {
  const cache = await caches.open(PICTURES);
  const saved = await cache.match(event.request, { ignoreVary: true });
  if (saved) return saved;
  const response = await fetch(event.request);
  if (response.ok || response.type === "opaque") {
    const copy = response.clone();
    event.waitUntil((async () => {
      await cache.put(event.request, copy);
      const names = await cache.keys();
      await Promise.all(names.slice(0, Math.max(0, names.length - MOST_PICTURES)).map((name) => cache.delete(name)));
    })());
  }
  return response;
};

self.addEventListener("install", (event) => {
  event.waitUntil(saveAll(PAGES).then(() => saveAll(DATA).catch(() => {})).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((names) => Promise.all(names.filter((name) => ![CACHE, PICTURES].includes(name)).map((name) => caches.delete(name))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.hostname === PICTURE_HOST || (url.origin === location.origin && url.pathname.startsWith("/photos/") && url.pathname.endsWith(".jpg"))) event.respondWith(pictureFirst(event));
  else if (LIBRARIES.includes(url.hostname)) event.respondWith(savedFirst(event));
  else if (url.origin !== location.origin || ["/api/ready", "/api/health"].includes(url.pathname) || url.pathname.startsWith("/docs")) return;
  else event.respondWith(networkFirst(event, isData(url) ? DATA_TIMEOUT_MS : PAGE_TIMEOUT_MS));
});
