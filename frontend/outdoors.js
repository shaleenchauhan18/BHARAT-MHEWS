import { api, el, formatTime } from "./api.js";
import { fullStop, locale, t, tr } from "./i18n.js";
import { shareRow } from "./share.js";

const byId = (id) => document.getElementById(id);

// Each hour gets one plain instruction. Danger comes first, and missing data is never called safe.
const instruction = ({ heat, lightning }) => {
  if (lightning === "likely") return { tier: "red", title: t("Thunderstorm likely"), text: t("Stay indoors. Stop work in open fields and on roofs.") };
  if (heat === "avoid") {
    const storm = lightning === "possible" ? t(" A thunderstorm is also possible.") : "";
    return { tier: "red", title: t("Too hot for hard work"), text: tr`Rest in the shade and drink water often.${storm}` };
  }
  if (lightning === "possible") return { tier: "yellow", title: t("Thunderstorm possible"), text: t("Stay near shelter. Go in at the first thunder.") };
  if (heat === "unknown" || lightning === "unknown") return { tier: "unknown", title: t("No full forecast"), text: t("Check the sky and official warnings.") };
  if (heat === "breaks") return { tier: "yellow", title: t("Hot"), text: t("Take breaks in the shade during heavy work.") };
  return { tier: "green", title: t("Fine to work"), text: "" };
};

const clock = (time) => new Date(time).toLocaleTimeString(locale, { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit" }).replace(":00", "");
const dayOf = (time) => new Date(time).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });

const toBlocks = (hours) => {
  const blocks = [];
  for (const hour of hours) {
    const advice = instruction(hour);
    const last = blocks.at(-1);
    const end = new Date(new Date(hour.time).getTime() + 3600000);
    if (last && last.title === advice.title && last.text === advice.text) last.end = end;
    else blocks.push({ ...advice, start: new Date(hour.time), end });
  }
  return blocks;
};

const when = ({ start, end }) => {
  const now = new Date();
  const isToday = (time) => dayOf(time) === dayOf(now);
  if (start <= now) return tr`now until ${isToday(end) ? "" : t("tomorrow, ")}${clock(end)}`;
  if (isToday(start)) return tr`${isToday(end) ? t("today, ") : ""}${clock(start)} to ${isToday(end) ? "" : t("tomorrow, ")}${clock(end)}`;
  return tr`tomorrow, ${clock(start)} to ${clock(end)}`;
};

const capital = (text) => text[0].toUpperCase() + text.slice(1);

export const createOutdoors = ({ zones, onArea }) => {
  const select = byId("outside-area");
  let feed = null;

  // A saved forecast can include hours that have already passed.
  const hoursFor = (id) => feed?.zones.find((zone) => zone.zone_id === id)?.hours.filter((hour) => new Date(hour.time).getTime() + 3600000 > Date.now());
  const sampleOnly = () => feed.source_status === "sample_fallback";

  const hours = (blocks) => Math.round((blocks.at(-1).end - blocks[0].start) / 3600000);

  const headline = (blocks, place) => {
    const danger = blocks.find((block) => block.tier === "red");
    if (danger) return tr`${danger.title} in ${place} ${when(danger)}`;
    const care = blocks.find((block) => block.tier === "yellow");
    if (care) return tr`${care.title} in ${place} ${when(care)}`;
    if (blocks.some((block) => block.tier === "unknown")) return tr`The forecast for ${place} is incomplete`;
    return tr`Fine to work outside in ${place} for the next ${hours(blocks)} hours`;
  };

  const render = () => {
    const hours = hoursFor(select.value);
    if (!hours) return;
    if (!hours.length) {
      byId("outside-title").textContent = t("The saved forecast has ended");
      byId("outside-hours").replaceChildren();
      byId("outside-share").replaceChildren();
      byId("outside-note").textContent = t("Connect to the internet for a new forecast. The safety advice below still applies.");
      byId("outside-storms").textContent = t("Not available.");
      return;
    }
    const place = zones.find((zone) => zone.id === select.value).name;
    const blocks = toBlocks(hours);
    byId("outside-title").textContent = sampleOnly() ? t("Live weather is unavailable") : headline(blocks, place);
    byId("outside-hours").replaceChildren(
      ...(sampleOnly() ? [] : blocks).map((block) =>
        el("li", { class: `tier-${block.tier}` }, el("span", { class: "time", textContent: capital(when(block)) }), el("div", {}, el("strong", { textContent: block.title }), block.text)),
      ),
    );
    const saved = feed.saved_at || feed.source_status === "cached_api" ? t("Live weather is unavailable, so this uses the last saved forecast. ") : "";
    byId("outside-note").textContent = sampleOnly()
      ? t("There is no real forecast to show. Check IMD before working outside.")
      : tr`${saved}Forecast from ${formatTime(feed.fetched_at)} IST. Storms can form quickly. If you hear thunder, go inside, whatever this page says.`;
    byId("outside-share").replaceChildren(
      ...(sampleOnly() ? [] : [shareRow({
        text: tr`DEMO, not an official alert. ${byId("outside-title").textContent}. If you hear thunder, go inside. Follow IMD for real warnings.`,
        sentences: () => [byId("outside-title").textContent, ...blocks.map((block) => `${when(block)}: ${block.title}. ${block.text}`)],
      })]),
    );
    const names = (level) => feed.zones.filter((zone) => zone.hours.some((hour) => hour.lightning === level)).map((zone) => zone.zone_name);
    const likely = names("likely");
    const possible = names("possible").filter((name) => !likely.includes(name));
    byId("outside-storms").textContent = sampleOnly()
      ? t("Not available.")
      : [likely.length ? tr`Likely in ${likely.join(", ")}.` : t("None of the 24 places we watch has a thunderstorm in its forecast."), possible.length ? tr`Possible in ${possible.join(", ")}.` : ""].join(" ");
    byId("outside-method").replaceChildren(...feed.notes.map((text) => el("li", { textContent: text })));
  };

  select.replaceChildren(...[...zones].sort((a, b) => a.name.localeCompare(b.name)).map((zone) => new Option(zone.name === zone.state ? zone.name : `${zone.name}, ${zone.state}`, zone.id)));
  select.value = "delhi";
  select.addEventListener("change", () => {
    onArea(select.value);
    render();
  });

  return {
    async load() {
      try {
        feed = await api.outdoors();
        render();
      } catch (error) {
        if (feed) return;
        byId("outside-title").textContent = t("The forecast is not available");
        byId("outside-note").textContent = tr`${error.message}. Check IMD before working outside.`;
      }
    },
    choose(id) {
      select.value = id;
      if (feed) render();
    },
    summary(id) {
      const hours = hoursFor(id);
      if (!hours?.length || sampleOnly()) return [];
      const blocks = toBlocks(hours);
      const level = ["red", "yellow", "unknown"].find((tier) => blocks.some((block) => block.tier === tier));
      const first = blocks.filter((block, index) => block.tier === level && blocks.findIndex((other) => other.title === block.title) === index);
      const text = first.length ? first.map((block) => `${block.title} ${when(block)}${fullStop}`).join(" ") : t("No heat or lightning concern in the forecast.");
      return [el("p", {}, el("strong", { textContent: t("Working outside: ") }), `${text} `, el("a", { href: "#outside", textContent: t("See each hour") }))];
    },
  };
};
