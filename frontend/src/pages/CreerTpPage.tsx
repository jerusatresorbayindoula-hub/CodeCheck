
import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  CheckCircle2,
  FlaskConical,
  Loader2,
  Lock,
  Package,
  PenLine,
  Plus,
  Trash2,
} from "lucide-react";
import { createAssignment, getAssignment } from "../api/client";
import { useAuth } from "../context/AuthContext";
import type { AssignmentOut, TestCaseSpec } from "../types/api";
import "./CreerTpPage.css";

type Langue = "fr" | "en" | "wo";

const traductions: Record<Langue, Record<string, string>> = {
  fr: {
    etiquette: "CODECHECK · ESPACE ENSEIGNANT",
    titre: "Créer un TP",
    introduction:
      "Préparez un nouveau travail pratique avec ses cas de test et ses dépendances Docker éventuelles.",
    connexionRequise: "Connexion enseignant requise",
    connexionExplication:
      "Connectez-vous d'abord dans l'espace enseignant pour créer un TP associé à votre classe.",
    espaceEnseignant: "espace enseignant",
    preparer: "Préparez votre exercice",
    champsObligatoires: "Les champs marqués d'un astérisque (*) sont obligatoires.",
    informations: "Informations générales",
    informationsDescription: "Présentez le travail pratique aux étudiants.",
    titreTp: "Titre du TP *",
    titrePlaceholder: "Ex. : TP3 — Algorithmes de tri en Python",
    classe: "Code de la classe *",
    classePlaceholder: "Ex. : L3GL-ISI",
    description: "Description *",
    descriptionPlaceholder: "Présentez brièvement les objectifs de ce TP...",
    parametres: "Paramètres de programmation et sandbox Docker",
    parametresDescription:
      "Précisez le fichier cible analysé et les bibliothèques Python nécessaires à l'image Docker du TP.",
    langage: "Langage de programmation *",
    fichierCible: "Fichier cible analysé *",
    fichierPlaceholder: "Ex. : tri.py",
    dependances: "Dépendances Python (facultatif — construction Docker dynamique)",
    dependancesPlaceholder:
      "Ex. : numpy==2.1.3, pandas (laisser vide pour l'image standard)",
    casTest: "Cas de test vérifiés côté serveur",
    casDescription:
      "Le conteneur Docker exécute les fonctions de l'étudiant ; les résultats attendus restent sur le serveur.",
    casPublics: "Cas de test publics (40 % de la note)",
    casPublicsDescription:
      "Arguments au format JSON, par exemple [[3, 1, 2]] pour trier([3, 1, 2]).",
    casCaches: "Cas de test cachés du défi (30 % de la note)",
    casCachesDescription:
      "Utilisés après la modification du défi. Ils ne sont jamais montrés à l'étudiant.",
    ajouterCas: "Ajouter un cas",
    fonctionPlaceholder: "Fonction (ex. : trier)",
    argumentsPlaceholder: "Arguments JSON (ex. : [[3,1,2]])",
    attenduPlaceholder: "Résultat attendu (ex. : [1, 2, 3])",
    exceptionPlaceholder: "Ex. : ValueError",
    exception: "Exception",
    supprimerCas: "Supprimer ce cas",
    consignesTitre: "Consignes et défi de modification",
    consignesDescription:
      "Expliquez précisément ce que les étudiants doivent modifier pendant le défi chronométré.",
    consignes: "Consignes *",
    consignesPlaceholder:
      "Ex. : Modifiez trier(liste) pour supprimer les doublons et lever ValueError si la liste est vide...",
    erreurChamps: "Veuillez remplir tous les champs obligatoires.",
    erreurJson: "Vérifiez le format JSON de vos cas de test.",
    erreurFonction: "nom de fonction requis.",
    erreurArguments: "arguments JSON invalides (ex. : [[3, 1, 2]]).",
    erreurListe: "Doit être une liste JSON, ex. : [[10, 14, 16]]",
    erreurCreation:
      "Impossible d'enregistrer le TP. Vérifiez votre connexion enseignant.",
    cree: "TP créé avec succès !",
    identifiant: "Identifiant",
    classeMessage: "classe",
    constructionImage: "Construction de l'image Docker",
    enCours: "en cours...",
    imagePrete: "Image sandbox prête :",
    casServeur: "cas public(s) configuré(s) sur le serveur",
    echecBuild: "Échec de la construction Docker",
    reinitialiser: "Réinitialiser",
    enregistrement: "Enregistrement...",
    creerPublier: "Créer et publier le TP →",
    retour: "← Retour à l'espace enseignant",
    erreurGenerique: "Vérifiez le format JSON de vos cas de test.",
  },
  en: {
    etiquette: "CODECHECK · TEACHER AREA",
    titre: "Create an assignment",
    introduction:
      "Prepare a new practical assignment with its own test cases and optional Docker dependencies.",
    connexionRequise: "Teacher login required",
    connexionExplication:
      "Sign in to the teacher area first to create an assignment for your class.",
    espaceEnseignant: "teacher area",
    preparer: "Prepare your exercise",
    champsObligatoires: "Fields marked with an asterisk (*) are required.",
    informations: "General information",
    informationsDescription: "Introduce the practical assignment to students.",
    titreTp: "Assignment title *",
    titrePlaceholder: "E.g. Assignment 3 — Sorting algorithms in Python",
    classe: "Class code *",
    classePlaceholder: "E.g. L3GL-ISI",
    description: "Description *",
    descriptionPlaceholder: "Briefly describe the objectives of this assignment...",
    parametres: "Programming settings and Docker sandbox",
    parametresDescription:
      "Specify the target file to analyze and the Python libraries required for the assignment's Docker image.",
    langage: "Programming language *",
    fichierCible: "Target file to analyze *",
    fichierPlaceholder: "E.g. sorting.py",
    dependances: "Python dependencies (optional — dynamic Docker build)",
    dependancesPlaceholder:
      "E.g. numpy==2.1.3, pandas (leave empty to use the standard image)",
    casTest: "Server-verified test cases",
    casDescription:
      "The Docker container runs the student's functions; expected results remain on the server.",
    casPublics: "Public test cases (40% of the grade)",
    casPublicsDescription:
      "Arguments in JSON format, e.g. [[3, 1, 2]] for sort([3, 1, 2]).",
    casCaches: "Hidden challenge tests (30% of the grade)",
    casCachesDescription:
      "Used after the challenge modification. They are never shown to the student.",
    ajouterCas: "Add a test case",
    fonctionPlaceholder: "Function (e.g. sort)",
    argumentsPlaceholder: "JSON arguments (e.g. [[3,1,2]])",
    attenduPlaceholder: "Expected result (e.g. [1, 2, 3])",
    exceptionPlaceholder: "E.g. ValueError",
    exception: "Exception",
    supprimerCas: "Delete this test case",
    consignesTitre: "Instructions and code modification challenge",
    consignesDescription:
      "Explain exactly what students must change during the timed challenge.",
    consignes: "Instructions *",
    consignesPlaceholder:
      "E.g. Modify sort_list(list) to remove duplicates and raise ValueError if the list is empty...",
    erreurChamps: "Please fill in all required fields.",
    erreurJson: "Check the JSON format of your test cases.",
    erreurFonction: "function name is required.",
    erreurArguments: "invalid JSON arguments (e.g. [[3, 1, 2]]).",
    erreurListe: "Must be a JSON list, e.g. [[10, 14, 16]]",
    erreurCreation:
      "Unable to save the assignment. Check your teacher connection.",
    cree: "Assignment created successfully!",
    identifiant: "ID",
    classeMessage: "class",
    constructionImage: "Building Docker image",
    enCours: "in progress...",
    imagePrete: "Sandbox image ready:",
    casServeur: "public test case(s) configured on the server",
    echecBuild: "Docker build failed",
    reinitialiser: "Reset",
    enregistrement: "Saving...",
    creerPublier: "Create and publish assignment →",
    retour: "← Back to teacher area",
    erreurGenerique: "Check the JSON format of your test cases.",
  },
  wo: {
    etiquette: "CODECHECK · BÉRÉBU JÀNGALEKAT",
    titre: "Sos TP",
    introduction:
      "Waajal TP bu bees ak test yi, ak dépendances Docker yi nga soxla.",
    connexionRequise: "Danga war a dugg ni jàngalekat",
    connexionExplication:
      "Duggal ci bérébu jàngalekat bi ngir sos TP bu aju ci sa klase.",
    espaceEnseignant: "bérébu jàngalekat",
    preparer: "Waajal sa jàngat",
    champsObligatoires: "Fii ñu màndargaal ak (*) war nañu ko feesal.",
    informations: "Xibaar yu njëkk",
    informationsDescription: "Leeralal taalibe yi li TP bi di jàngale.",
    titreTp: "Tur wi ci TP bi *",
    titrePlaceholder: "Misaal: TP3 — Yoonu tëralin ci Python",
    classe: "Kod bu klase bi *",
    classePlaceholder: "Misaal: L3GL-ISI",
    description: "Leeral *",
    descriptionPlaceholder: "Waxal ci lu gàtt li TP bi war a jàngale...",
    parametres: "Tànneef yi ak Docker sandbox",
    parametresDescription:
      "Tëralal fichier bi ñuy seet ak bibliothèque Python yi image Docker bi soxla.",
    langage: "Làkk bu programmasyon *",
    fichierCible: "Fichier bi ñuy seet *",
    fichierPlaceholder: "Misaal: tri.py",
    dependances: "Dépendances Python (du war — Docker bu bees)",
    dependancesPlaceholder:
      "Misaal: numpy==2.1.3, pandas (bul bind dara ngir jëfandikoo image bu njëkk)",
    casTest: "Test yi serveur bi di seet",
    casDescription:
      "Docker bi dafay doxal kodu taalibe bi; tontu yi ñu seet des nañu ci serveur bi.",
    casPublics: "Test yu ñépp man a gis (40 % ci note bi)",
    casPublicsDescription:
      "Argument yi ci JSON, misaal [[3, 1, 2]] ngir tëral [3, 1, 2].",
    casCaches: "Test yi nëbbu ci défi bi (30 % ci note bi)",
    casCachesDescription:
      "Ñu jëfandikoo leen gannaaw soppi défi bi. Taalibe bi du leen gis.",
    ajouterCas: "Yokk benn test",
    fonctionPlaceholder: "Fonction (misaal: trier)",
    argumentsPlaceholder: "Argument JSON (misaal: [[3,1,2]])",
    attenduPlaceholder: "Tontu bi ñu seet (misaal: [1, 2, 3])",
    exceptionPlaceholder: "Misaal: ValueError",
    exception: "Exception",
    supprimerCas: "Màbb test bii",
    consignesTitre: "Ndigal yi ak défi soppi kod",
    consignesDescription:
      "Leeralal li taalibe yi war a soppi ci biir waxtu wi ñu leen jox.",
    consignes: "Ndigal yi *",
    consignesPlaceholder:
      "Misaal: Soppi fonction bi ngir dindi doublons yi te joxe ValueError su liste bi féexee...",
    erreurChamps: "Feesalal bépp béréb bu am solo.",
    erreurJson: "Seetal format JSON bu test yi.",
    erreurFonction: "Tur fonction bi amul.",
    erreurArguments: "Argument JSON bi jubul (misaal: [[3, 1, 2]]).",
    erreurListe: "War na doon liste JSON, misaal [[10, 14, 16]]",
    erreurCreation: "Mëneesul aar TP bi. Seetal sa connexion jàngalekat.",
    cree: "TP bi sos nañu ko!",
    identifiant: "Nimero",
    classeMessage: "klase",
    constructionImage: "Mi ngi sos image Docker",
    enCours: "mi ngi dox...",
    imagePrete: "Image sandbox pare na:",
    casServeur: "test yu ñépp man a gis ñu tëral ci serveur",
    echecBuild: "Sos Docker bi antuwul",
    reinitialiser: "Delloo ci ndoorte",
    enregistrement: "Mi ngi aar...",
    creerPublier: "Sos te yónnee TP bi →",
    retour: "← Dellu ci bérébu jàngalekat",
    erreurGenerique: "Seetal format JSON bu test yi.",
  },
};

