import { HAZARDS, el, formatTime, wholeScore } from "./api.js";

const STAGES = { watch: "Watch", alert: "Alert", action: "Take action" };
const LANGUAGES = { en: "English", hi: "हिन्दी", ta: "தமிழ்", bn: "বাংলা", as: "অসমীয়া" };
const NOTES = {
  live: "Watch, Alert, then Take action. An unverified alert still matters: follow it until officials say otherwise.",
  simulated: "Exercise alerts for the simulated scenario. Field reports are not applied.",
  replay: "Exercise alerts for a past event. Field reports are not applied.",
};
const byId = (id) => document.getElementById(id);
const keyOf = (alert) => `${alert.zone_id}:${alert.hazard}`;

const smsParts = (text) => {
  const [single, joined] = /^[\x20-\x7e]*$/.test(text) ? [160, 153] : [70, 67];
  return text.length <= single ? 1 : Math.ceil(text.length / joined);
};

const verificationBadge = (alert) => {
  const confirmed = alert.verification === "confirmed_by_field_report";
  return el("span", { class: `badge${confirmed ? " confirmed" : ""}`, textContent: confirmed ? "✓ Confirmed by field report" : "Unverified" });
};

const citizenNote = (count) => (count ? ` · ${count} citizen ${count === 1 ? "report" : "reports"}` : "");

export const createAlerts = () => {
  let alerts = [];
  let selected = null;
  let language = "en";

  const renderDetail = () => {
    const alert = alerts.find((item) => keyOf(item) === selected);
    if (!alert) {
      byId("alert-detail").replaceChildren();
      return;
    }
    const { cap } = alert;
    const text = alert.sms[language];
    const parts = smsParts(text);
    const buttons = Object.entries(LANGUAGES).map(([code, label]) => {
      const button = el("button", { type: "button", textContent: label, lang: code });
      button.setAttribute("aria-pressed", String(code === language));
      button.addEventListener("click", () => {
        language = code;
        renderDetail();
        byId("alert-detail").querySelector(`button[lang="${code}"]`).focus();
      });
      return button;
    });
    const picker = el("div", { class: "presets" }, ...buttons);
    picker.setAttribute("role", "group");
    picker.setAttribute("aria-label", "SMS language");
    const rows = [
      ["Status", `${cap.status} (not a real alert)`],
      ["Event", cap.event],
      ["Area", cap.area_desc],
      ["Urgency", cap.urgency],
      ["Severity", cap.severity],
      ["Certainty", cap.certainty],
      ["Category", cap.category],
      ["Sent", `${formatTime(cap.sent)} IST`],
      ["Expires", `${formatTime(cap.expires)} IST`],
      ["Identifier", cap.identifier],
    ];
    const table = el("details", {}, el("summary", { textContent: "CAP-style fields" }), el("table", {}, el("tbody", {}, ...rows.map(([name, value]) => el("tr", {}, el("td", { textContent: name }), el("td", { textContent: value }))))));
    table.open = byId("alert-detail").querySelector("details")?.open ?? false;
    byId("alert-detail").replaceChildren(
      el("h3", { textContent: "SMS preview" }),
      picker,
      el("p", { class: "sms", lang: language, textContent: text }),
      el("p", { class: "note", textContent: `${text.length} characters, ${parts} SMS ${parts === 1 ? "part" : "parts"}. Preview only, nothing is sent. Translations need review by fluent speakers.` }),
      table,
    );
  };

  const renderList = () => {
    byId("alerts").replaceChildren(
      ...alerts.map((alert) => {
        const key = keyOf(alert);
        const button = el(
          "button",
          { type: "button" },
          el("span", {}, `${alert.zone_name} · ${HAZARDS[alert.hazard]}`, el("small", {}, verificationBadge(alert), citizenNote(alert.citizen_reports))),
          el("span", { class: `score tier-${alert.tier}` }, el("i", { class: "dot" }), STAGES[alert.stage], el("small", { textContent: `${alert.source === "field_report" ? "Model score" : "Score"} ${wholeScore(alert.score)}` })),
        );
        button.setAttribute("aria-pressed", String(key === selected));
        button.addEventListener("click", () => {
          selected = key;
          [...byId("alerts").querySelectorAll("button")].forEach((other) => other.setAttribute("aria-pressed", String(other === button)));
          renderDetail();
        });
        return el("li", {}, button);
      }),
    );
  };

  return {
    render(next, mode) {
      alerts = next;
      if (!alerts.some((alert) => keyOf(alert) === selected)) selected = alerts.length ? keyOf(alerts[0]) : null;
      byId("alerts-note").textContent = alerts.length ? NOTES[mode] : "No single hazard has reached Watch level.";
      renderList();
      renderDetail();
    },
  };
};
