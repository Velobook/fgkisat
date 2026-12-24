"use strict";

(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.I18n = factory();
})(typeof self !== "undefined" ? self : this, function () {
  const SUPPORTED = ["fi", "en", "fr", "et", "lv", "lt"];
  const STORAGE_KEY = "fgkisat.language";
  let current = "fi";
  let messages = {};
  let fallback = {};

  function localeFor(language) {
    return { fi: "fi-FI", en: "en-GB", fr: "fr-FR", et: "et-EE", lv: "lv-LV", lt: "lt-LT" }[language] || "fi-FI";
  }

  function detect() {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (SUPPORTED.includes(saved)) return saved;
    } catch (_) {}
    const languages = navigator.languages || [navigator.language];
    for (const value of languages || []) {
      const code = String(value || "").slice(0, 2).toLowerCase();
      if (SUPPORTED.includes(code)) return code;
    }
    return "fi";
  }

  function getPath(obj, key) {
    return key.split(".").reduce((value, part) => value == null ? undefined : value[part], obj);
  }

  function interpolate(text, variables) {
    return String(text).replace(/\{([\w.-]+)\}/g, (_, key) =>
      variables && Object.prototype.hasOwnProperty.call(variables, key) ? String(variables[key]) : `{${key}}`);
  }

  function t(key, variables = {}) {
    const value = getPath(messages, key);
    const text = value == null ? getPath(fallback, key) : value;
    return text == null ? key : interpolate(text, variables);
  }

  async function load(language) {
    const response = await fetch(`i18n/${language}.json`, { cache: "no-cache" });
    if (!response.ok) throw new Error(`Translation load failed: ${language}`);
    return response.json();
  }

  function applyAttributes(rootElement = document) {
    rootElement.querySelectorAll("[data-i18n]").forEach((element) => {
      element.textContent = t(element.dataset.i18n);
    });
    rootElement.querySelectorAll("[data-i18n-placeholder]").forEach((element) => {
      element.setAttribute("placeholder", t(element.dataset.i18nPlaceholder));
    });
    rootElement.querySelectorAll("[data-i18n-title]").forEach((element) => {
      element.setAttribute("title", t(element.dataset.i18nTitle));
    });
    rootElement.querySelectorAll("[data-i18n-aria-label]").forEach((element) => {
      element.setAttribute("aria-label", t(element.dataset.i18nAriaLabel));
    });
    rootElement.querySelectorAll("[data-i18n-alt]").forEach((element) => {
      element.setAttribute("alt", t(element.dataset.i18nAlt));
    });
    rootElement.querySelectorAll("[data-i18n-content]").forEach((element) => {
      element.setAttribute("content", t(element.dataset.i18nContent));
    });
  }

  function apply() {
    document.documentElement.lang = current;
    applyAttributes(document);
  }

  async function init() {
    fallback = await load("fi");
    current = detect();
    messages = current === "fi" ? fallback : await load(current);
    apply();
    return api;
  }

  async function setLanguage(language) {
    if (!SUPPORTED.includes(language)) return;
    const next = await load(language);
    current = language;
    messages = language === "fi" ? fallback : next;
    try { localStorage.setItem(STORAGE_KEY, language); } catch (_) {}
    apply();
    document.dispatchEvent(new CustomEvent("i18n:changed", { detail: { language } }));
  }

  const api = {
    SUPPORTED,
    STORAGE_KEY,
    init,
    setLanguage,
    t,
    get current() { return current; },
    get locale() { return localeFor(current); },
    get messages() { return messages; },
    formatDate(value, options) {
      if (!value) return "";
      const date = value instanceof Date ? value : new Date(value);
      return date.toLocaleString(localeFor(current), options);
    },
    formatNumber(value, options) {
      return new Intl.NumberFormat(localeFor(current), options).format(value);
    },
    apply,
  };

  api.ready = init();
  return api;
});
