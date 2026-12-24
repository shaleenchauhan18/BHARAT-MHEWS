import { el } from "./api.js";
import { language, t, tr } from "./i18n.js";

const VOICE_LANGUAGE = language === "hi" ? "hi-IN" : "en-IN";
const isLocal = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);

const findVoice = () => speechSynthesis.getVoices().find((voice) => voice.lang.replace("_", "-").toLowerCase().startsWith(language));

// Browsers may list their voices a moment after the page loads.
const waitForVoice = () =>
  new Promise((resolve) => {
    if (findVoice() || speechSynthesis.getVoices().length) {
      resolve(findVoice());
      return;
    }
    const finish = () => resolve(findVoice());
    speechSynthesis.addEventListener("voiceschanged", finish, { once: true });
    setTimeout(finish, 1500);
  });

export const stopSpeaking = () => globalThis.speechSynthesis?.cancel();

const listenButton = (sentences, message) => {
  const button = el("button", { type: "button", textContent: t("Listen") });
  let speaking = false;
  const rest = () => {
    speaking = false;
    button.textContent = t("Listen");
  };
  button.addEventListener("click", async () => {
    if (speaking) {
      stopSpeaking();
      rest();
      return;
    }
    const voice = await waitForVoice();
    if (!voice) {
      message.textContent = t("This device has no voice for this language. You can add one in its settings.");
      return;
    }
    stopSpeaking();
    const speech = new SpeechSynthesisUtterance(sentences().join(" "));
    speech.lang = VOICE_LANGUAGE;
    speech.voice = voice;
    speech.rate = 0.9;
    speech.addEventListener("end", rest);
    speech.addEventListener("error", rest);
    speaking = true;
    button.textContent = t("Stop");
    speechSynthesis.speak(speech);
  });
  return button;
};

const whatsAppLink = (text) => {
  const address = isLocal ? "" : ` ${location.origin}`;
  return el("a", { class: "button", href: `https://wa.me/?text=${encodeURIComponent(text + address)}`, target: "_blank", rel: "noopener noreferrer", textContent: t("Share on WhatsApp") });
};

export const shareRow = ({ text, sentences }) => {
  const message = el("p", { class: "note" });
  message.setAttribute("role", "status");
  const buttons = [whatsAppLink(text)];
  if (globalThis.speechSynthesis) buttons.push(listenButton(sentences, message));
  return el("div", { class: "share" }, ...buttons, message);
};

export const placeMessage = (place, level, time) =>
  tr`DEMO, not an official alert. ${place}: ${level}, ${time}. Normal does not mean safe. Follow IMD for real warnings.`;
