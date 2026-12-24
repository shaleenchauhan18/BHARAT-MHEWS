import { api, el, formatTime } from "./api.js";
import { t, tr } from "./i18n.js";
import { hazardIcon } from "./icons.js";

const STEP_MS = 800;
const byId = (id) => document.getElementById(id);

export const createReplay = ({ onStart, onStep, onExit }) => {
  const slider = byId("replay-slider");
  const play = byId("replay-play");
  const note = byId("replay-note");
  const loaded = new Map();
  const buttons = new Map();
  let current = null;
  let timer = null;
  let scenarios = [];
  let request = 0;

  const pause = () => {
    clearInterval(timer);
    timer = null;
    play.textContent = t("Play");
  };

  const showStep = () => {
    const index = Number(slider.value);
    const frame = current.frames[index];
    const hours = Math.abs(frame.offset_hours);
    const label = `${hours ? tr`${hours} ${hours === 1 ? t("hour") : t("hours")} before` : t("The disaster")} · ${formatTime(frame.time)}`;
    byId("replay-time").textContent = label;
    slider.setAttribute("aria-valuetext", label);
  };

  const step = (index) => {
    slider.value = index;
    showStep();
    onStep(index);
  };

  const markChoice = () => buttons.forEach((button, id) => button.setAttribute("aria-pressed", String(id === current?.id)));

  const start = async (scenario) => {
    const turn = ++request;
    pause();
    note.textContent = t("Loading replay…");
    try {
      if (!loaded.has(scenario.id)) loaded.set(scenario.id, await api.replay(scenario.id));
    } catch (error) {
      if (turn === request) note.textContent = tr`Could not load the replay. ${error.message}.`;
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
    showStep();
    await onStart(current);
  };

  const exit = () => {
    request += 1;
    pause();
    current = null;
    note.textContent = "";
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
    play.textContent = t("Pause");
    timer = setInterval(() => {
      const next = Number(slider.value) + 1;
      step(next);
      if (next >= last) pause();
    }, STEP_MS);
  });

  return {
    exit,
    startFirst: () => scenarios.length && start(scenarios[0]),
    async load() {
      try {
        const { replays } = await api.replays();
        scenarios = replays;
        for (const scenario of replays) {
          const button = el("button", { type: "button" }, hazardIcon(scenario.hazard), scenario.title);
          button.addEventListener("click", () => start(scenario));
          buttons.set(scenario.id, button);
        }
        byId("replay-choices").replaceChildren(...buttons.values());
        markChoice();
      } catch (error) {
        note.textContent = tr`Could not load the replays. ${error.message}.`;
      }
    },
  };
};
