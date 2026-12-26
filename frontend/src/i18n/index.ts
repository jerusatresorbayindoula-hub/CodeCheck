import i18n from "i18next";
import { initReactI18next } from "react-i18next";

import en from "./locales/en.json";
import wo from "./locales/wo.json";

const langueEnregistree =
  typeof window !== "undefined"
    ? localStorage.getItem("codecheck-langue")
    : null;

const langueInitiale =
  langueEnregistree === "en" || langueEnregistree === "wo"
    ? langueEnregistree
    : "fr";

i18n.use(initReactI18next).init({
  resources: {
    fr: {
      translation: {
        accueil: "Accueil",
        soumettreTP: "Soumettre un TP",
        enseignant: "Enseignant",
        choisirLangue: "Langue",
        outilsIA: "Outils IA",
      },
    },

    en: {
      translation: en,
    },

    wo: {
      translation: wo,
    },
  },

  lng: langueInitiale,
  fallbackLng: "fr",
  supportedLngs: ["fr", "en", "wo"],

  interpolation: {
    escapeValue: false,
  },
});

i18n.on("languageChanged", (langue: string) => {
  if (typeof window !== "undefined") {
    localStorage.setItem("codecheck-langue", langue);
  }
});

export default i18n;