interface CaseRow {
  functionName: string;
  argsJson: string;
  expected: string;
  isException: boolean;
}

function parseDependenciesInput(raw: string): string[] {
  return raw
    .split(/[\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function parseCaseRows(
  rows: CaseRow[],
  label: string,
  t: (key: string) => string
): TestCaseSpec[] {
  const result: TestCaseSpec[] = [];

  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];

    if (!r.functionName.trim() && !r.expected.trim()) continue;

    if (!r.functionName.trim()) {
      throw new Error(`${label} #${i + 1} : ${t("erreurFonction")}`);
    }

    let parsedArgs: unknown[];

    try {
      const val = JSON.parse(r.argsJson.trim() || "[]");

      if (!Array.isArray(val)) {
        throw new Error(t("erreurListe"));
      }

      parsedArgs = val;
    } catch (err) {
      if (err instanceof Error && err.message === t("erreurListe")) {
        throw new Error(`${label} #${i + 1} : ${t("erreurListe")}`);
      }

      throw new Error(`${label} #${i + 1} : ${t("erreurArguments")}`);
    }

    result.push({
      name: `${label.toLowerCase().replace(/\s+/g, "_")}_${i + 1}_${r.functionName.trim()}`,
      function: r.functionName.trim(),
      args: parsedArgs,
      expected: r.expected.trim(),
      is_exception: r.isException,
    });
  }

  return result;
}

function CreerTpPage() {
  const { i18n } = useTranslation();
  const langueBrute = i18n.resolvedLanguage?.split("-")[0];
  const langue: Langue =
    langueBrute === "en" || langueBrute === "wo" ? langueBrute : "fr";

  const t = (key: string) => traductions[langue][key] ?? traductions.fr[key] ?? key;

  const { user } = useAuth();
  const isTeacher = user?.role === "teacher";
  const defaultClass = user?.classes?.[0]?.code || "L3GL-ISI";

  const [titre, setTitre] = useState("");
  const [classCode, setClassCode] = useState(defaultClass);
  const [description, setDescription] = useState("");
  const [langage, setLangage] = useState("Python");
  const [targetFile, setTargetFile] = useState("tri.py");
  const [dependenciesRaw, setDependenciesRaw] = useState("");
  const [consignes, setConsignes] = useState("");
  const [publicCases, setPublicCases] = useState<CaseRow[]>([
    { functionName: "", argsJson: "[]", expected: "", isException: false },
  ]);
  const [hiddenCases, setHiddenCases] = useState<CaseRow[]>([
    { functionName: "", argsJson: "[]", expected: "", isException: false },
  ]);
  const [message, setMessage] = useState("");
  const [erreur, setErreur] = useState("");
  const [envoi, setEnvoi] = useState(false);
  const [createdTp, setCreatedTp] = useState<AssignmentOut | null>(null);

  useEffect(() => {
    if (!createdTp || createdTp.image_status !== "building") return;

    let actif = true;

    const timer = window.setInterval(async () => {
      try {
        const updated = await getAssignment(createdTp.id);

        if (actif) {
          setCreatedTp(updated);

          if (updated.image_status !== "building") {
            window.clearInterval(timer);
          }
        }
      } catch {
        // Ignore une erreur ponctuelle de polling.
      }
    }, 2500);

    return () => {
      actif = false;
      window.clearInterval(timer);
    };
  }, [createdTp]);

  async function creerTp(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setMessage("");
    setErreur("");
    setCreatedTp(null);

    if (!titre.trim() || !description.trim() || !consignes.trim()) {
      setErreur(t("erreurChamps"));
      return;
    }

    let pubSpecs: TestCaseSpec[] = [];
    let hidSpecs: TestCaseSpec[] = [];

    try {
      pubSpecs = parseCaseRows(publicCases, t("casPublics"), t);
      hidSpecs = parseCaseRows(hiddenCases, t("casCaches"), t);
    } catch (parseErr) {
      setErreur(
        parseErr instanceof Error ? parseErr.message : t("erreurGenerique")
      );
      return;
    }

    const deps =
      langage.toLowerCase() === "python"
        ? parseDependenciesInput(dependenciesRaw)
        : [];

    setEnvoi(true);

    try {
      const created = await createAssignment({
        class_code: classCode.trim() || defaultClass,
        title: titre.trim(),
        description: description.trim(),
        instructions: consignes.trim(),
        language: langage.toLowerCase(),
        challenge_target_file: targetFile.trim() || "stats.py",
        challenge_prompt: consignes.trim(),
        public_test_cases: pubSpecs,
        hidden_test_cases: hidSpecs,
        dependencies: deps,
      });

      setCreatedTp(created);
      setMessage(
        `${t("cree")} ${t("identifiant")} : ${created.id} (${t("classeMessage")} ${created.class_code}).`
      );

      setTitre("");
      setDescription("");
      setConsignes("");
      setDependenciesRaw("");
      setPublicCases([
        { functionName: "", argsJson: "[]", expected: "", isException: false },
      ]);
      setHiddenCases([
        { functionName: "", argsJson: "[]", expected: "", isException: false },
      ]);
    } catch (err) {
      setErreur(
        err instanceof Error ? err.message : t("erreurCreation")
      );
    } finally {
      setEnvoi(false);
    }
  }

  function reinitialiserFormulaire() {
    setTitre("");
    setClassCode(defaultClass);
    setDescription("");
    setLangage("Python");
    setTargetFile("tri.py");
    setDependenciesRaw("");
    setConsignes("");
    setPublicCases([
      { functionName: "", argsJson: "[]", expected: "", isException: false },
    ]);
    setHiddenCases([
      { functionName: "", argsJson: "[]", expected: "", isException: false },
    ]);
    setMessage("");
    setErreur("");
    setCreatedTp(null);
  }

  function renderCaseTable(
    title: string,
    subtitle: string,
    rows: CaseRow[],
    setRows: (next: CaseRow[]) => void
  ) {
    return (
      <div style={{ marginTop: "14px" }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: "8px",
            marginBottom: "8px",
            flexWrap: "wrap",
          }}
        >
          <div>
            <strong style={{ fontSize: "14px" }}>{title}</strong>
            <p
              style={{
                margin: "2px 0 0",
                fontSize: "12px",
                color: "var(--texte-secondaire)",
              }}
            >
              {subtitle}
            </p>
          </div>

          <button
            type="button"
            onClick={() =>
              setRows([
                ...rows,
                { functionName: "", argsJson: "[]", expected: "", isException: false },
              ])
            }
            style={{
              padding: "6px 10px",
              borderRadius: "8px",
              border: "1px solid var(--bleu)",
              background: "rgba(38, 132, 255, 0.14)",
              color: "var(--bleu-clair)",
              fontSize: "12px",
              fontWeight: 600,
              cursor: "pointer",
              display: "inline-flex",
              alignItems: "center",
              gap: "4px",
            }}
          >
            <Plus size={14} /> {t("ajouterCas")}
          </button>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
          {rows.map((row, idx) => (
            <div
              key={idx}
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 1.2fr 1fr auto auto",
                gap: "8px",
                alignItems: "center",
              }}
            >
              <input
                type="text"
                placeholder={t("fonctionPlaceholder")}
                value={row.functionName}
                onChange={(e) => {
                  const copy = [...rows];
                  copy[idx] = { ...copy[idx], functionName: e.target.value };
                  setRows(copy);
                }}
              />

              <input
                type="text"
                placeholder={t("argumentsPlaceholder")}
                value={row.argsJson}
                onChange={(e) => {
                  const copy = [...rows];
                  copy[idx] = { ...copy[idx], argsJson: e.target.value };
                  setRows(copy);
                }}
              />

              <input
                type="text"
                placeholder={
                  row.isException
                    ? t("exceptionPlaceholder")
                    : t("attenduPlaceholder")
                }
                value={row.expected}
                onChange={(e) => {
                  const copy = [...rows];
                  copy[idx] = { ...copy[idx], expected: e.target.value };
                  setRows(copy);
                }}
              />

              <label
                style={{
                  fontSize: "12px",
                  display: "inline-flex",
                  alignItems: "center",
                  gap: "4px",
                  whiteSpace: "nowrap",
                  color: "var(--texte-secondaire)",
                }}
              >
                <input
                  type="checkbox"
                  checked={row.isException}
                  onChange={(e) => {
                    const copy = [...rows];
                    copy[idx] = { ...copy[idx], isException: e.target.checked };
                    setRows(copy);
                  }}
                />
                {t("exception")}
              </label>

              <button
                type="button"
                aria-label={t("supprimerCas")}
                title={t("supprimerCas")}
                onClick={() => setRows(rows.filter((_, i) => i !== idx))}
                disabled={rows.length <= 1}
                style={{
                  background: "transparent",
                  border: "1px solid var(--bordure)",
                  borderRadius: "8px",
                  padding: "7px",
                  color: "var(--texte-secondaire)",
                  cursor: rows.length <= 1 ? "not-allowed" : "pointer",
                  opacity: rows.length <= 1 ? 0.4 : 1,
                }}
              >
                <Trash2 size={14} />
              </button>
            </div>
          ))}
        </div>
      </div>
    );
  }

  return (
    <main className="creer-tp-page">
      <div className="creer-tp-conteneur">
        <p className="creer-tp-etiquette">{t("etiquette")}</p>
        <h1>{t("titre")}</h1>
        <p className="creer-tp-introduction">{t("introduction")}</p>

        {!isTeacher ? (
          <div className="creer-tp-indication">
            <span className="creer-tp-indication-icone">
              <Lock size={20} strokeWidth={1.8} />
            </span>
            <div>
              <strong>{t("connexionRequise")}</strong>
              <p>
                {t("connexionExplication")}{" "}
                <Link to="/enseignant">{t("espaceEnseignant")}</Link>.
              </p>
            </div>
          </div>
        ) : (
          <>
            <div className="creer-tp-indication">
              <span className="creer-tp-indication-icone">
                <PenLine size={20} strokeWidth={1.8} />
              </span>
              <div>
                <strong>{t("preparer")}</strong>
                <p>{t("champsObligatoires")}</p>
              </div>
            </div>

            <form className="creer-tp-formulaire" onSubmit={creerTp}>
              <section className="creer-tp-section">
                <h2>{t("informations")}</h2>
                <p className="creer-tp-section-description">
                  {t("informationsDescription")}
                </p>

                <div className="creer-tp-champ">
                  <label htmlFor="titre-tp">{t("titreTp")}</label>
                  <input
                    id="titre-tp"
                    type="text"
                    placeholder={t("titrePlaceholder")}
                    value={titre}
                    onChange={(e) => {
                      setTitre(e.target.value);
                      setMessage("");
                      setErreur("");
                    }}
                    required
                    minLength={3}
                  />
                </div>

                <div className="creer-tp-champ">
                  <label htmlFor="classe-tp">{t("classe")}</label>
                  <input
                    id="classe-tp"
                    type="text"
                    placeholder={t("classePlaceholder")}
                    value={classCode}
                    onChange={(e) => setClassCode(e.target.value)}
                    required
                  />
                </div>

                <div className="creer-tp-champ">
                  <label htmlFor="description-tp">{t("description")}</label>
                  <textarea
                    id="description-tp"
                    placeholder={t("descriptionPlaceholder")}
                    value={description}
                    onChange={(e) => {
                      setDescription(e.target.value);
                      setMessage("");
                      setErreur("");
                    }}
                    rows={3}
                    required
                  />
                </div>
              </section>

              <section className="creer-tp-section">
                <h2>{t("parametres")}</h2>
                <p className="creer-tp-section-description">
                  {t("parametresDescription")}
                </p>

                <div className="creer-tp-champ">
                  <label htmlFor="langage-tp">{t("langage")}</label>
                  <select
                    id="langage-tp"
                    value={langage}
                    onChange={(e) => setLangage(e.target.value)}
                    required
                  >
                    <option value="Python">Python</option>
                  </select>
                </div>

                <div className="creer-tp-champ">
                  <label htmlFor="fichier-tp">{t("fichierCible")}</label>
                  <input
                    id="fichier-tp"
                    type="text"
                    placeholder={t("fichierPlaceholder")}
                    value={targetFile}
                    onChange={(e) => setTargetFile(e.target.value)}
                    required
                  />
                </div>

                <div className="creer-tp-champ">
                  <label
                    htmlFor="deps-tp"
                    style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}
                  >
                    <Package size={15} />
                    {t("dependances")}
                  </label>
                  <input
                    id="deps-tp"
                    type="text"
                    placeholder={t("dependancesPlaceholder")}
                    value={dependenciesRaw}
                    onChange={(e) => setDependenciesRaw(e.target.value)}
                  />
                </div>
              </section>

              <section className="creer-tp-section">
                <h2 style={{ display: "inline-flex", alignItems: "center", gap: "8px" }}>
                  <FlaskConical size={18} />
                  {t("casTest")}
                </h2>
                <p className="creer-tp-section-description">
                  {t("casDescription")}
                </p>

                {renderCaseTable(
                  t("casPublics"),
                  t("casPublicsDescription"),
                  publicCases,
                  setPublicCases
                )}

                {renderCaseTable(
                  t("casCaches"),
                  t("casCachesDescription"),
                  hiddenCases,
                  setHiddenCases
                )}
              </section>

              <section className="creer-tp-section">
                <h2>{t("consignesTitre")}</h2>
                <p className="creer-tp-section-description">
                  {t("consignesDescription")}
                </p>

                <div className="creer-tp-champ">
                  <label htmlFor="consignes-tp">{t("consignes")}</label>
                  <textarea
                    id="consignes-tp"
                    placeholder={t("consignesPlaceholder")}
                    value={consignes}
                    onChange={(e) => {
                      setConsignes(e.target.value);
                      setMessage("");
                      setErreur("");
                    }}
                    rows={5}
                    required
                  />
                </div>
              </section>

              {erreur && (
                <div
                  className="creer-tp-message"
                  role="alert"
                  style={{ color: "#f87171" }}
                >
                  {erreur}
                </div>
              )}

              {message && (
                <div className="creer-tp-message" role="status">
                  <div>{message}</div>

                  {createdTp && (
                    <div
                      style={{
                        marginTop: "10px",
                        padding: "10px 12px",
                        borderRadius: "8px",
                        border: "1px solid var(--bordure)",
                        background: "var(--fond-secondaire)",
                        fontSize: "13px",
                        display: "flex",
                        alignItems: "center",
                        gap: "8px",
                        flexWrap: "wrap",
                      }}
                    >
                      {createdTp.image_status === "building" && (
                        <>
                          <Loader2 size={16} style={{ color: "var(--bleu-clair)" }} />
                          <span>
                            {t("constructionImage")}{" "}
                            <code>{createdTp.docker_image}</code>{" "}
                            {t("enCours")}
                          </span>
                        </>
                      )}

                      {createdTp.image_status === "ready" && (
                        <>
                          <CheckCircle2 size={16} style={{ color: "#4ade80" }} />
                          <span>
                            {t("imagePrete")}{" "}
                            <code>{createdTp.docker_image}</code>
                            {createdTp.public_test_cases &&
                            createdTp.public_test_cases.length > 0
                              ? ` · ${createdTp.public_test_cases.length} ${t("casServeur")}`
                              : ""}
                          </span>
                        </>
                      )}

                      {createdTp.image_status === "failed" && (
                        <>
                          <AlertTriangle size={16} style={{ color: "#f87171" }} />
                          <span>
                            {t("echecBuild")} ({createdTp.image_build_log})
                          </span>
                        </>
                      )}
                    </div>
                  )}
                </div>
              )}

              <div className="creer-tp-actions">
                <button
                  type="button"
                  className="creer-tp-bouton-secondaire"
                  onClick={reinitialiserFormulaire}
                  disabled={envoi}
                >
                  {t("reinitialiser")}
                </button>

                <button
                  type="submit"
                  className="creer-tp-bouton-principal"
                  disabled={envoi}
                >
                  {envoi ? t("enregistrement") : t("creerPublier")}
                </button>
              </div>
            </form>
          </>
        )}

        <Link to="/enseignant" className="creer-tp-retour">
          {t("retour")}
        </Link>
      </div>
    </main>
  );
}

export default CreerTpPage;
