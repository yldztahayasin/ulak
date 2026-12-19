import i18n from "i18next";
import { useMemo } from "react";
import { initReactI18next, useTranslation } from "react-i18next";
import en from "./locales/en.json";
import tr from "./locales/tr.json";

const LANG_KEY = "stratos.lang";
const initial = localStorage.getItem(LANG_KEY) === "en" ? "en" : "tr";
document.documentElement.lang = initial; // CSS text-transform uses the document language (TR dotted İ)

void i18n.use(initReactI18next).init({
  resources: { tr: { translation: tr }, en: { translation: en } },
  lng: initial,
  fallbackLng: "tr",
  interpolation: { escapeValue: false }, // React already escapes
});

export function setLanguage(lng: "tr" | "en"): void {
  localStorage.setItem(LANG_KEY, lng);
  document.documentElement.lang = lng;
  void i18n.changeLanguage(lng);
}

/** Pick the localized field of a bilingual record (name_tr / name_en, title_tr / title_en...). */
export function useLocalized() {
  const { i18n: inst } = useTranslation();
  const lang = inst.language === "en" ? "en" : "tr";
  return useMemo(() => localizers(lang), [lang]);
}

function localizers(lang: "tr" | "en") {
  return {
    lang,
    name: (o: { name_tr: string; name_en: string } | undefined | null) => (o ? (lang === "en" ? o.name_en : o.name_tr) : ""),
    /** Translated title if available, else the original-language title. */
    title: (e: { title: string; title_tr: string | null; title_en: string | null }) =>
      (lang === "en" ? e.title_en : e.title_tr) ?? e.title,
    date: (iso: string | null | undefined) =>
      iso ? new Date(iso.length === 10 ? `${iso}T00:00:00Z` : iso).toLocaleDateString(lang === "en" ? "en-GB" : "tr-TR", { timeZone: "UTC" }) : "—",
  };
}

export default i18n;
