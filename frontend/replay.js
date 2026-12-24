import { TIERS, api, el, formatTime } from "./api.js";

const STEP_MS = 800;
const byId = (id) => document.getElementById(id);

export const createReplay = ({ onStart, onStep, onExit }) => {
  const slider = byId("replay-slider");
  const play = byId("replay-play");
  const note = byId("replay-note");
  const intro = note.textContent;
  const loaded = new Map();
  const buttons = new Map();
  let current = null;
  let timer = null;
  let request = 0;

  const pause = () => {
    clearInterval(timer);
    timer = null;
    play.textContent = "Play";
  };

  const showStep = () => {
    const index = Number(slider.value);
    const frame = current.frames[index];
    const label = `T−${Math.abs(frame.offset_hours)}h · ${formatTime(frame.time)} IST`;
    byId("replay-time").textContent = label;
    slider.setAttribute("aria-valuetext", label);
    for (const steps of byId("replay-paths").querySelectorAll(".replay-steps")) {
      [...steps.children].forEach((step, position) => step.classList.toggle("past", position <= index));
    }
  };

  const step = (index) => {
    slider.value = index;
    showStep();
    onStep(index);
  };

  const drawPaths = () => {
    const names = new Map(current.frames[0].feed.zones.map((zone) => [zone.id, zone.name]));
    byId("replay-paths").replaceChildren(
      ...current.zone_ids.map((id) => {
        const tiers = current.frames.map(({ feed }) => feed.zones.find((zone) => zone.id === id).tier);
        const steps = el("div", { class: "replay-steps" }, ...tiers.map((tier) => el("i", { class: `tier-${tier}`, title: TIERS[tier].label })));
        const changes = tiers.filter((tier, index) => tier !== tiers[index - 1]).map((tier) => TIERS[tier].label);
        steps.setAttribute("role", "img");
        steps.setAttribute("aria-label", `Composite risk over 24 hours: ${changes.join(", then ")}`);
        return el("div", { class: "replay-path" }, el("span", { textContent: names.get(id) }), steps);
      }),
    );
  };

  const markChoice = () => buttons.forEach((button, id) => button.setAttribute("aria-pressed", String(id === current?.id)));

  const start = async (scenario) => {
    const turn = ++request;
    pause();
    note.textContent = "Loading replay…";
    try {
      if (!loaded.has(scenario.id)) loaded.set(scenario.id, await api.replay(scenario.id));
    } catch (error) {
      if (turn === request) note.textContent = `Could not load the replay. ${error.message}.`;
      return;
    }
    if (turn !== request) return;
    current = loaded.get(scenario.id);
    note.textContent = current.summary;
    slider.max = current.frames.length - 1;
    slider.value = 0;
    byId("replay-player").hidden = false;
    byId("replay-limits").replaceChildren(...current.limits.map((text) => el("li", { textContent: text })));
    markChoice();
    drawPaths();
    showStep();
    await onStart(current);
  };

  const exit = () => {
    request += 1;
    pause();
    current = null;
    note.textContent = intro;
    byId("replay-player").hidden = true;
    markChoice();
    onExit();
  };

  slider.addEventListener("input", () => {
    pause();
    step(Number(slider.value));
  });
  play.addEventListener("click", () => {
    if (timer) {
      pause();
      return;
    }
    const last = current.frames.length - 1;
    if (Number(slider.value) === last) step(0);
    play.textContent = "Pause";
    timer = setInterval(() => {
      const next = Number(slider.value) + 1;
      step(next);
      if (next >= last) pause();
    }, STEP_MS);
  });

  return {
    exit,
    async load() {
      try {
        const { replays } = await api.replays();
        for (const scenario of replays) {
          const button = el("button", { type: "button", textContent: scenario.title });
          button.addEventListener("click", () => start(scenario));
          buttons.set(scenario.id, button);
        }
        byId("replay-choices").replaceChildren(...buttons.values());
        markChoice();
      } catch (error) {
        note.textContent = `Could not load the replays. ${error.message}.`;
      }
    },
  };
};
