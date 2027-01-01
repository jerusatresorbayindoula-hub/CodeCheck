
import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import {
  Volume2,
  Send,
  Bot,
  UserRound,
  Sparkles,
  Settings2,
  X,
  Play,
  Square,
  Mic,
  MicOff,
  Trash2,
  AudioLines,
  AlertCircle,
  Plus,
  History,
  MessageSquare,
  Lock,
  Loader2,
  ArrowLeft,
} from "lucide-react";
import { useTranslation } from "react-i18next";
import { getTutorStatus, sendTutorChat } from "../../api/client";
import { useAuth } from "../../context/AuthContext";
import type { TutorStatusResponse } from "../../types/api";

type Message = {
  role: "assistant" | "user";
  content: string;
};

type ResultatVocal = {
  isFinal: boolean;
  [index: number]: { transcript: string };
};

type EvenementVocal = {
  resultIndex: number;
  results: ArrayLike<ResultatVocal>;
};

type ReconnaissanceVocale = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: EvenementVocal) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
};

type ConstructeurVocal = new () => ReconnaissanceVocale;
type Langue = "fr" | "en" | "wo";

const CLE_CONVERSATION_PREFIX = "codecheck-tuteur-messages-";
const CLE_HISTORIQUE_PREFIX = "codecheck-tuteur-historique-";

function cleConversation(submissionId: string): string {
  return `${CLE_CONVERSATION_PREFIX}${submissionId}`;
}

function cleHistorique(submissionId: string): string {
  return `${CLE_HISTORIQUE_PREFIX}${submissionId}`;
}

type Conversation = {
  id: string;
  titre: string;
  messages: Message[];
  dateModification: number;
};

type HistoriqueConversations = {
  conversations: Conversation[];
  conversationActiveId: string;
};

const bienvenue: Record<Langue, string> = {
  fr: "Bonjour ! Je suis ton tuteur pédagogique IA. Pose-moi tes questions sur la programmation, tes cours ou tes exercices. Je vais t'expliquer les notions simplement, étape par étape.",
  en: "Hello! I am your AI learning tutor. Ask me questions about programming, your courses, or your exercises. I will explain concepts simply, step by step.",
  wo: "Asalaamaalekum ! Maa ngi doon sa ndimbalukaay IA ci njàng. Laajal ma ci porogaraam, sa lesoŋ yi walla sa exercices. Dina ma leeral la ci lu yomb, ndànk ndànk.",
};

