
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useTranslation } from "react-i18next";
import {
  AlertTriangle,
  CheckCircle2,
  FlaskConical,
  FolderSearch,
  Loader2,
  Lock,
  Package,
  PenLine,
  Plus,
  Search,
  Trash2,
} from "lucide-react";
import {
  createAssignment,
  getAssignment,
  rebuildAssignmentImage,
} from "../api/client";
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

const NEW_CLASS_SENTINEL = "__NEW_CLASS__";

interface LanguageMeta {
  id: string;
  label: string;
  exampleFile: string;
  extLabel: string;
  dockerImage: string;
  supportsDynamicDeps: boolean;
  pkgManager: "PyPI" | "npm" | null;
  exampleException: string;
}

const SANDBOX_LANGUAGES: LanguageMeta[] = [
  {
    id: "python",
    label: "Python (3.11)",
    exampleFile: "stats.py",
    extLabel: ".py",
    dockerImage: "codecheck-runner:latest",
    supportsDynamicDeps: true,
    pkgManager: "PyPI",
    exampleException: "ValueError",
  },
  {
    id: "javascript",
    label: "JavaScript / Node.js (20)",
    exampleFile: "stats.js",
    extLabel: ".js / .mjs",
    dockerImage: "codecheck-runner-node:latest",
    supportsDynamicDeps: true,
    pkgManager: "npm",
    exampleException: "Error",
  },
  {
    id: "java",
    label: "Java (JDK 21)",
    exampleFile: "Stats.java",
    extLabel: ".java",
    dockerImage: "codecheck-runner-java:latest",
    supportsDynamicDeps: false,
    pkgManager: null,
    exampleException: "IllegalArgumentException",
  },
  {
    id: "php",
    label: "PHP (8.3 CLI)",
    exampleFile: "stats.php",
    extLabel: ".php",
    dockerImage: "codecheck-runner-php:latest",
    supportsDynamicDeps: false,
    pkgManager: null,
    exampleException: "InvalidArgumentException",
  },
  {
    id: "dart",
    label: "Dart (3.x SDK)",
    exampleFile: "stats.dart",
    extLabel: ".dart",
    dockerImage: "codecheck-runner-dart:latest",
    supportsDynamicDeps: false,
    pkgManager: null,
    exampleException: "ArgumentError",
  },
  {
    id: "rust",
    label: "Rust (rustc 2021)",
    exampleFile: "stats.rs",
    extLabel: ".rs",
    dockerImage: "codecheck-runner-rust:latest",
    supportsDynamicDeps: false,
    pkgManager: null,
    exampleException: "PanicError",
  },
];

const NPM_DEPENDENCY_CATALOG: {
  category: Record<Langue, string>;
  items: { pkg: string; hint: string }[];
}[] = [
  {
    category: { fr: "Utilitaires & Calcul (npm)", en: "Utilities & Math (npm)", wo: "Jumtukaay npm" },
    items: [
      { pkg: "lodash", hint: "tableaux & collections" },
      { pkg: "mathjs", hint: "calcul & matrices" },
      { pkg: "dayjs", hint: "dates légères" },
      { pkg: "zod", hint: "validation de schémas" },
      { pkg: "uuid", hint: "identifiants uniques" },
    ],
  },
];

const DEPENDENCY_CATALOG: {
  category: Record<Langue, string>;
  items: { pkg: string; hint: string }[];
}[] = [
  {
    category: { fr: "Data & Math", en: "Data & Math", wo: "Data & Xayma" },
    items: [
      { pkg: "numpy", hint: "tableaux & calcul" },
      { pkg: "pandas", hint: "dataframes CSV/Excel" },
      { pkg: "scipy", hint: "calcul scientifique" },
      { pkg: "matplotlib", hint: "graphiques" },
      { pkg: "scikit-learn", hint: "machine learning" },
      { pkg: "sympy", hint: "algèbre symbolique" },
    ],
  },
  {
    category: { fr: "Web, API & Validation", en: "Web, API & Validation", wo: "Web & API" },
    items: [
      { pkg: "requests", hint: "client HTTP" },
      { pkg: "httpx", hint: "HTTP async/sync" },
      { pkg: "fastapi", hint: "API REST" },
      { pkg: "flask", hint: "micro-framework web" },
      { pkg: "pydantic[email]", hint: "validation & schémas" },
      { pkg: "beautifulsoup4", hint: "parsing HTML/XML" },
    ],
  },
  {
    category: { fr: "Utilitaires & Formatage", en: "Utilities & Formatting", wo: "Jumtukaay yi" },
    items: [
      { pkg: "humanize", hint: "tailles & dates lisibles" },
      { pkg: "tabulate", hint: "tableaux texte" },
      { pkg: "faker", hint: "données factices" },
      { pkg: "pillow", hint: "images" },
      { pkg: "pyyaml", hint: "fichiers YAML" },
      { pkg: "python-dateutil", hint: "dates avancées" },
    ],
  },
];

