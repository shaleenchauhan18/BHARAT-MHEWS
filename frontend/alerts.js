import { HAZARDS, api, el, formatTime } from "./api.js";
import { fullStop, language, t, tr } from "./i18n.js";
import { hazardIcon } from "./icons.js";
import { shareRow } from "./share.js";

const STAGES = { watch: t("Watch"), alert: t("Alert"), action: t("Take action") };
const LANGUAGES = { en: t("English"), hi: "हिन्दी", ta: "தமிழ்", bn: "বাংলা", as: "অসমীয়া" };
let messageLanguage = language;

export const isConfirmed = (alert) => alert.verification === "confirmed_by_field_report";

const smsParts = (text) => {
  const [single, joined] = /^[\x20-\x7e]*$/.test(text) ? [160, 153] : [70, 67];
  return text.length <= single ? 1 : Math.ceil(text.length / joined);
};

const elapsed = (time) => {
  const minutes = Math.max(0, Math.round((Date.now() - new Date(time)) / 60000));
  if (minutes < 1) return t("just now");
  if (minutes < 60) return tr`${minutes} ${minutes === 1 ? t("minute") : t("minutes")} ago`;
  const hours = Math.floor(minutes / 60);
  return tr`${hours} ${hours === 1 ? t("hour") : t("hours")} ago`;
};

const seenStatus = (alert) => {
  if (!alert.first_shown_at) return null;
  return alert.seen_at
    ? el("p", { class: "seen", textContent: tr`Seen by an official at ${formatTime(alert.seen_at)}` })
    : el("p", { class: "seen waiting", textContent: tr`No official has marked this as seen. First shown ${elapsed(alert.first_shown_at)}.` });
};

const seenForm = (alert, onSeen) => {
  const code = el("input", { type: "password", autocomplete: "off", required: true });
  const message = el("p", { class: "note" });
  message.setAttribute("role", "alert");
  const button = el("button", { type: "submit", textContent: t("Mark as seen") });
  const form = el("form", { class: "seen-form" }, el("label", {}, t("Field official code "), code), button, message);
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
      message.textContent = tr`Not saved. ${error.message}.`;
      button.disabled = false;
    }
  });
  return form;
};

const verification = (alert) => {
  const citizens = alert.citizen_reports ? tr`, ${alert.citizen_reports} citizen ${alert.citizen_reports === 1 ? t("report") : t("reports")}` : "";
  return `${isConfirmed(alert) ? (alert.source === "rain_gauge" ? t("Confirmed by an official rain gauge") : t("Confirmed by a field official")) : t("Not yet confirmed on the ground")}${citizens}`;
};

const smsPreview = (alert) => {
  const box = el("div");
  const draw = () => {
    const text = alert.sms[messageLanguage];
    const parts = smsParts(text);
    const buttons = Object.entries(LANGUAGES).map(([code, label]) => {
      const button = el("button", { type: "button", textContent: label, lang: code });
      button.setAttribute("aria-pressed", String(code === messageLanguage));
      button.addEventListener("click", () => {
        messageLanguage = code;
        draw();
        box.querySelector(`button[lang="${code}"]`).focus();
      });
      return button;
    });
    const picker = el("div", { class: "languages" }, ...buttons);
    picker.setAttribute("role", "group");
    picker.setAttribute("aria-label", t("Message language"));
    box.replaceChildren(
      picker,
      el("p", { class: "sms", lang: messageLanguage, textContent: text }),
      el("p", { class: "note", textContent: tr`${text.length} characters, ${parts} SMS ${parts === 1 ? t("part") : t("parts")}. A preview only, nothing is sent. Translations need review by fluent speakers.` }),
    );
  };
  draw();
  return box;
};

const capTable = ({ cap, zone_name: place }) => {
  const rows = [
    [t("Status"), tr`${cap.status} (not a real alert)`],
    [t("Event"), cap.event],
    [t("Area"), place],
    [t("Urgency"), cap.urgency],
    [t("Severity"), t(cap.severity)],
    [t("Certainty"), cap.certainty],
    [t("Sent"), tr`${formatTime(cap.sent)} IST`],
    [t("Expires"), tr`${formatTime(cap.expires)} IST`],
    [t("Identifier"), cap.identifier],
  ];
  return el("table", { class: "words" }, el("tbody", {}, ...rows.map(([name, value]) => el("tr", {}, el("td", { textContent: name }), el("td", { textContent: value })))));
};

export const alertSections = (alerts, onSeen, canShare) =>
  alerts.map((alert) =>
    el(
      "section",
      { class: `alert tier-${alert.tier}` },
      el("h3", {}, hazardIcon(alert.hazard), `${HAZARDS[alert.hazard]}: ${STAGES[alert.stage]}`),
      el("p", { textContent: alert.advice }),
      el("p", { class: `note${isConfirmed(alert) ? " confirmed" : ""}`, textContent: `${verification(alert)}${fullStop}` }),
      ...[seenStatus(alert)].filter(Boolean),
      ...(canShare ? [shareRow({ text: alert.sms[language], sentences: () => [alert.sms[language]] })] : []),
      el("details", {}, el("summary", { textContent: t("See the text message") }), smsPreview(alert)),
      el("details", {}, el("summary", { textContent: t("For officials") }), ...(alert.first_shown_at && !alert.seen_at ? [seenForm(alert, onSeen)] : []), capTable(alert)),
    ),
  );