const textes = {
  fr: {
    titre: "Tuteur IA",
    sousTitre: "Gemini · Assistant pédagogique CodeCheck",
    effacer: "Effacer la conversation",
    parametres: "Paramètres audio",
    titreParametres: "Paramètres de lecture",
    descriptionParametres: "Personnalise la voix de ton tuteur.",
    fermer: "Fermer les paramètres",
    voix: "Voix de lecture",
    chargementVoix: "Chargement des voix...",
    voixDefaut: "Par défaut",
    voixDisponibles: (nombre: number) => `${nombre} voix disponibles sur cet appareil.`,
    rechercheVoix: "Le navigateur recherche les voix disponibles.",
    aucuneVoix: "Aucune voix n'est disponible. Vérifie les voix installées sur ton appareil.",
    lectureNonDisponible: "La lecture vocale n'est pas prise en charge.",
    vitesse: "Vitesse de lecture",
    lent: "Lent",
    normal: "Normal",
    rapide: "Rapide",
    lectureAuto: "Lire automatiquement les réponses",
    testerVoix: "Tester la voix",
    arreterLecture: "Arrêter la lecture",
    texteTest: "Bonjour ! Je suis ton tuteur pédagogique CodeCheck. Je peux t'aider à comprendre tes cours, tes exercices et la programmation.",
    presentation: "Pose tes questions librement par écrit ou par la voix. Le tuteur utilise Gemini via le backend CodeCheck pour t'aider à comprendre tes cours, tes exercices et ton code.",
    conversation: "Conversation pédagogique",
    ecouteEnCours: "Écoute en cours : parle maintenant...",
    preparation: "Le tuteur prépare sa réponse...",
    lectureEnCours: "Lecture audio en cours...",
    pret: "Prêt à répondre",
    assistant: "Assistant IA",
    ecouter: "Écouter",
    ecouterCetteReponse: "Écouter cette réponse",
    question: "Ta question",
    ecoute: "Je t'écoute. Pose ta question à voix haute.",
    placeholderEcoute: "Ta parole sera transcrite ici...",
    placeholderQuestion: "Écris ta question ou utilise le microphone...",
    microphone: "Microphone",
    arreterMicro: "Arrêter le microphone",
    parler: "Commencer à parler",
    envoyer: "Envoyer",
    envoi: "Envoi...",
    toucheClavier: "Entrée pour envoyer · Maj + Entrée pour aller à la ligne.",
    aideMicro: "Clique sur le microphone pour parler directement au tuteur.",
    microNonDisponible: "La reconnaissance vocale n'est pas disponible dans ce navigateur.",
    reconnaissanceNonPrise: "La reconnaissance vocale n'est pas prise en charge. Essaie avec Google Chrome ou Microsoft Edge.",
    microRefuse: "Accès au microphone refusé. Autorise le microphone dans ton navigateur.",
    aucunMicro: "Aucun microphone utilisable n'a été détecté.",
    aucuneParole: "Aucune parole détectée. Clique sur le microphone et réessaie.",
    erreurReseau: "Erreur réseau pendant la reconnaissance vocale. Réessaie.",
    serviceBloque: "Le service de reconnaissance vocale est bloqué par le navigateur.",
    erreurEcoute: "Une erreur est survenue pendant l'écoute.",
    demarrageImpossible: "Impossible de démarrer le microphone.",
    lectureEchouee: "La lecture vocale a échoué. Essaie une autre voix.",
    lectureIndisponible: "La lecture vocale n'est pas disponible.",
    confirmationEffacer: "Veux-tu vraiment effacer toute cette conversation ? Cette action est irréversible.",
    erreurReponse: "Je n'ai pas pu obtenir de réponse.\n\nDétail : ",
    verifierBackend: "\n\nVérifie que le backend fonctionne, puis réessaie.",
    reponseVide: "Gemini a renvoyé une réponse vide.",
    sauvegarde: "Les conversations sont sauvegardées dans ce navigateur. Les voix et la vitesse dépendent du navigateur et de ton appareil. Le microphone nécessite une autorisation. Les réponses IA nécessitent que le backend et Gemini soient configurés.",
    confirmerEffacement: "Effacer la conversation ?",
  },
  en: {
    titre: "AI Tutor",
    sousTitre: "Gemini · CodeCheck Learning Assistant",
    effacer: "Clear conversation",
    parametres: "Audio settings",
    titreParametres: "Playback settings",
    descriptionParametres: "Customize your tutor's voice.",
    fermer: "Close settings",
    voix: "Speech voice",
    chargementVoix: "Loading voices...",
    voixDefaut: "Default",
    voixDisponibles: (nombre: number) => `${nombre} voices available on this device.`,
    rechercheVoix: "The browser is searching for available voices.",
    aucuneVoix: "No voices are available. Check the voices installed on your device.",
    lectureNonDisponible: "Speech playback is not supported.",
    vitesse: "Speech speed",
    lent: "Slow",
    normal: "Normal",
    rapide: "Fast",
    lectureAuto: "Automatically read responses",
    testerVoix: "Test voice",
    arreterLecture: "Stop playback",
    texteTest: "Hello! I am your CodeCheck learning tutor. I can help you understand your courses, exercises, and programming.",
    presentation: "Ask questions by typing or speaking. The tutor uses Gemini through the CodeCheck backend to help you understand your courses, exercises, and code.",
    conversation: "Learning conversation",
    ecouteEnCours: "Listening: speak now...",
    preparation: "The tutor is preparing an answer...",
    lectureEnCours: "Audio playback in progress...",
    pret: "Ready to answer",
    assistant: "AI Assistant",
    ecouter: "Listen",
    ecouterCetteReponse: "Listen to this response",
    question: "Your question",
    ecoute: "I'm listening. Ask your question out loud.",
    placeholderEcoute: "Your speech will appear here...",
    placeholderQuestion: "Type your question or use the microphone...",
    microphone: "Microphone",
    arreterMicro: "Stop microphone",
    parler: "Start speaking",
    envoyer: "Send",
    envoi: "Sending...",
    toucheClavier: "Enter to send · Shift + Enter for a new line.",
    aideMicro: "Click the microphone to speak directly to the tutor.",
    microNonDisponible: "Speech recognition is not available in this browser.",
    reconnaissanceNonPrise: "Speech recognition is not supported. Try Google Chrome or Microsoft Edge.",
    microRefuse: "Microphone access denied. Allow microphone access in your browser.",
    aucunMicro: "No usable microphone was detected.",
    aucuneParole: "No speech detected. Click the microphone and try again.",
    erreurReseau: "Network error during speech recognition. Try again.",
    serviceBloque: "Speech recognition is blocked by the browser.",
    erreurEcoute: "An error occurred while listening.",
    demarrageImpossible: "Unable to start the microphone.",
    lectureEchouee: "Speech playback failed. Try another voice.",
    lectureIndisponible: "Speech playback is not available.",
    confirmationEffacer: "Do you really want to clear this entire conversation? This action cannot be undone.",
    erreurReponse: "I could not get a response.\n\nDetails: ",
    verifierBackend: "\n\nCheck that the backend is running, then try again.",
    reponseVide: "Gemini returned an empty response.",
    sauvegarde: "Conversations are saved in this browser. Voices and speed depend on your browser and device. Microphone access requires permission. AI responses require a configured backend and Gemini.",
    confirmerEffacement: "Clear conversation?",
  },
  wo: {
    titre: "Ndimbalukaay IA",
    sousTitre: "Gemini · Ndimbalukaay CodeCheck",
    effacer: "Màbb waxtaan wi",
    parametres: "Tànneefi baat",
    titreParametres: "Tànneefi déglu",
    descriptionParametres: "Tànnal baat bi nga bëgg.",
    fermer: "Tëj tànneef yi",
    voix: "Baat bi ngay déglu",
    chargementVoix: "Mi ngi seet baat yi...",
    voixDefaut: "Baat bu ñu tànn",
    voixDisponibles: (nombre: number) => `${nombre} baat am na ci sa aparey.`,
    rechercheVoix: "Navigateur bi mi ngi seet baat yi.",
    aucuneVoix: "Amul baat bu ñu man a jëfandikoo. Seetal baat yi ci sa aparey.",
    lectureNonDisponible: "Déglu baat mëneesuko ci navigateur bii.",
    vitesse: "Gaawug baat bi",
    lent: "Ndànk",
    normal: "Yoonu digg",
    rapide: "Gaaw",
    lectureAuto: "Déglul tontu yi ci sa bopp",
    testerVoix: "Nattu baat bi",
    arreterLecture: "Taxawal déglu bi",
    texteTest: "Asalaamaalekum ! Maa ngi doon sa ndimbalukaay CodeCheck. Man naa la dimbali nga xam sa lesoŋ yi, sa exercices ak porogaraam.",
    presentation: "Laajal sa laaj ci bind walla ci wax. Ndimbalukaay bi dafay jëfandikoo Gemini ak backend CodeCheck ngir dimbali la nga xam sa lesoŋ yi, sa exercices ak sa kod.",
    conversation: "Waxtaanu njàng",
    ecouteEnCours: "Mi ngi déglu: waxal léegi...",
    preparation: "Ndimbalukaay bi mi ngi waajal tontu bi...",
    lectureEnCours: "Mi ngi déglu baat bi...",
    pret: "Mën na tontu",
    assistant: "Ndimbalukaay IA",
    ecouter: "Déglu",
    ecouterCetteReponse: "Déglul tontu bii",
    question: "Sa laaj",
    ecoute: "Maa ngi lay déglu. Waxal sa laaj.",
    placeholderEcoute: "Sa wax dina feeñ fii...",
    placeholderQuestion: "Bindal sa laaj walla jëfandikool mikro bi...",
    microphone: "Mikro",
    arreterMicro: "Taxawal mikro bi",
    parler: "Tambali wax",
    envoyer: "Yónnee",
    envoi: "Mi ngi yónnee...",
    toucheClavier: "Enter ngir yónnee · Shift + Enter ngir waññi rëdd.",
    aideMicro: "Bësal mikro bi ngir wax ak ndimbalukaay bi.",
    microNonDisponible: "Mikro bi mëneesuko jëfandikoo ci navigateur bii.",
    reconnaissanceNonPrise: "Navegateur bi manul déggal wax. Jéemal Chrome walla Edge.",
    microRefuse: "Ñu bañ nañu jot ci mikro bi. Mayal navigateur bi ndigal.",
    aucunMicro: "Gisuñu mikro bu man a dox.",
    aucuneParole: "Dégguñu wax. Bësal mikro bi te jéemaat.",
    erreurReseau: "Am na jafe-jafe réseau ci déggal wax. Jéemaat.",
    serviceBloque: "Navigateur bi tëj na déggal wax.",
    erreurEcoute: "Am na jafe-jafe bi nga doon wax.",
    demarrageImpossible: "Mëneesul tambali mikro bi.",
    lectureEchouee: "Déglu bi antuwul. Jéemal beneen baat.",
    lectureIndisponible: "Déglu baat bi amul.",
    confirmationEffacer: "Ndax bëgg nga màbb bépp waxtaan? Dootoo man a dellu ci moom.",
    erreurReponse: "Mëneesul jot tontu.\n\nLeeral: ",
    verifierBackend: "\n\nSeetal ndax backend bi mi ngi dox, nga jéemaat.",
    reponseVide: "Gemini dellusi na tontu bu amul dara.",
    sauvegarde: "Waxtaan yi dañuy nekk ci navigateur bii. Baat yi ak gaaw gi dañuy sukkandiku ci sa aparey. Mikro bi soxla na ndigal. Tontu IA yi soxla nañu backend ak Gemini yu ñu samp.",
    confirmerEffacement: "Màbb waxtaan wi?",
  },
} as const;