type TestCaseKind = "normal" | "edge" | "exception" | "requirement";

interface CaseRow {
  functionName: string;
  argsJson: string;
  expected: string;
  isException: boolean;
  testType?: TestCaseKind;
  requirementId?: string;
}

function parseDependenciesInput(raw: string): string[] {
  // Ne casse pas les doubles bornes PEP 508 (ex: numpy>=1.26,<2.0) :
  // coupe sur retour a la ligne, ';', ou ',' suivi d'un nom de paquet (lettre/chiffre)
  return raw
    .split(/[\n;]+|,(?=\s*[A-Za-z0-9])/)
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

    const kindPrefix = r.testType || (r.isException ? "exception" : "normal");
    const isExc = r.isException || kindPrefix === "exception";
    const reqTag = (r.requirementId || "").trim();

    result.push({
      name: `${kindPrefix}_${i + 1}_${r.functionName.trim()}`,
      function: r.functionName.trim(),
      args: parsedArgs,
      expected: r.expected.trim(),
      is_exception: isExc,
      ...(reqTag ? { requirement_id: reqTag } : {}),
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
  const [extraClasses, setExtraClasses] = useState<{ code: string; name: string }[]>([]);
  const teacherClasses = [
    ...(user?.classes || []),
    ...extraClasses.filter(
      (ec) => !(user?.classes || []).some((uc) => uc.code.toUpperCase() === ec.code.toUpperCase())
    ),
  ];
  const defaultClass = teacherClasses[0]?.code || "L3GL-ISI";

  const [titre, setTitre] = useState("");
  const userPickedNewClassRef = useRef(false);
  const [selectedClass, setSelectedClass] = useState(
    teacherClasses.length > 0 ? defaultClass : NEW_CLASS_SENTINEL
  );
  const [newClassCode, setNewClassCode] = useState(
    teacherClasses.length > 0 ? "" : "L3GL-ISI"
  );
  const [description, setDescription] = useState("");
  const [langage, setLangage] = useState("python");
  const currentLangMeta =
    SANDBOX_LANGUAGES.find((l) => l.id === langage) || SANDBOX_LANGUAGES[0];
  const activeDepCatalog =
    langage === "javascript" ? NPM_DEPENDENCY_CATALOG : DEPENDENCY_CATALOG;
  const [targetMode, setTargetMode] = useState<"auto" | "custom">("auto");
  const [targetFile, setTargetFile] = useState("");
  const [selectedDeps, setSelectedDeps] = useState<string[]>([]);
  const [depSearch, setDepSearch] = useState("");
  const [dependenciesRaw, setDependenciesRaw] = useState("");
  const [allowSelfAudit, setAllowSelfAudit] = useState(false);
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

  // B50 : selectionne automatiquement la 1re classe du prof apres chargement AuthContext (F5 / acces direct)
  useEffect(() => {
    if (teacherClasses.length === 0) return;
    if (selectedClass === NEW_CLASS_SENTINEL) {
      if (!userPickedNewClassRef.current) {
        setSelectedClass(teacherClasses[0].code);
      }
      return;
    }
    if (!teacherClasses.some((c) => c.code === selectedClass)) {
      setSelectedClass(teacherClasses[0].code);
    }
  }, [teacherClasses, selectedClass]);

  function toggleDep(pkg: string) {
    setSelectedDeps((prev) =>
      prev.includes(pkg) ? prev.filter((item) => item !== pkg) : [...prev, pkg]
    );
  }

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

    const resolvedClassCode =
      selectedClass === NEW_CLASS_SENTINEL
        ? newClassCode.trim().toUpperCase()
        : selectedClass.trim().toUpperCase();

    if (!titre.trim() || !resolvedClassCode || !description.trim() || !consignes.trim()) {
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

    const cleanTarget =
      targetMode === "auto" ? "auto" : (targetFile.trim() || "auto");
    if ((langage !== "python" || cleanTarget !== "stats.py") && pubSpecs.length === 0) {
      setErreur(
        langue === "en"
          ? "Add at least one public test case for a custom assignment."
          : langue === "wo"
            ? "Yokkal benn test bu ñépp man a gis ngir TP bu bees bii."
            : "Ajoutez au moins un cas de test public pour un TP personnalisé (ex. fonction + arguments + résultat attendu)."
      );
      return;
    }

    const customDeps = currentLangMeta.supportsDynamicDeps
      ? parseDependenciesInput(dependenciesRaw)
      : [];
    const deps = currentLangMeta.supportsDynamicDeps
      ? Array.from(new Set([...selectedDeps, ...customDeps]))
      : [];

    setEnvoi(true);

    try {
      const created = await createAssignment({
        class_code: resolvedClassCode,
        title: titre.trim(),
        description: description.trim(),
        instructions: consignes.trim(),
        language: langage.toLowerCase(),
        challenge_target_file: cleanTarget,
        challenge_prompt: consignes.trim(),
        public_test_cases: pubSpecs,
        hidden_test_cases: hidSpecs,
        dependencies: deps,
        allow_self_audit: allowSelfAudit,
      });

      if (
        selectedClass === NEW_CLASS_SENTINEL &&
        !teacherClasses.some((c) => c.code.toUpperCase() === created.class_code.toUpperCase())
      ) {
        setExtraClasses((prev) => [
          ...prev,
          { code: created.class_code, name: `Classe ${created.class_code}` },
        ]);
        setSelectedClass(created.class_code);
        setNewClassCode("");
      }

      setCreatedTp(created);
      setMessage(
        `${t("cree")} ${t("identifiant")} : ${created.id} (${t("classeMessage")} ${created.class_code}).`
      );

      setTitre("");
      setDescription("");
      setConsignes("");
      setSelectedDeps([]);
      setDepSearch("");
      setDependenciesRaw("");
      setAllowSelfAudit(false);
      setTargetMode("auto");
      setTargetFile("");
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
    setSelectedClass(teacherClasses.length > 0 ? defaultClass : NEW_CLASS_SENTINEL);
    setNewClassCode(teacherClasses.length > 0 ? "" : "L3GL-ISI");
    setDescription("");
    setLangage("python");
    setTargetMode("auto");
    setTargetFile("");
    setSelectedDeps([]);
    setDepSearch("");
    setDependenciesRaw("");
    setAllowSelfAudit(false);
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

          <div style={{ display: "flex", gap: "6px", flexWrap: "wrap" }}>
            <button
              type="button"
              onClick={() =>
                setRows([
                  ...rows,
                  { functionName: "", argsJson: "[]", expected: "", isException: false, testType: "normal", requirementId: "" },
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
              <Plus size={14} /> + Cas normal
            </button>
            <button
              type="button"
              onClick={() =>
                setRows([
                  ...rows,
                  { functionName: "", argsJson: "[[]]", expected: "", isException: false, testType: "edge", requirementId: "" },
                ])
              }
              style={{
                padding: "6px 10px",
                borderRadius: "8px",
                border: "1px solid rgba(251, 191, 36, 0.45)",
                background: "rgba(251, 191, 36, 0.12)",
                color: "#fcd34d",
                fontSize: "12px",
                fontWeight: 600,
                cursor: "pointer",
                display: "inline-flex",
                alignItems: "center",
                gap: "4px",
              }}
            >
              <Plus size={14} /> + Cas limite
            </button>
            <button
              type="button"
              onClick={() =>
                setRows([
                  ...rows,
                  {
                    functionName: "",
                    argsJson: "[[]]",
                    expected: currentLangMeta.exampleException,
                    isException: true,
                    testType: "exception",
                    requirementId: "",
                  },
                ])
              }
              style={{
                padding: "6px 10px",
                borderRadius: "8px",
                border: "1px solid rgba(248, 113, 113, 0.45)",
                background: "rgba(248, 113, 113, 0.12)",
                color: "#fca5a5",
                fontSize: "12px",
                fontWeight: 600,
                cursor: "pointer",
                display: "inline-flex",
                alignItems: "center",
                gap: "4px",
              }}
            >
              <Plus size={14} /> + Exception
            </button>
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
          {rows.map((row, idx) => (
            <div
              key={idx}
              style={{
                display: "grid",
                gridTemplateColumns: "110px 1fr 1.1fr 1fr 82px auto",
                gap: "8px",
                alignItems: "center",
              }}
            >
              <select
                aria-label="Type de test"
                value={row.testType || (row.isException ? "exception" : "normal")}
                onChange={(e) => {
                  const nextType = e.target.value as TestCaseKind;
                  const copy = [...rows];
                  copy[idx] = {
                    ...copy[idx],
                    testType: nextType,
                    isException: nextType === "exception",
                  };
                  setRows(copy);
                }}
                style={{
                  padding: "8px 6px",
                  borderRadius: "8px",
                  border: "1px solid var(--bordure)",
                  background: "var(--fond-secondaire)",
                  color: "var(--texte)",
                  fontSize: "12px",
                }}
              >
                <option value="normal">Normal</option>
                <option value="edge">Cas limite</option>
                <option value="exception">Exception</option>
                <option value="requirement">Exigence</option>
              </select>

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

              <input
                type="text"
                placeholder="EX-01"
                title="Identifiant d'exigence optionnel (ex. EX-01)"
                value={row.requirementId || ""}
                onChange={(e) => {
                  const copy = [...rows];
                  copy[idx] = { ...copy[idx], requirementId: e.target.value };
                  setRows(copy);
                }}
                style={{ fontSize: "12px" }}
              />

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

        {user?.role === "student" ? (
          <div className="creer-tp-indication">
            <span className="creer-tp-indication-icone">
              <Lock size={20} strokeWidth={1.8} />
            </span>
            <div>
              <strong>Accès réservé aux enseignants</strong>
              <p>
                Vous êtes connecté avec un compte étudiant GitHub. La création de TP est
                automatiquement bloquée pour les comptes étudiants.{" "}
                <Link to="/">Retour à l&apos;accueil</Link>.
              </p>
            </div>
          </div>
        ) : !isTeacher ? (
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
                  <select
                    id="classe-tp"
                    value={selectedClass}
                    onChange={(e) => {
                      userPickedNewClassRef.current =
                        e.target.value === NEW_CLASS_SENTINEL;
                      setSelectedClass(e.target.value);
                    }}
                    required
                  >
                    {teacherClasses.map((cls) => (
                      <option key={cls.code} value={cls.code}>
                        {cls.code} — {cls.name}
                      </option>
                    ))}
                    <option value={NEW_CLASS_SENTINEL}>
                      {langue === "en"
                        ? "+ Create a new class..."
                        : langue === "wo"
                          ? "+ Sos klase bu bees..."
                          : "+ Créer une nouvelle classe..."}
                    </option>
                  </select>

                  {selectedClass === NEW_CLASS_SENTINEL && (
                    <input
                      id="nouvelle-classe-tp"
                      type="text"
                      placeholder={t("classePlaceholder")}
                      value={newClassCode}
                      onChange={(e) => setNewClassCode(e.target.value.toUpperCase())}
                      style={{ marginTop: "8px" }}
                      required
                    />
                  )}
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
                    onChange={(e) => {
                      setLangage(e.target.value);
                      setSelectedDeps([]);
                      setDepSearch("");
                      setDependenciesRaw("");
                    }}
                    required
                  >
                    {SANDBOX_LANGUAGES.map((langOpt) => (
                      <option key={langOpt.id} value={langOpt.id}>
                        {langOpt.label}
                      </option>
                    ))}
                  </select>
                  <span
                    style={{
                      display: "block",
                      fontSize: "12px",
                      color: "var(--texte-secondaire)",
                      marginTop: "6px",
                    }}
                  >
                    {langue === "en"
                      ? `Isolated Docker sandbox image: ${currentLangMeta.dockerImage} (--network none)`
                      : langue === "wo"
                        ? `Image Docker bu isolé : ${currentLangMeta.dockerImage} (--network none)`
                        : `Image sandbox Docker isolée : ${currentLangMeta.dockerImage} (--network none)`}
                  </span>
                </div>

                <div className="creer-tp-champ">
                  <label style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
                    <FolderSearch size={15} />
                    {langue === "en"
                      ? "Project structure & target file"
                      : langue === "wo"
                        ? "Tëralin bu dépôt bi ak fichier bi ñuy seet"
                        : "Structure du projet et fichier analysé"}
                  </label>
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "repeat(auto-fit, minmax(230px, 1fr))",
                      gap: "10px",
                      marginTop: "6px",
                    }}
                  >
                    <label
                      style={{
                        display: "flex",
                        alignItems: "flex-start",
                        gap: "8px",
                        padding: "11px 13px",
                        borderRadius: "10px",
                        border:
                          targetMode === "auto"
                            ? "1px solid var(--bleu)"
                            : "1px solid var(--bordure)",
                        background:
                          targetMode === "auto"
                            ? "rgba(38, 132, 255, 0.12)"
                            : "var(--fond-secondaire)",
                        cursor: "pointer",
                        fontSize: "13px",
                      }}
                    >
                      <input
                        type="radio"
                        name="target-mode"
                        checked={targetMode === "auto"}
                        onChange={() => setTargetMode("auto")}
                        style={{ marginTop: "3px" }}
                      />
                      <span>
                        <strong>
                          {langue === "en"
                            ? "Auto-detect multi-folder (Recommended)"
                            : langue === "wo"
                              ? "Seet automatik ci bépp dossier (Baax na)"
                              : "Auto-détection multi-dossiers (Recommandé)"}
                        </strong>
                        <span
                          style={{
                            display: "block",
                            fontSize: "12px",
                            color: "var(--texte-secondaire)",
                            marginTop: "2px",
                          }}
                        >
                          {langue === "en"
                            ? `Scans all subfolders & ${currentLangMeta.extLabel} files to locate each tested function automatically.`
                            : langue === "wo"
                              ? `Dafay seet bépp dossier ak fichier ${currentLangMeta.extLabel} ngir gis fonction yi ñuy natt.`
                              : `Scanne tous les sous-dossiers et fichiers ${currentLangMeta.extLabel} pour trouver automatiquement chaque fonction testée.`}
                        </span>
                      </span>
                    </label>

                    <label
                      style={{
                        display: "flex",
                        alignItems: "flex-start",
                        gap: "8px",
                        padding: "11px 13px",
                        borderRadius: "10px",
                        border:
                          targetMode === "custom"
                            ? "1px solid var(--bleu)"
                            : "1px solid var(--bordure)",
                        background:
                          targetMode === "custom"
                            ? "rgba(38, 132, 255, 0.12)"
                            : "var(--fond-secondaire)",
                        cursor: "pointer",
                        fontSize: "13px",
                      }}
                    >
                      <input
                        type="radio"
                        name="target-mode"
                        checked={targetMode === "custom"}
                        onChange={() => setTargetMode("custom")}
                        style={{ marginTop: "3px" }}
                      />
                      <span>
                        <strong>
                          {langue === "en"
                            ? "Specific target file (Optional)"
                            : langue === "wo"
                              ? "Benn fichier bu ñu tànn (Du war)"
                              : "Fichier cible précis (Optionnel)"}
                        </strong>
                        <span
                          style={{
                            display: "block",
                            fontSize: "12px",
                            color: "var(--texte-secondaire)",
                            marginTop: "2px",
                          }}
                        >
                          {langue === "en"
                            ? `Impose a specific file path (e.g. ${currentLangMeta.exampleFile} or src/${currentLangMeta.exampleFile}).`
                            : langue === "wo"
                              ? `Tànnal benn fichier bu wér (misaal: ${currentLangMeta.exampleFile}).`
                              : `Imposez un fichier précis (ex. ${currentLangMeta.exampleFile} ou src/${currentLangMeta.exampleFile}).`}
                        </span>
                      </span>
                    </label>
                  </div>

                  {targetMode === "custom" && (
                    <input
                      id="fichier-tp"
                      type="text"
                      placeholder={`Ex. : ${currentLangMeta.exampleFile}`}
                      value={targetFile}
                      onChange={(e) => setTargetFile(e.target.value)}
                      style={{ marginTop: "10px" }}
                      required
                    />
                  )}
                </div>

                {currentLangMeta.supportsDynamicDeps ? (
                  <div className="creer-tp-champ">
                    <label
                      htmlFor="deps-search"
                      style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}
                    >
                      <Package size={15} />
                      {langage === "javascript"
                        ? langue === "en"
                          ? "Node.js / npm dependencies (optional — dynamic Docker build)"
                          : "Dépendances Node.js / npm (facultatif — construction Docker dynamique)"
                        : t("dependances")}
                      {selectedDeps.length > 0 && (
                        <span
                          style={{
                            fontSize: "11px",
                            fontWeight: 600,
                            padding: "2px 8px",
                            borderRadius: "999px",
                            background: "rgba(38, 132, 255, 0.18)",
                            color: "var(--bleu-clair)",
                          }}
                        >
                          {selectedDeps.length}{" "}
                          {langue === "en" ? "selected" : langue === "wo" ? "tànn" : "cochée(s)"}
                        </span>
                      )}
                    </label>

                    <div
                      style={{
                        border: "1px solid var(--bordure)",
                        borderRadius: "12px",
                        padding: "12px",
                        background: "var(--fond-secondaire)",
                        display: "flex",
                        flexDirection: "column",
                        gap: "12px",
                      }}
                    >
                      <div style={{ position: "relative" }}>
                        <Search
                          size={14}
                          style={{
                            position: "absolute",
                            left: "11px",
                            top: "50%",
                            transform: "translateY(-50%)",
                            color: "var(--texte-secondaire)",
                          }}
                        />
                        <input
                          id="deps-search"
                          type="text"
                          value={depSearch}
                          onChange={(e) => setDepSearch(e.target.value)}
                          placeholder={
                            langage === "javascript"
                              ? "Filtrer les paquets npm (ex. : lodash, dayjs, zod)..."
                              : langue === "en"
                                ? "Filter libraries (e.g. numpy, pandas, requests)..."
                                : langue === "wo"
                                  ? "Seet bibliothèque (misaal: numpy, pandas)..."
                                  : "Filtrer les bibliothèques (ex. : numpy, pandas, requests)..."
                          }
                          style={{ paddingLeft: "32px", fontSize: "13px" }}
                        />
                      </div>

                      {activeDepCatalog.map((group) => {
                      const query = depSearch.trim().toLowerCase();
                      const filtered = group.items.filter(
                        (item) =>
                          !query ||
                          item.pkg.toLowerCase().includes(query) ||
                          item.hint.toLowerCase().includes(query)
                      );
                      if (filtered.length === 0) return null;
                      return (
                        <div key={group.category.fr}>
                          <div
                            style={{
                              fontSize: "11px",
                              fontWeight: 700,
                              textTransform: "uppercase",
                              letterSpacing: "0.05em",
                              color: "var(--texte-secondaire)",
                              marginBottom: "6px",
                            }}
                          >
                            {group.category[langue]}
                          </div>
                          <div
                            style={{
                              display: "flex",
                              flexWrap: "wrap",
                              gap: "8px",
                            }}
                          >
                            {filtered.map((item) => {
                              const checked = selectedDeps.includes(item.pkg);
                              return (
                                <label
                                  key={item.pkg}
                                  style={{
                                    display: "inline-flex",
                                    alignItems: "center",
                                    gap: "6px",
                                    padding: "6px 10px",
                                    borderRadius: "8px",
                                    border: checked
                                      ? "1px solid var(--bleu)"
                                      : "1px solid var(--bordure)",
                                    background: checked
                                      ? "rgba(38, 132, 255, 0.16)"
                                      : "var(--fond)",
                                    color: checked ? "var(--bleu-clair)" : "var(--texte)",
                                    fontSize: "13px",
                                    cursor: "pointer",
                                    userSelect: "none",
                                  }}
                                >
                                  <input
                                    type="checkbox"
                                    checked={checked}
                                    onChange={() => toggleDep(item.pkg)}
                                  />
                                  <strong>{item.pkg}</strong>
                                  <span
                                    style={{
                                      fontSize: "11px",
                                      color: "var(--texte-secondaire)",
                                    }}
                                  >
                                    ({item.hint})
                                  </span>
                                </label>
                              );
                            })}
                          </div>
                        </div>
                      );
                    })}

                      <div style={{ borderTop: "1px solid var(--bordure)", paddingTop: "10px" }}>
                        <label
                          htmlFor="deps-tp"
                          style={{
                            display: "block",
                            fontSize: "12px",
                            color: "var(--texte-secondaire)",
                            marginBottom: "6px",
                          }}
                        >
                          {langage === "javascript"
                            ? "Autre(s) paquet(s) npm (ex. : lodash@4.17.21, dayjs) :"
                            : langue === "en"
                              ? "Other custom PyPI package(s) or pinned versions (optional):"
                              : langue === "wo"
                                ? "Yeneen dépendances PyPI walla version yu wér (du war) :"
                                : "Autre(s) paquet(s) PyPI ou version précise (facultatif) :"}
                        </label>
                        <input
                          id="deps-tp"
                          type="text"
                          placeholder={
                            langage === "javascript"
                              ? "Ex. : lodash, dayjs@1.11.13"
                              : t("dependancesPlaceholder")
                          }
                          value={dependenciesRaw}
                          onChange={(e) => setDependenciesRaw(e.target.value)}
                        />
                      </div>
                    </div>
                  </div>
                ) : (
                  <div
                    className="creer-tp-champ"
                    style={{
                      padding: "12px 14px",
                      borderRadius: "10px",
                      border: "1px solid var(--bordure)",
                      background: "var(--fond-secondaire)",
                      fontSize: "13px",
                      color: "var(--texte-secondaire)",
                    }}
                  >
                    <strong style={{ color: "var(--texte)" }}>
                      {currentLangMeta.label} — Sandbox prête à l&apos;emploi
                    </strong>
                    <div style={{ marginTop: "4px" }}>
                      {langue === "en"
                        ? `The Docker image ${currentLangMeta.dockerImage} includes the full standard library and isolated probe (exception example: ${currentLangMeta.exampleException}).`
                        : `L'image Docker ${currentLangMeta.dockerImage} inclut déjà la bibliothèque standard complète et la sonde isolée (ex. d'exception : ${currentLangMeta.exampleException}).`}
                    </div>
                  </div>
                )}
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

                <label
                  style={{
                    display: "flex",
                    alignItems: "flex-start",
                    gap: "10px",
                    marginTop: "14px",
                    padding: "12px 14px",
                    borderRadius: "10px",
                    border: "1px solid var(--bordure)",
                    background: "var(--fond-secondaire)",
                    cursor: "pointer",
                  }}
                >
                  <input
                    type="checkbox"
                    checked={allowSelfAudit}
                    onChange={(e) => setAllowSelfAudit(e.target.checked)}
                    style={{ marginTop: "3px" }}
                  />
                  <span>
                    <strong style={{ display: "block", fontSize: "13.5px" }}>
                      {langue === "en"
                        ? "Allow Autonomous Audit Mode before submission (PFE / long projects)"
                        : langue === "wo"
                          ? "Maye Mode Audit Autonome bala yónnee (PFE / liggéey yu gudd)"
                          : "Autoriser le Mode Audit Autonome avant rendu (PFE / projets longs)"}
                    </strong>
                    <span style={{ fontSize: "12.5px", color: "var(--texte-secondaire)" }}>
                      {langue === "en"
                        ? "Disables pre-submission self-audit correlation alerts on this assignment (0% false positives)."
                        : langue === "wo"
                          ? "Dindi màndarga yu audit ci TP bii ngir 0 % faux positifs."
                          : "Supprime les signaux de corrélation auto-audit avant rendu sur ce TP (0 % faux positifs)."}
                    </span>
                  </span>
                </label>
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
                          <button
                            type="button"
                            onClick={async () => {
                              try {
                                const retried = await rebuildAssignmentImage(createdTp.id);
                                setCreatedTp(retried);
                              } catch (retryErr) {
                                setErreur(
                                  retryErr instanceof Error
                                    ? retryErr.message
                                    : t("erreurCreation")
                                );
                              }
                            }}
                            style={{
                              padding: "4px 10px",
                              borderRadius: "6px",
                              border: "1px solid var(--bleu)",
                              background: "rgba(38, 132, 255, 0.14)",
                              color: "var(--bleu-clair)",
                              fontSize: "12px",
                              fontWeight: 600,
                              cursor: "pointer",
                            }}
                          >
                            {langue === "en"
                              ? "Retry Docker build"
                              : langue === "wo"
                                ? "Jéemaat sos Docker"
                                : "Relancer le build Docker"}
                          </button>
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
