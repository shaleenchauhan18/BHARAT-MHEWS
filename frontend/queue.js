import { ApiError, api } from "./api.js";
import { t, tr } from "./i18n.js";

const KEY = "mhews-report-queue";
const RETRY_MS = 30 * 1000;
const SHARED = ["client_id", "observed_at", "zone_id", "lat", "lon"];
const FIELDS = { hazard: [...SHARED, "hazard", "severity", "description"], rain: [...SHARED, "rain_mm"] };
const kindOf = (item) => item.kind ?? "hazard";

export class StorageError extends Error {}

const canRetry = (error) => !(error instanceof ApiError) || error.status === 408 || error.status === 429 || error.status >= 500;

const toForm = async (item, code) => {
  const form = new FormData();
  FIELDS[kindOf(item)].forEach((field) => form.append(field, item[field]));
  if (item.official) form.append("official_code", code);
  if (item.photo) form.append("photo", await (await fetch(item.photo)).blob(), "photo.jpg");
  return form;
};

const send = async (item, code) => {
  const form = await toForm(item, code);
  return kindOf(item) === "rain" ? api.sendRain(form) : api.sendReport(form);
};

export const createQueue = ({ onChange, onSent }) => {
  let code = "";
  let syncing = false;
  let reachable = navigator.onLine;
  let justSynced = false;
  const listeners = [onChange];

  const items = () => {
    try {
      const saved = JSON.parse(localStorage.getItem(KEY));
      return Array.isArray(saved) ? saved : [];
    } catch {
      return [];
    }
  };

  const notify = () => listeners.forEach((listener) => listener());

  const save = (next) => {
    try {
      localStorage.setItem(KEY, JSON.stringify(next));
    } catch {
      throw new StorageError(t("This device has no space left to store the report."));
    }
    notify();
  };

  const update = (id, change) => save(items().map((item) => (item.client_id === id ? { ...item, ...change } : item)));
  const remove = (id) => save(items().filter((item) => item.client_id !== id));
  const needsCode = (item) => item.official && !code;

  const status = () => {
    const all = items();
    const attention = all.filter((item) => item.error || needsCode(item)).length;
    if (syncing) return "Syncing…";
    if (attention) return tr`${attention} ${attention === 1 ? t("needs") : t("need")} attention`;
    if (all.length) return reachable ? tr`${all.length} waiting` : tr`Offline · ${all.length} waiting`;
    if (!reachable) return t("Offline");
    return justSynced ? t("Synced") : t("Online");
  };

  const sendWaiting = async () => {
    let sent = 0;
    for (const item of items()) {
      if (item.error || needsCode(item)) continue;
      try {
        await send(item, code);
        remove(item.client_id);
        sent += 1;
      } catch (error) {
        if (canRetry(error)) break;
        if (item.official && error.status === 403) code = "";
        update(item.client_id, { error: error.message });
      }
    }
    return sent;
  };

  const sync = async () => {
    if (syncing || !items().some((item) => !item.error && !needsCode(item))) return;
    syncing = true;
    notify();
    let sent = 0;
    try {
      sent = navigator.locks
        ? await navigator.locks.request(KEY, { ifAvailable: true }, (lock) => (lock ? sendWaiting() : 0))
        : await sendWaiting();
    } finally {
      syncing = false;
      if (sent) {
        justSynced = true;
        setTimeout(() => {
          justSynced = false;
          notify();
        }, 6000);
      }
      notify();
    }
    if (sent) await onSent();
  };

  const submit = async (item, officialCode) => {
    if (item.official) code = officialCode;
    try {
      await send(item, code);
    } catch (error) {
      if (!canRetry(error)) {
        if (error.status === 403) code = "";
        throw error;
      }
      save([...items().filter((other) => other.client_id !== item.client_id), item]);
      return "queued";
    }
    if (items().some((other) => other.client_id === item.client_id)) remove(item.client_id);
    await onSent();
    return "sent";
  };

  const useCode = (value) => {
    code = value;
    save(items().map((item) => (item.official ? { ...item, error: null } : item)));
    return sync();
  };

  addEventListener("mhews-connection", ({ detail }) => {
    const recovered = detail && !reachable;
    if (detail === reachable) return;
    reachable = detail;
    notify();
    if (recovered) sync();
  });
  addEventListener("online", () => (items().length ? sync() : api.metadata().catch(() => {})));
  addEventListener("offline", () => {
    reachable = false;
    notify();
  });
  addEventListener("storage", (event) => event.key === KEY && notify());
  setInterval(() => {
    if (items().some((item) => !item.error && !needsCode(item))) sync();
    else if (!reachable) api.metadata().catch(() => {});
  }, RETRY_MS);

  return { items, status, sync, submit, remove, useCode, needsCode, subscribe: (listener) => listeners.push(listener) };
};