type Textes = (typeof textes)[Langue];

function obtenirLangue(langue?: string): Langue {
  if (langue?.startsWith("en")) return "en";
  if (langue?.startsWith("wo")) return "wo";
  return "fr";
}

function langueVocale(langue: Langue): string {
  if (langue === "en") return "en-US";
  if (langue === "wo") return "wo-SN";
  return "fr-FR";
}

function messageBienvenue(langue: Langue): Message {
  return { role: "assistant", content: bienvenue[langue] };
}

function verifierMessages(donnees: unknown): donnees is Message[] {
  return (
    Array.isArray(donnees) &&
    donnees.every(
      (message) =>
        message !== null &&
        typeof message === "object" &&
        "role" in message &&
        "content" in message &&
        (message.role === "assistant" || message.role === "user") &&
        typeof message.content === "string",
    )
  );
}

function recupererMessages(langue: Langue, submissionId: string): Message[] {
  try {
    const sauvegarde = localStorage.getItem(cleConversation(submissionId));

    if (sauvegarde) {
      const donnees: unknown = JSON.parse(sauvegarde);

      if (verifierMessages(donnees) && donnees.length > 0) {
        return donnees.map((message, index) => {
          if (
            index === 0 &&
            message.role === "assistant" &&
            Object.values(bienvenue).includes(message.content)
          ) {
            return messageBienvenue(langue);
          }

          return message;
        });
      }
    }
  } catch (erreur) {
    console.error("Impossible de récupérer la conversation :", erreur);
  }

  return [messageBienvenue(langue)];
}

function creerIdConversation(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

function creerConversation(
  messages: Message[] = [],
  langue: Langue = "fr",
): Conversation {
  const premierMessageUtilisateur = messages.find(
    (message) => message.role === "user",
  );

  const titres: Record<Langue, string> = {
    fr: "Nouvelle discussion",
    en: "New conversation",
    wo: "Waxtaan wu bees",
  };

  return {
    id: creerIdConversation(),
    titre: premierMessageUtilisateur
      ? premierMessageUtilisateur.content.slice(0, 45)
      : titres[langue],
    messages:
      messages.length > 0 ? messages : [messageBienvenue(langue)],
    dateModification: Date.now(),
  };
}

function verifierConversation(donnee: unknown): donnee is Conversation {
  if (donnee === null || typeof donnee !== "object") return false;

  const conversation = donnee as Record<string, unknown>;

  return (
    typeof conversation.id === "string" &&
    typeof conversation.titre === "string" &&
    typeof conversation.dateModification === "number" &&
    verifierMessages(conversation.messages)
  );
}

function recupererHistorique(langue: Langue, submissionId: string): HistoriqueConversations {
  try {
    const sauvegarde = localStorage.getItem(cleHistorique(submissionId));

    if (sauvegarde) {
      const donnees: unknown = JSON.parse(sauvegarde);

      if (donnees !== null && typeof donnees === "object") {
        const historique = donnees as Record<string, unknown>;

        if (
          Array.isArray(historique.conversations) &&
          historique.conversations.every(verifierConversation)
        ) {
          const conversations = historique.conversations;
          const idEnregistre = historique.conversationActiveId;

          const conversationActive = conversations.find(
            (conversation) => conversation.id === idEnregistre,
          );

          if (conversationActive) {
            return {
              conversations,
              conversationActiveId: conversationActive.id,
            };
          }

          if (conversations.length > 0) {
            return {
              conversations,
              conversationActiveId: conversations[0].id,
            };
          }
        }
      }
    }

    const anciensMessages = recupererMessages(langue, submissionId);
    const premiereConversation = creerConversation(anciensMessages, langue);

    return {
      conversations: [premiereConversation],
      conversationActiveId: premiereConversation.id,
    };
  } catch (erreur) {
    console.error("Impossible de récupérer l'historique :", erreur);

    const conversation = creerConversation(
      [messageBienvenue(langue)],
      langue,
    );

    return {
      conversations: [conversation],
      conversationActiveId: conversation.id,
    };
  }
}

function nettoyerTextePourLecture(texte: string): string {
  return texte
    .replace(/```[\s\S]*?```/g, "Bloc de code omis.")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")
    .replace(/\*\*(.*?)\*\*/gs, "$1")
    .replace(/__(.*?)__/gs, "$1")
    .replace(/(?<!\*)\*([^*\n]+)\*(?!\*)/g, "$1")
    .replace(/(?<!_)_([^_\n]+)_(?!_)/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/^\s*[-*+]\s+/gm, "")
    .replace(/^\s*\d+[.)]\s+/gm, "")
    .replace(/^\s*[-*_]{3,}\s*$/gm, "")
    .replace(/^\s*>\s?/gm, "")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;|&apos;/g, "'")
    .replace(/\p{Extended_Pictographic}/gu, "")
    .replace(/\uFE0F|\u200D/g, "")
    .replace(/[ \t]{2,}/g, " ")
    .replace(/ +([,.;:!?])/g, "$1")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function obtenirConstructeurVocal(): ConstructeurVocal | undefined {
  const navigateur = window as Window & {
    SpeechRecognition?: ConstructeurVocal;
    webkitSpeechRecognition?: ConstructeurVocal;
  };

  return navigateur.SpeechRecognition ?? navigateur.webkitSpeechRecognition;
}

