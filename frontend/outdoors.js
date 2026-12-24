import { api, el, formatTime } from "./api.js";

const byId = (id) => document.getElementById(id);

// Each hour gets one plain instruction. Danger comes first, and missing data is never called safe.
const instruction = ({ heat, lightning }) => {
  if (lightning === "likely") return { tier: "red", title: "Thunderstorm likely", text: "Stay indoors. Stop work in open fields and on roofs." };
  if (heat === "avoid") {
    const storm = lightning === "possible" ? " A thunderstorm is also possible." : "";
    return { tier: "red", title: "Too hot for hard work", text: `Rest in the shade and drink water often.${storm}` };
  }
  if (lightning === "possible") return { tier: "yellow", title: "Thunderstorm possible", text: "Stay near shelter. Go in at the first thunder." };
  if (heat === "unknown" || lightning === "unknown") return { tier: "unknown", title: "No full forecast", text: "Check the sky and official warnings." };
  if (heat === "breaks") return { tier: "yellow", title: "Hot", text: "Take breaks in the shade during heavy work." };
  return { tier: "green", title: "Fine to work", text: "" };
};

const clock = (time) => new Date(time).toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "numeric", minute: "2-digit" }).replace(":00", "");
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
  if (start <= now) return `now until ${isToday(end) ? "" : "tomorrow, "}${clock(end)}`;
  if (isToday(start)) return `${isToday(end) ? "today, " : ""}${clock(start)} to ${isToday(end) ? "" : "tomorrow, "}${clock(end)}`;
  return `tomorrow, ${clock(start)} to ${clock(end)}`;
};

const capital = (text) => text[0].toUpperCase() + text.slice(1);

export const createOutdoors = ({ zones, onArea }) => {
  const select = byId("outside-area");
  let feed = null;

  const hoursFor = (id) => feed?.zones.find((zone) => zone.zone_id === id)?.hours;
  const sampleOnly = () => feed.source_status === "sample_fallback";

  const headline = (blocks, place) => {
    const danger = blocks.find((block) => block.tier === "red");
    if (danger) return `${danger.title} in ${place} ${when(danger)}`;
    const care = blocks.find((block) => block.tier === "yellow");
    if (care) return `${care.title} in ${place} ${when(care)}`;
    if (blocks.some((block) => block.tier === "unknown")) return `The forecast for ${place} is incomplete`;
    return `Fine to work outside in ${place} for the next 24 hours`;
  };

  const render = () => {
    const hours = hoursFor(select.value);
    if (!hours) return;
    const place = zones.find((zone) => zone.id === select.value).name;
    const blocks = toBlocks(hours);
    byId("outside-title").textContent = sampleOnly() ? "Live weather is unavailable" : headline(blocks, place);
    byId("outside-hours").replaceChildren(
      ...(sampleOnly() ? [] : blocks).map((block) =>
        el("li", { class: `tier-${block.tier}` }, el("span", { class: "time", textContent: capital(when(block)) }), el("div", {}, el("strong", { textContent: block.title }), block.text)),
      ),
    );
    const saved = feed.source_status === "cached_api" ? "Live weather is unavailable, so this uses the last saved forecast. " : "";
    byId("outside-note").textContent = sampleOnly()
      ? "There is no real forecast to show. Check IMD before working outside."
      : `${saved}Forecast from ${formatTime(feed.fetched_at)} IST. Storms can form quickly. If you hear thunder, go inside, whatever this page says.`;
    const names = (level) => feed.zones.filter((zone) => zone.hours.some((hour) => hour.lightning === level)).map((zone) => zone.zone_name);
    const likely = names("likely");
    const possible = names("possible").filter((name) => !likely.includes(name));
    byId("outside-storms").textContent = sampleOnly()
      ? "Not available."
      : [likely.length ? `Likely in ${likely.join(", ")}.` : "None of the 24 places we watch has a thunderstorm in its forecast.", possible.length ? `Possible in ${possible.join(", ")}.` : ""].join(" ");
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
        byId("outside-title").textContent = "The forecast is not available";
        byId("outside-note").textContent = `${error.message}. Check IMD before working outside.`;
      }
    },
    choose(id) {
      select.value = id;
      if (feed) render();
    },
    summary(id) {
      const hours = hoursFor(id);
      if (!hours || sampleOnly()) return [];
      const blocks = toBlocks(hours);
      const level = ["red", "yellow", "unknown"].find((tier) => blocks.some((block) => block.tier === tier));
      const first = blocks.filter((block, index) => block.tier === level && blocks.findIndex((other) => other.title === block.title) === index);
      const text = first.length ? first.map((block) => `${block.title} ${when(block)}.`).join(" ") : "No heat or lightning concern in the forecast.";
      return [el("p", {}, el("strong", { textContent: "Working outside: " }), `${text} `, el("a", { href: "#outside", textContent: "See each hour" }))];
    },
  };
};
