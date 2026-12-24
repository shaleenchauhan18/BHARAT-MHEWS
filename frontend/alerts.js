import { HAZARDS, api, el, formatTime } from "./api.js";

const STAGES = { watch: "Watch", alert: "Alert", action: "Take action" };
const LANGUAGES = { en: "English", hi: "हिन्दी", ta: "தமிழ்", bn: "বাংলা", as: "অসমীয়া" };
let language = "en";

export const isConfirmed = (alert) => alert.verification === "confirmed_by_field_report";

const smsParts = (text) => {
  const [single, joined] = /^[\x20-\x7e]*$/.test(text) ? [160, 153] : [70, 67];
  return text.length <= single ? 1 : Math.ceil(text.length / joined);
};

const elapsed = (time) => {
  const minutes = Math.max(0, Math.round((Date.now() - new Date(time)) / 60000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} ${minutes === 1 ? "minute" : "minutes"} ago`;
  const hours = Math.floor(minutes / 60);
  return `${hours} ${hours === 1 ? "hour" : "hours"} ago`;
};

const seenStatus = (alert) => {
  if (!alert.first_shown_at) return null;
  return alert.seen_at
    ? el("p", { class: "seen", textContent: `Seen by an official at ${formatTime(alert.seen_at)}` })
    : el("p", { class: "seen waiting", textContent: `No official has marked this as seen. First shown ${elapsed(alert.first_shown_at)}.` });
};

const seenForm = (alert, onSeen) => {
  const code = el("input", { type: "password", autocomplete: "off", required: true });
  const message = el("p", { class: "note" });
  message.setAttribute("role", "alert");
  const button = el("button", { type: "submit", textContent: "Mark as seen" });
  const form = el("form", { class: "seen-form" }, el("label", {}, "Field official code ", code), button, message);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    button.disabled = true;
    const body = new FormData();
    body.append("zone_id", alert.zone_id);
    body.append("hazard", alert.hazard);
    body.append("official_code", code.value);
    try {
      await api.markSeen(body);
      await onSeen();
    } catch (error) {
      message.textContent = `Not saved. ${error.message}.`;
      button.disabled = false;
    }
  });
  return form;
};

const verification = (alert) => {
  const citizens = alert.citizen_reports ? `, ${alert.citizen_reports} citizen ${alert.citizen_reports === 1 ? "report" : "reports"}` : "";
  return `${isConfirmed(alert) ? (alert.source === "rain_gauge" ? "Confirmed by an official rain gauge" : "Confirmed by a field official") : "Not yet confirmed on the ground"}${citizens}`;
};

const smsPreview = (alert) => {
  const box = el("div");
  const draw = () => {
    const text = alert.sms[language];
    const parts = smsParts(text);
    const buttons = Object.entries(LANGUAGES).map(([code, label]) => {
      const button = el("button", { type: "button", textContent: label, lang: code });
      button.setAttribute("aria-pressed", String(code === language));
      button.addEventListener("click", () => {
        language = code;
        draw();
        box.querySelector(`button[lang="${code}"]`).focus();
      });
      return button;
    });
    const picker = el("div", { class: "languages" }, ...buttons);
    picker.setAttribute("role", "group");
    picker.setAttribute("aria-label", "Message language");
    box.replaceChildren(
      picker,
      el("p", { class: "sms", lang: language, textContent: text }),
      el("p", { class: "note", textContent: `${text.length} characters, ${parts} SMS ${parts === 1 ? "part" : "parts"}. A preview only, nothing is sent. Translations need review by fluent speakers.` }),
    );
  };
  draw();
  return box;
};

const capTable = ({ cap }) => {
  const rows = [
    ["Status", `${cap.status} (not a real alert)`],
    ["Event", cap.event],
    ["Area", cap.area_desc],
    ["Urgency", cap.urgency],
    ["Severity", cap.severity],
    ["Certainty", cap.certainty],
    ["Sent", `${formatTime(cap.sent)} IST`],
    ["Expires", `${formatTime(cap.expires)} IST`],
    ["Identifier", cap.identifier],
  ];
  return el("table", { class: "words" }, el("tbody", {}, ...rows.map(([name, value]) => el("tr", {}, el("td", { textContent: name }), el("td", { textContent: value })))));
};

export const alertSections = (alerts, onSeen) =>
  alerts.map((alert) =>
    el(
      "section",
      { class: `alert tier-${alert.tier}` },
      el("h3", { textContent: `${HAZARDS[alert.hazard]}: ${STAGES[alert.stage]}` }),
      el("p", { textContent: alert.advice }),
      el("p", { class: `note${isConfirmed(alert) ? " confirmed" : ""}`, textContent: `${verification(alert)}.` }),
      ...[seenStatus(alert)].filter(Boolean),
      el("details", {}, el("summary", { textContent: "See the text message" }), smsPreview(alert)),
      el("details", {}, el("summary", { textContent: "For officials" }), ...(alert.first_shown_at && !alert.seen_at ? [seenForm(alert, onSeen)] : []), capTable(alert)),
    ),
  );