export default function TuteurIAPage() {
  const { submissionId = "" } = useParams<{ submissionId?: string }>();
  const { user } = useAuth();
  const { i18n } = useTranslation();
  const langue = obtenirLangue(i18n.resolvedLanguage || i18n.language);
  const t: Textes = textes[langue];

  const storageKeyId = submissionId || "locked";

  const [tutorStatus, setTutorStatus] = useState<TutorStatusResponse | null>(null);
  const [statusLoading, setStatusLoading] = useState(Boolean(submissionId));
  const [statusError, setStatusError] = useState("");

  const [question, setQuestion] = useState("");
  const [chargement, setChargement] = useState(false);
  const [parametresOuverts, setParametresOuverts] = useState(false);
  const [voixDisponibles, setVoixDisponibles] = useState<SpeechSynthesisVoice[]>([]);
  const [voixChoisie, setVoixChoisie] = useState("");
  const [vitesse, setVitesse] = useState(1.2);
  const [lectureActive, setLectureActive] = useState(true);
  const [lectureEnCours, setLectureEnCours] = useState(false);
  const [ecouteActive, setEcouteActive] = useState(false);
  const [supportMicro, setSupportMicro] = useState(false);
  const [erreurMicro, setErreurMicro] = useState("");
  const [erreurAudio, setErreurAudio] = useState("");

  const finConversation = useRef<HTMLDivElement>(null);
  const reconnaissanceRef = useRef<ReconnaissanceVocale | null>(null);
  const activeStorageIdRef = useRef<string>(storageKeyId);
  const requestSeqRef = useRef<number>(0);

  const [historique, setHistorique] = useState<HistoriqueConversations>(() =>
    recupererHistorique(langue, storageKeyId),
  );

  const [conversationActiveId, setConversationActiveId] = useState(
    () => historique.conversationActiveId,
  );
  const activeConvIdRef = useRef<string>(conversationActiveId);

  const [messages, setMessages] = useState<Message[]>(() => {
    const conversation = historique.conversations.find(
      (element) => element.id === historique.conversationActiveId,
    );

    return conversation?.messages ?? [messageBienvenue(langue)];
  });

  useEffect(() => {
    activeConvIdRef.current = conversationActiveId;
  }, [conversationActiveId]);

  // B09 : recharge proprement l'historique sur changement de soumission sans ecraser l'autre cle
  useEffect(() => {
    if (activeStorageIdRef.current === storageKeyId) return;
    requestSeqRef.current += 1;
    activeStorageIdRef.current = storageKeyId;
    const loaded = recupererHistorique(langue, storageKeyId);
    const activeConv = loaded.conversations.find(
      (element) => element.id === loaded.conversationActiveId,
    );
    setHistorique(loaded);
    setConversationActiveId(loaded.conversationActiveId);
    activeConvIdRef.current = loaded.conversationActiveId;
    setMessages(activeConv?.messages ?? [messageBienvenue(langue)]);
    setChargement(false);
    setQuestion("");
  }, [storageKeyId, langue]);

  useEffect(() => {
    if (!submissionId || !user) {
      setStatusLoading(false);
      setTutorStatus(null);
      return;
    }
    let actif = true;
    setStatusLoading(true);
    setStatusError("");
    getTutorStatus(submissionId)
      .then((res) => {
        if (actif) setTutorStatus(res);
      })
      .catch((err) => {
        if (actif) {
          setStatusError(
            err instanceof Error
              ? err.message
              : "Impossible de vérifier l'accès au Tuteur IA.",
          );
        }
      })
      .finally(() => {
        if (actif) setStatusLoading(false);
      });
    return () => {
      actif = false;
    };
  }, [submissionId, user]);

  useEffect(() => {
    setSupportMicro(Boolean(obtenirConstructeurVocal()));
  }, []);

  useEffect(() => {
    setHistorique((ancien) => {
      const conversations = ancien.conversations.map((conversation) => {
        if (conversation.id !== conversationActiveId) return conversation;

        const premierMessageUtilisateur = messages.find(
          (message) => message.role === "user",
        );

        const titres: Record<Langue, string> = {
          fr: "Nouvelle discussion",
          en: "New conversation",
          wo: "Waxtaan wu bees",
        };

        return {
          ...conversation,
          titre: premierMessageUtilisateur
            ? premierMessageUtilisateur.content.slice(0, 45)
            : titres[langue],
          messages,
          dateModification: Date.now(),
        };
      });

      return { conversations, conversationActiveId };
    });
  }, [messages, conversationActiveId, langue]);

  useEffect(() => {
    if (!submissionId || activeStorageIdRef.current !== storageKeyId) return;
    try {
      localStorage.setItem(cleHistorique(submissionId), JSON.stringify(historique));
    } catch (erreur) {
      console.error("Impossible de sauvegarder l'historique :", erreur);
    }
  }, [historique, submissionId, storageKeyId]);

  useEffect(() => {
    if (!submissionId || activeStorageIdRef.current !== storageKeyId) return;
    try {
      localStorage.setItem(cleConversation(submissionId), JSON.stringify(messages));
    } catch (erreur) {
      console.error("Impossible de sauvegarder la conversation :", erreur);
    }
  }, [messages, submissionId, storageKeyId]);

  useEffect(() => {
    setMessages((anciens) =>
      anciens.map((message, index) => {
        if (
          index === 0 &&
          message.role === "assistant" &&
          Object.values(bienvenue).includes(message.content)
        ) {
          return messageBienvenue(langue);
        }

        return message;
      }),
    );
  }, [langue]);

  useEffect(() => {
    if (!("speechSynthesis" in window)) {
      setErreurAudio(t.lectureNonDisponible);
      return;
    }

    let tentatives = 0;
    let temporisateur: number | undefined;

    function chargerVoix() {
      const voix = window.speechSynthesis.getVoices();
      setVoixDisponibles(voix);

      if (voix.length > 0) {
        if (temporisateur !== undefined) {
          window.clearTimeout(temporisateur);
          temporisateur = undefined;
        }

        setErreurAudio("");

        setVoixChoisie((ancienne) => {
          if (voix.some((v) => v.voiceURI === ancienne)) return ancienne;

          const languePreferee = langueVocale(langue).toLowerCase();
          const voixExacte = voix.find(
            (v) => v.lang.toLowerCase() === languePreferee,
          );
          const voixProche = voix.find((v) =>
            v.lang.toLowerCase().startsWith(langue),
          );

          return voixExacte?.voiceURI ?? voixProche?.voiceURI ?? voix[0].voiceURI;
        });

        return;
      }

      if (tentatives < 10) {
        tentatives += 1;
        temporisateur = window.setTimeout(chargerVoix, 300);
      } else {
        setErreurAudio(t.aucuneVoix);
      }
    }

    chargerVoix();
    window.speechSynthesis.addEventListener("voiceschanged", chargerVoix);

    return () => {
      if (temporisateur !== undefined) window.clearTimeout(temporisateur);
      window.speechSynthesis.removeEventListener("voiceschanged", chargerVoix);
      window.speechSynthesis.cancel();
    };
  }, [langue, t.aucuneVoix, t.lectureNonDisponible]);

  useEffect(() => {
    return () => {
      reconnaissanceRef.current?.abort();

      if ("speechSynthesis" in window) {
        window.speechSynthesis.cancel();
      }
    };
  }, []);

  useEffect(() => {
    finConversation.current?.scrollIntoView({
      behavior: "smooth",
      block: "end",
    });
  }, [messages, chargement, ecouteActive]);

  function ecouterTexte(texte: string) {
    if (!("speechSynthesis" in window)) {
      setErreurAudio(t.lectureIndisponible);
      return;
    }

    const texteALire = nettoyerTextePourLecture(texte);
    if (!texteALire) return;

    window.speechSynthesis.cancel();
    setLectureEnCours(false);
    setErreurAudio("");

    const utterance = new SpeechSynthesisUtterance(texteALire);
    utterance.rate = vitesse;
    utterance.lang = langueVocale(langue);

    const voix = voixDisponibles.find(
      (element) => element.voiceURI === voixChoisie,
    );

    if (voix) {
      utterance.voice = voix;
      utterance.lang = voix.lang;
    }

    utterance.onstart = () => setLectureEnCours(true);
    utterance.onend = () => setLectureEnCours(false);

    utterance.onerror = (event) => {
      setLectureEnCours(false);

      if (event.error !== "canceled" && event.error !== "interrupted") {
        setErreurAudio(t.lectureEchouee);
      }
    };

    window.speechSynthesis.speak(utterance);
  }

  function arreterLecture() {
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    setLectureEnCours(false);
  }

  function arreterMicro() {
    reconnaissanceRef.current?.stop();
    setEcouteActive(false);
  }

  function demarrerMicro() {
    if (chargement) return;

    if (ecouteActive) {
      arreterMicro();
      return;
    }

    const Constructeur = obtenirConstructeurVocal();

    if (!Constructeur) {
      setErreurMicro(t.reconnaissanceNonPrise);
      return;
    }

    setErreurMicro("");
    arreterLecture();

    try {
      const reconnaissance = new Constructeur();
      reconnaissance.lang = langueVocale(langue);
      reconnaissance.continuous = false;
      reconnaissance.interimResults = true;

      reconnaissance.onresult = (event) => {
        const resultat = event.results[event.resultIndex];
        if (!resultat) return;

        const texteReconnu = resultat[0].transcript.trim();
        if (!texteReconnu) return;

        setQuestion(texteReconnu);

        if (resultat.isFinal) {
          reconnaissanceRef.current = null;
          setEcouteActive(false);
          void envoyerTexte(texteReconnu);
        }
      };

      reconnaissance.onerror = (event) => {
        setEcouteActive(false);
        reconnaissanceRef.current = null;

        const erreurs: Record<string, string> = {
          "not-allowed": t.microRefuse,
          "audio-capture": t.aucunMicro,
          "no-speech": t.aucuneParole,
          network: t.erreurReseau,
          "service-not-allowed": t.serviceBloque,
          aborted: "",
        };

        setErreurMicro(erreurs[event.error] ?? t.erreurEcoute);
      };

      reconnaissance.onend = () => {
        setEcouteActive(false);

        if (reconnaissanceRef.current === reconnaissance) {
          reconnaissanceRef.current = null;
        }
      };

      reconnaissanceRef.current = reconnaissance;
      setEcouteActive(true);
      reconnaissance.start();
    } catch (erreur) {
      reconnaissanceRef.current = null;
      setEcouteActive(false);
      setErreurMicro(
        erreur instanceof Error ? erreur.message : t.demarrageImpossible,
      );
    }
  }

  async function envoyerTexte(texteBrut: string) {
    const texteQuestion = texteBrut.trim();

    if (!texteQuestion || chargement) return;

    setErreurMicro("");
    arreterLecture();

    const historiqueMessages = messages
      .filter(
        (message) =>
          !Object.values(bienvenue).includes(message.content) ||
          messages.length > 1,
      )
      .slice(-10)
      .map(({ role, content }) => ({
        role,
        content: content.slice(0, 7900),
      }))
      .filter((message) => message.content.trim().length > 0);

    setMessages((anciens) => [
      ...anciens,
      { role: "user", content: texteQuestion },
    ]);

    setQuestion("");
    setChargement(true);
    const reqSeq = ++requestSeqRef.current;
    const targetConvId = activeConvIdRef.current;

    try {
      const resultat = await sendTutorChat(
        submissionId,
        texteQuestion.slice(0, 4000),
        historiqueMessages,
        langue,
      );

      // B53 : ignore la reponse si l'utilisateur a change de discussion ou de soumission entre-temps
      if (
        requestSeqRef.current !== reqSeq ||
        activeConvIdRef.current !== targetConvId
      ) {
        return;
      }

      const reponse = resultat.answer?.trim();
      if (!reponse) throw new Error(t.reponseVide);

      setMessages((anciens) => [
        ...anciens,
        { role: "assistant", content: reponse },
      ]);

      if (lectureActive) ecouterTexte(reponse);
    } catch (erreur) {
      if (
        requestSeqRef.current !== reqSeq ||
        activeConvIdRef.current !== targetConvId
      ) {
        return;
      }
      console.error("Erreur du tuteur IA :", erreur);

      const detail =
        erreur instanceof Error ? erreur.message : "Unknown error.";

      setMessages((anciens) => [
        ...anciens,
        {
          role: "assistant",
          content: t.erreurReponse + detail + t.verifierBackend,
        },
      ]);
    } finally {
      if (requestSeqRef.current === reqSeq) {
        setChargement(false);
      }
    }
  }

  function envoyerQuestion(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    void envoyerTexte(question);
  }

  function nouvelleConversation() {
    requestSeqRef.current += 1;
    reconnaissanceRef.current?.abort();
    reconnaissanceRef.current = null;

    setEcouteActive(false);
    setErreurMicro("");
    arreterLecture();
    setQuestion("");
    setChargement(false);

    const conversation = creerConversation([messageBienvenue(langue)], langue);

    setHistorique((ancien) => ({
      conversations: [
        conversation,
        ...ancien.conversations.filter(
          (element) => element.id !== conversation.id,
        ),
      ],
      conversationActiveId: conversation.id,
    }));

    activeConvIdRef.current = conversation.id;
    setConversationActiveId(conversation.id);
    setMessages(conversation.messages);
  }

  function ouvrirConversation(id: string) {
    const conversation = historique.conversations.find(
      (element) => element.id === id,
    );

    if (!conversation) return;

    requestSeqRef.current += 1;
    reconnaissanceRef.current?.abort();
    reconnaissanceRef.current = null;

    setEcouteActive(false);
    setErreurMicro("");
    arreterLecture();
    setQuestion("");
    setChargement(false);

    activeConvIdRef.current = conversation.id;
    setConversationActiveId(conversation.id);
    setMessages(conversation.messages);
  }

  function supprimerConversation(id: string) {
    const confirmation = window.confirm(
      langue === "en"
        ? "Delete this conversation permanently?"
        : langue === "wo"
          ? "Ndax bëgg nga far waxtaan wii?"
          : t.confirmationEffacer,
    );

    if (!confirmation) return;

    // A62 : invalide toute requete en cours et arrete micro / synthese vocale
    if (id === conversationActiveId) {
      requestSeqRef.current += 1;
      reconnaissanceRef.current?.abort();
      reconnaissanceRef.current = null;
      setEcouteActive(false);
      setErreurMicro("");
      arreterLecture();
      setQuestion("");
      setChargement(false);
    }

    const conversationsRestantes = historique.conversations.filter(
      (conversation) => conversation.id !== id,
    );

    if (conversationsRestantes.length === 0) {
      const conversation = creerConversation(
        [messageBienvenue(langue)],
        langue,
      );

      setHistorique({
        conversations: [conversation],
        conversationActiveId: conversation.id,
      });

      activeConvIdRef.current = conversation.id;
      setConversationActiveId(conversation.id);
      setMessages(conversation.messages);
      return;
    }

    const nouvelleActive =
      id === conversationActiveId
        ? conversationsRestantes[0]
        : conversationsRestantes.find(
            (conversation) => conversation.id === conversationActiveId,
          ) ?? conversationsRestantes[0];

    setHistorique({
      conversations: conversationsRestantes,
      conversationActiveId: nouvelleActive.id,
    });

    activeConvIdRef.current = nouvelleActive.id;
    setConversationActiveId(nouvelleActive.id);
    setMessages(nouvelleActive.messages);
  }

  const boutonSecondaire =
    "flex items-center gap-2 rounded-xl border border-[var(--bordure)] bg-[var(--verre)] px-3 py-2 text-sm text-[var(--texte)] transition hover:border-indigo-500/50 hover:bg-indigo-500/5";

  const champ =
    "w-full rounded-xl border border-[var(--bordure)] bg-[var(--fond-secondaire)] p-3 text-[var(--texte)] outline-none placeholder:text-[var(--texte-secondaire)] focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20";

  const voixTriees = [...voixDisponibles].sort((a, b) => {
    const languePreferee = langueVocale(langue).toLowerCase();
    const aExacte = a.lang.toLowerCase() === languePreferee;
    const bExacte = b.lang.toLowerCase() === languePreferee;

    if (aExacte && !bExacte) return -1;
    if (!aExacte && bExacte) return 1;

    const aPreferee = a.lang.toLowerCase().startsWith(langue);
    const bPreferee = b.lang.toLowerCase().startsWith(langue);

    if (aPreferee && !bPreferee) return -1;
    if (!aPreferee && bPreferee) return 1;

    return a.name.localeCompare(b.name);
  });

  const raccourcisPostTp: Record<Langue, { label: string; prompt: string }[]> = {
    fr: [
      {
        label: "Explique ce qui m'a échappé",
        prompt:
          "Peux-tu m'expliquer en profondeur les notions que j'ai mal comprises ou les erreurs constatées dans mon TP ?",
      },
      {
        label: "Autres façons de coder ce TP",
        prompt:
          "Montre-moi 2 ou 3 autres façons propres et idiomatiques de coder ce TP en Python, et compare-les avec ma solution.",
      },
      {
        label: "Conseils pour progresser",
        prompt:
          "Quels conseils concrets et bonnes pratiques me donnes-tu pour progresser à partir de ce TP ?",
      },
    ],
    en: [
      {
        label: "Explain what I missed",
        prompt:
          "Can you deeply explain the concepts I missed or the mistakes found in my assignment?",
      },
      {
        label: "Other ways to code this",
        prompt:
          "Show me 2 or 3 alternative, clean Pythonic ways to code this assignment and compare them with my solution.",
      },
      {
        label: "Tips to improve",
        prompt:
          "What concrete advice and best practices do you recommend so I can improve after this assignment?",
      },
    ],
    wo: [
      {
        label: "Leeral li ma gëna jafe",
        prompt:
          "Man nga ma leeral bu baax li ma juum walla li ma xamul woon ci sama TP bi ?",
      },
      {
        label: "Yeneen yooni bind kod bi",
        prompt:
          "Wone ma 2 walla 3 yeneen yoon yu rafet ci Python ngir defar TP bii, nga méngale ko ak sama kod.",
      },
      {
        label: "Ndigal ngir jëm kanam",
        prompt:
          "Yan ndigal nga ma jox ngir ma gën a yokk sama xam-xam ci porogaraam gannaaw TP bii ?",
      },
    ],
  };

  if (!submissionId || !user || statusLoading || statusError || !tutorStatus?.allowed) {
    const lockTitle =
      langue === "en"
        ? "Post-TP AI Tutor Locked"
        : langue === "wo"
          ? "Ndimbalukaay IA bi tëju na"
          : "Tuteur IA verrouillé (mode post-TP uniquement)";

    const lockMessage = !user
      ? langue === "en"
        ? "Sign in with GitHub and complete your assignment first to unlock the AI Tutor."
        : langue === "wo"
          ? "Duggal ci GitHub te matal sa TP balaa ngay ubbi Ndimbalukaay IA bi."
          : "Connectez-vous avec GitHub et terminez d'abord votre TP pour débloquer le Tuteur IA."
      : !submissionId
        ? langue === "en"
          ? "To prevent cheating during evaluations, the AI Tutor is only accessible from your final report once your assignment is completed."
          : langue === "wo"
            ? "Ngir bañ ñu njuum ci natt yi, Ndimbalukaay IA bi ci sa rapport bu mujj rekk lay ubbeeku."
            : "Pour éviter toute triche pendant les questions ou le défi, le Tuteur IA s'ouvre uniquement depuis votre rapport final une fois le TP terminé."
        : statusError ||
          tutorStatus?.reason ||
          (langue === "en"
            ? "Complete your current assignment evaluation to unlock the AI Tutor."
            : "Terminez votre évaluation en cours pour débloquer le Tuteur IA.");

    return (
      <main
        className="mx-auto w-full max-w-3xl space-y-6 p-4 md:p-8"
        style={{ color: "var(--texte)" }}
      >
        <section
          className="space-y-4 rounded-2xl border p-6"
          style={{ borderColor: "var(--bordure)", background: "var(--fond-secondaire)" }}
        >
          <div className="flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-indigo-500/15 text-indigo-400">
              {statusLoading ? <Loader2 size={22} className="animate-spin" /> : <Lock size={22} />}
            </div>
            <div>
              <h1 className="text-xl font-bold">{lockTitle}</h1>
              <p className="text-xs" style={{ color: "var(--texte-secondaire)" }}>
                CodeCheck · Anti-triche &amp; Accompagnement post-TP
              </p>
            </div>
          </div>

          {!statusLoading && (
            <p className="text-sm leading-6" style={{ color: "var(--texte-secondaire)" }}>
              {lockMessage}
            </p>
          )}

          <div className="flex flex-wrap gap-3 pt-2">
            {submissionId && (
              <Link
                to={`/rapport/${submissionId}`}
                className="inline-flex items-center gap-2 rounded-xl border px-4 py-2 text-sm font-medium"
                style={{
                  borderColor: "var(--bordure)",
                  background: "var(--verre)",
                  color: "var(--texte)",
                  textDecoration: "none",
                }}
              >
                <ArrowLeft size={16} />
                {langue === "en" ? "Back to report" : langue === "wo" ? "Dellu ci rapport bi" : "Retour au rapport"}
              </Link>
            )}
            <Link
              to="/"
              className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white"
              style={{ textDecoration: "none" }}
            >
              {langue === "en" ? "Back to home" : langue === "wo" ? "Dellu ci dal bi" : "Retour à l'accueil"}
            </Link>
          </div>
        </section>
      </main>
    );
  }

  return (
    <main
      className="mx-auto w-full max-w-5xl space-y-6 p-4 md:p-6"
      style={{ color: "var(--texte)" }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
        <Link
          to={`/rapport/${submissionId}`}
          className="inline-flex items-center gap-2 rounded-xl border px-3 py-1.5"
          style={{
            borderColor: "var(--bordure)",
            background: "var(--verre)",
            color: "var(--texte)",
            textDecoration: "none",
          }}
        >
          <ArrowLeft size={15} />
          {langue === "en" ? "Back to my TP report" : langue === "wo" ? "Dellu ci rapportu TP bi" : "Retour au rapport du TP"}
        </Link>
        <span className="text-xs" style={{ color: "var(--texte-secondaire)" }}>
          TP : <strong>{tutorStatus.assignment_title}</strong>
          {tutorStatus.score_total !== null && tutorStatus.score_total !== undefined
            ? ` · ${tutorStatus.score_total}/100`
            : ""}
        </span>
      </div>
      <header className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-500/15 text-indigo-500">
            <Bot size={27} />
          </div>
          <div>
            <h1 className="text-2xl font-bold">{t.titre}</h1>
            <p className="text-sm" style={{ color: "var(--texte-secondaire)" }}>
              {t.sousTitre}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={nouvelleConversation} className={boutonSecondaire}>
            <Plus size={16} />
            {langue === "en" ? "New conversation" : langue === "wo" ? "Waxtaan wu bees" : "Nouvelle discussion"}
          </button>

          <button
            type="button"
            onClick={() => setParametresOuverts((ouvert) => !ouvert)}
            className={boutonSecondaire}
            aria-expanded={parametresOuverts}
          >
            <Settings2 size={18} />
            {t.parametres}
            {parametresOuverts ? <X size={16} /> : null}
          </button>
        </div>
      </header>

      {parametresOuverts && (
        <section
          className="space-y-5 rounded-2xl border p-5"
          style={{ borderColor: "var(--bordure)", background: "var(--verre)" }}
        >
          <div className="flex items-center justify-between">
            <div>
              <h2 className="font-semibold">{t.titreParametres}</h2>
              <p className="mt-1 text-xs" style={{ color: "var(--texte-secondaire)" }}>
                {t.descriptionParametres}
              </p>
            </div>
            <button
              type="button"
              onClick={() => setParametresOuverts(false)}
              aria-label={t.fermer}
              className="rounded-lg p-2 transition hover:bg-indigo-500/10"
            >
              <X size={18} />
            </button>
          </div>

          <label className="block space-y-2">
            <span className="text-sm font-medium">{t.voix}</span>
            <select
              value={voixChoisie}
              onChange={(e) => setVoixChoisie(e.target.value)}
              className={champ}
              disabled={voixDisponibles.length === 0}
            >
              {voixDisponibles.length === 0 && <option value="">{t.chargementVoix}</option>}
              {voixTriees.map((voix) => (
                <option key={voix.voiceURI} value={voix.voiceURI}>
                  {voix.name} — {voix.lang}{voix.default ? ` · ${t.voixDefaut}` : ""}
                </option>
              ))}
            </select>
            <span className="block text-xs" style={{ color: "var(--texte-secondaire)" }}>
              {voixDisponibles.length > 0
                ? t.voixDisponibles(voixDisponibles.length)
                : t.rechercheVoix}
            </span>
          </label>

          {erreurAudio && (
            <div role="status" className="flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-sm">
              <AlertCircle size={18} className="mt-0.5 shrink-0 text-amber-500" />
              <p>{erreurAudio}</p>
            </div>
          )}

          <div className="space-y-3">
            <div className="flex items-center justify-between gap-3">
              <label htmlFor="vitesse-lecture" className="text-sm font-medium">{t.vitesse}</label>
              <span className="rounded-lg bg-indigo-500/10 px-3 py-1 text-sm font-semibold text-indigo-500">
                {vitesse.toFixed(1)}×
              </span>
            </div>
            <input
              id="vitesse-lecture"
              type="range"
              min="0.7"
              max="2"
              step="0.1"
              value={vitesse}
              onChange={(e) => setVitesse(Number(e.target.value))}
              className="w-full cursor-pointer accent-indigo-500"
            />
            <div className="flex justify-between text-xs" style={{ color: "var(--texte-secondaire)" }}>
              <span>{t.lent} · 0,7×</span>
              <span>1,2× {t.normal}</span>
              <span>2× {t.rapide} ⚡</span>
            </div>
          </div>

          <label className="flex items-center gap-3 text-sm">
            <input
              type="checkbox"
              checked={lectureActive}
              onChange={(e) => {
                setLectureActive(e.target.checked);
                if (!e.target.checked) arreterLecture();
              }}
              className="accent-indigo-500"
            />
            {t.lectureAuto}
          </label>

          <div className="flex flex-wrap gap-3">
            <button
              type="button"
              onClick={() => ecouterTexte(t.texteTest)}
              className="flex items-center gap-2 rounded-xl bg-indigo-600 px-4 py-2 text-white transition hover:bg-indigo-700"
            >
              <Play size={16} />
              {t.testerVoix}
            </button>
            <button type="button" onClick={arreterLecture} className={boutonSecondaire}>
              <Square size={16} />
              {t.arreterLecture}
            </button>
          </div>
        </section>
      )}

      <section
        className="flex items-start gap-3 rounded-2xl border p-4 text-sm"
        style={{ background: "var(--fond-secondaire)", borderColor: "var(--bordure)" }}
      >
        <Sparkles size={20} className="mt-0.5 shrink-0 text-indigo-500" />
        <p>{t.presentation}</p>
      </section>

      <section
        className="space-y-3 rounded-2xl border p-4"
        style={{ borderColor: "var(--bordure)", background: "var(--verre)" }}
      >
        <div className="flex items-center gap-2">
          <History size={20} className="text-indigo-500" />
          <h2 className="font-semibold">
            {langue === "en" ? "Conversation history" : langue === "wo" ? "Waxtaani woon" : "Historique des conversations"}
          </h2>
          <span className="ml-auto rounded-full px-2 py-1 text-xs" style={{ background: "var(--fond-secondaire)" }}>
            {historique.conversations.length}
          </span>
        </div>

        {historique.conversations.length === 0 ? (
          <p className="py-3 text-sm" style={{ color: "var(--texte-secondaire)" }}>
            {langue === "en" ? "No conversations yet." : langue === "wo" ? "Amul waxtaan." : "Aucune conversation enregistrée."}
          </p>
        ) : (
          <div className="max-h-72 space-y-2 overflow-y-auto">
            {[...historique.conversations]
              .sort((a, b) => b.dateModification - a.dateModification)
              .map((conversation) => {
                const active = conversation.id === conversationActiveId;

                return (
                  <div
                    key={conversation.id}
                    className="flex items-center gap-2 rounded-xl border p-3"
                    style={{
                      borderColor: active ? "rgb(99 102 241 / 0.65)" : "var(--bordure)",
                      background: active ? "rgb(99 102 241 / 0.08)" : "var(--fond-secondaire)",
                    }}
                  >
                    <MessageSquare size={18} className="shrink-0 text-indigo-500" />
                    <button
                      type="button"
                      onClick={() => ouvrirConversation(conversation.id)}
                      className="min-w-0 flex-1 text-left"
                      title={conversation.titre}
                    >
                      <span className="block truncate text-sm font-medium">{conversation.titre}</span>
                      <span className="mt-1 block text-xs" style={{ color: "var(--texte-secondaire)" }}>
                        {conversation.messages.filter((message) => message.role === "user").length}{" "}
                        {langue === "en" ? "question(s)" : langue === "wo" ? "laaj" : "question(s)"}
                        {" · "}
                        {new Date(conversation.dateModification).toLocaleDateString(
                          langue === "en" ? "en-US" : langue === "wo" ? "wo-SN" : "fr-FR",
                        )}
                      </span>
                    </button>

                    {active && (
                      <span className="text-xs font-medium text-indigo-500">
                        {langue === "en" ? "Open" : langue === "wo" ? "Ubbi" : "Ouverte"}
                      </span>
                    )}

                    <button
                      type="button"
                      onClick={() => supprimerConversation(conversation.id)}
                      className="shrink-0 rounded-lg p-2 text-red-500 transition hover:bg-red-500/10"
                      title={langue === "en" ? "Delete conversation" : langue === "wo" ? "Far waxtaan" : "Supprimer la conversation"}
                      aria-label={langue === "en" ? "Delete conversation" : langue === "wo" ? "Far waxtaan" : "Supprimer la conversation"}
                    >
                      <Trash2 size={17} />
                    </button>
                  </div>
                );
              })}
          </div>
        )}
      </section>

      <section
        className="flex min-h-[420px] flex-col overflow-hidden rounded-2xl border"
        style={{ borderColor: "var(--bordure)", background: "var(--verre)" }}
        aria-label={t.conversation}
      >
        <div className="flex items-center gap-3 border-b p-4" style={{ borderColor: "var(--bordure)" }}>
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-500/15 text-indigo-500">
            <Bot size={22} />
          </div>
          <div>
            <h2 className="font-semibold">{t.conversation}</h2>
            <p className="text-xs" style={{ color: "var(--texte-secondaire)" }}>
              {ecouteActive ? t.ecouteEnCours : chargement ? t.preparation : lectureEnCours ? t.lectureEnCours : t.pret}
            </p>
          </div>
          <span className="ml-auto flex items-center gap-2 text-xs">
            <span className="h-2 w-2 rounded-full bg-emerald-500" />
            {t.assistant}
          </span>
        </div>

        <div className="flex-1 space-y-5 p-4 md:p-6">
          {messages.map((message, index) => (
            <article
              key={`${index}-${message.role}`}
              className={`flex items-start gap-3 ${message.role === "user" ? "flex-row-reverse" : ""}`}
            >
              <div
                className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl ${
                  message.role === "assistant" ? "bg-indigo-500/15 text-indigo-500" : "bg-slate-500/15"
                }`}
              >
                {message.role === "assistant" ? <Bot size={19} /> : <UserRound size={19} />}
              </div>

              <div className={`max-w-[85%] space-y-2 ${message.role === "user" ? "text-right" : ""}`}>
                <div
                  className={`inline-block whitespace-pre-wrap break-words rounded-2xl px-4 py-3 text-left text-sm leading-6 ${
                    message.role === "user" ? "bg-indigo-600 text-white" : "border"
                  }`}
                  style={message.role === "assistant" ? {
                    background: "var(--fond-secondaire)",
                    borderColor: "var(--bordure)",
                    color: "var(--texte)",
                  } : undefined}
                >
                  {message.content}
                </div>

                {message.role === "assistant" && (
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => ecouterTexte(message.content)}
                      className="inline-flex items-center gap-2 rounded-lg px-2 py-1 text-xs transition hover:bg-indigo-500/10"
                      style={{ color: "var(--texte-secondaire)" }}
                      aria-label={t.ecouterCetteReponse}
                    >
                      <Volume2 size={15} />
                      {t.ecouter}
                    </button>
                  </div>
                )}
              </div>
            </article>
          ))}

          {chargement && (
            <p role="status" aria-live="polite" className="ml-12 animate-pulse text-sm" style={{ color: "var(--texte-secondaire)" }}>
              {t.preparation}
            </p>
          )}
          <div ref={finConversation} />
        </div>

        <form onSubmit={envoyerQuestion} className="border-t p-4" style={{ borderColor: "var(--bordure)" }}>
          <div className="mb-3 flex flex-wrap gap-2">
            {raccourcisPostTp[langue].map((item) => (
              <button
                key={item.label}
                type="button"
                disabled={chargement}
                onClick={() => void envoyerTexte(item.prompt)}
                className="rounded-full border px-3 py-1.5 text-xs font-medium transition hover:border-indigo-500/60 hover:bg-indigo-500/10 disabled:opacity-50"
                style={{
                  borderColor: "var(--bordure)",
                  background: "var(--fond-secondaire)",
                  color: "var(--texte)",
                }}
              >
                {item.label}
              </button>
            ))}
          </div>

          <label htmlFor="question-tuteur" className="mb-2 block text-sm font-medium">
            {t.question}
          </label>

          {ecouteActive && (
            <div role="status" aria-live="polite" className="mb-3 flex items-center gap-2 rounded-xl border border-red-500/30 bg-red-500/10 p-3 text-sm text-red-500">
              <AudioLines size={18} className="animate-pulse" />
              <span className="flex-1">{t.ecoute}</span>
              <span className="h-2 w-2 animate-pulse rounded-full bg-red-500" />
            </div>
          )}

          {erreurMicro && (
            <div role="alert" className="mb-3 flex items-start gap-2 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-sm">
              <AlertCircle size={18} className="mt-0.5 shrink-0 text-amber-500" />
              <p>{erreurMicro}</p>
            </div>
          )}

          <div className="flex items-end gap-2 sm:gap-3">
            <textarea
              id="question-tuteur"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  e.currentTarget.form?.requestSubmit();
                }
              }}
              placeholder={ecouteActive ? t.placeholderEcoute : t.placeholderQuestion}
              rows={2}
              maxLength={4000}
              disabled={chargement}
              className={`${champ} min-h-12 min-w-0 flex-1 resize-y text-sm disabled:cursor-not-allowed disabled:opacity-60`}
            />

            <button
              type="button"
              onClick={demarrerMicro}
              disabled={chargement || !supportMicro}
              title={!supportMicro ? t.microNonDisponible : ecouteActive ? t.arreterMicro : t.parler}
              aria-label={ecouteActive ? t.arreterMicro : t.parler}
              aria-pressed={ecouteActive}
              className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl border transition disabled:cursor-not-allowed disabled:opacity-50 ${
                ecouteActive
                  ? "animate-pulse border-red-500 bg-red-500 text-white"
                  : "border-indigo-500/30 bg-indigo-500/10 text-indigo-500 hover:bg-indigo-500/20"
              }`}
            >
              {ecouteActive ? <MicOff size={20} /> : <Mic size={20} />}
            </button>

            <button
              type="submit"
              disabled={!question.trim() || chargement}
              className="flex h-12 shrink-0 items-center justify-center gap-2 rounded-xl bg-indigo-600 px-3 text-white transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50 sm:px-4"
              aria-label={t.envoyer}
            >
              <Send size={18} />
              <span className="hidden sm:inline">{chargement ? t.envoi : t.envoyer}</span>
            </button>
          </div>

          <p className="mt-2 text-xs" style={{ color: "var(--texte-secondaire)" }}>
            {t.toucheClavier}
            {supportMicro ? ` ${t.aideMicro}` : ` ${t.microNonDisponible}`}
          </p>
        </form>
      </section>

      <p className="text-center text-xs" style={{ color: "var(--texte-secondaire)" }}>
        {t.sauvegarde}
      </p>
    </main>
  );
}
