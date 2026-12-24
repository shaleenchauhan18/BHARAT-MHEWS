// The page is written in English. Each English sentence is also the key to its translation.
const KEY = "mhews-language";

const savedLanguage = () => {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null;
  }
};

export const language = savedLanguage() === "hi" ? "hi" : "en";
export const fullStop = language === "hi" ? "।" : ".";
export const locale = language === "hi" ? "hi-IN-u-nu-latn" : "en-IN";

const loadDictionary = async () => {
  if (language === "en") return {};
  try {
    return await (await fetch(`${language}.json`)).json();
  } catch {
    return {};
  }
};

const dictionary = await loadDictionary();
export const untranslated = new Set();

export const t = (text) => {
  if (language === "en" || typeof text !== "string") return text;
  const found = dictionary[text.trim()];
  if (found === undefined) {
    if (/[A-Za-z]{3}/.test(text)) untranslated.add(text.trim());
    return text;
  }
  return text.replace(text.trim(), () => found);
};

// tr`It may reach ${level} around ${time}.` looks up "It may reach {0} around {1}."
export const tr = (parts, ...values) => {
  const key = parts.reduce((text, part, index) => `${text}{${index - 1}}${part}`);
  const sentence = language === "en" ? key : t(key);
  return sentence.replace(/\{(\d+)\}/g, (_, index) => values[index]);
};

export const switchLanguage = () => {
  try {
    localStorage.setItem(KEY, language === "hi" ? "en" : "hi");
  } catch {}
  location.reload();
};

const translatePage = () => {
  document.documentElement.lang = language === "hi" ? "hi" : "en-IN";
  if (language === "en") return;
  document.title = t(document.title);
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walker.nextNode()) {
    const node = walker.currentNode;
    if (!node.data.trim() || node.parentElement.closest("script, [data-keep]")) continue;
    const text = node.data.replace(/\s+/g, " ");
    node.data = t(text);
  }
  for (const node of document.querySelectorAll("[aria-label]")) node.setAttribute("aria-label", t(node.getAttribute("aria-label")));
};

translatePage();
