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
        applications: {
          title: "Applications CodeCheck",
          subtitle:
            "Téléchargez l'application Desktop ou installez l'extension VS Code Companion.",
          desktop: {
            title: "Desktop — Salle d'Examen & Cockpit Prof",
            description:
              "Mode examen plein écran, détection Alt+Tab, surveillance du focus et Cockpit Prof local.",
            download: "Télécharger Desktop",
            source: "Voir le code Desktop",
            note:
              "Les binaires officiels sont publiés dans GitHub Releases. Si aucun binaire n'est disponible, utilisez les instructions du code source.",
          },
          vscode: {
            title: "VS Code Companion",
            description:
              "Preuve de frappe, soumission en un clic et débriefing post-TP dans VS Code.",
            install: "Installer dans VS Code",
            vsix: "Versions officielles / VSIX",
            source: "Voir le code de l'extension",
            note:
              "Le lien VS Code ouvre l'URI d'installation. Si l'extension n'est pas encore publiée, utilisez le VSIX dans Releases ou compilez-le depuis le code source.",
          },
        },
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