import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  CheckCircle2,
  Loader2,
  Lock,
  Package,
  PenLine,
} from "lucide-react";
import { createAssignment, getAssignment } from "../api/client";
import { useAuth } from "../context/AuthContext";
import type { AssignmentOut } from "../types/api";
import "./CreerTpPage.css";

function parseDependenciesInput(raw: string): string[] {
  return raw
    .split(/[\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean);
}

function CreerTpPage() {
  const { user } = useAuth();
  const isTeacher = user?.role === "teacher";
  const defaultClass = user?.classes?.[0]?.code || "L3GL-ISI";

  const [titre, setTitre] = useState("");
  const [classCode, setClassCode] = useState(defaultClass);
  const [description, setDescription] = useState("");
  const [langage, setLangage] = useState("Python");
  const [targetFile, setTargetFile] = useState("stats.py");
  const [dependenciesRaw, setDependenciesRaw] = useState("");
  const [consignes, setConsignes] = useState("");
  const [message, setMessage] = useState("");
  const [erreur, setErreur] = useState("");
  const [envoi, setEnvoi] = useState(false);
  const [createdTp, setCreatedTp] = useState<AssignmentOut | null>(null);

  // Polling automatique tant que l'image Docker dynamique du TP est en cours de construction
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
        // Ignore une erreur ponctuelle de polling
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
      setErreur("Veuillez remplir tous les champs obligatoires.");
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
        dependencies: deps,
      });
      setCreatedTp(created);
      setMessage(
        `TP créé avec succès ! Identifiant : ${created.id} (classe ${created.class_code}).`
      );
      setTitre("");
      setDescription("");
      setConsignes("");
      setDependenciesRaw("");
    } catch (err) {
      setErreur(
        err instanceof Error
          ? err.message
          : "Impossible d'enregistrer le TP. Vérifiez votre connexion enseignant."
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
    setTargetFile("stats.py");
    setDependenciesRaw("");
    setConsignes("");
    setMessage("");
    setErreur("");
    setCreatedTp(null);
  }

  return (
    <main className="creer-tp-page">
      <div className="creer-tp-conteneur">
        <p className="creer-tp-etiquette">CODECHECK · ESPACE ENSEIGNANT</p>

        <h1>Créer un TP</h1>

        <p className="creer-tp-introduction">
          Préparez un nouveau travail pratique pour vos étudiants. Définissez
          les objectifs, la classe, le langage, les dépendances Docker
          éventuelles et les consignes de l'exercice.
        </p>

        {!isTeacher ? (
          <div className="creer-tp-indication">
            <span className="creer-tp-indication-icone">
              <Lock size={20} strokeWidth={1.8} />
            </span>
            <div>
              <strong>Connexion enseignant requise</strong>
              <p>
                Connectez-vous d'abord dans l'{" "}
                <Link to="/enseignant">espace enseignant</Link> pour créer un TP
                associé à votre classe.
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
                <strong>Préparez votre exercice</strong>
                <p>
                  Les champs marqués d'un astérisque (*) sont obligatoires.
                </p>
              </div>
            </div>

            <form className="creer-tp-formulaire" onSubmit={creerTp}>
              <section className="creer-tp-section">
                <h2>Informations générales</h2>
                <p className="creer-tp-section-description">
                  Présentez le travail pratique aux étudiants.
                </p>

                <div className="creer-tp-champ">
                  <label htmlFor="titre-tp">Titre du TP *</label>
                  <input
                    id="titre-tp"
                    type="text"
                    placeholder="Ex. : TP3 — Calcul scientifique avec NumPy"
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
                  <label htmlFor="classe-tp">Code de la classe *</label>
                  <input
                    id="classe-tp"
                    type="text"
                    placeholder="Ex. : L3GL-ISI"
                    value={classCode}
                    onChange={(e) => setClassCode(e.target.value)}
                    required
                  />
                </div>

                <div className="creer-tp-champ">
                  <label htmlFor="description-tp">Description *</label>
                  <textarea
                    id="description-tp"
                    placeholder="Présentez brièvement les objectifs de ce TP..."
                    value={description}
                    onChange={(e) => {
                      setDescription(e.target.value);
                      setMessage("");
                      setErreur("");
                    }}
                    rows={4}
                    required
                  />
                </div>
              </section>

              <section className="creer-tp-section">
                <h2>Paramètres de programmation & Sandbox Docker</h2>
                <p className="creer-tp-section-description">
                  Précisez le langage, le fichier cible analysé et les
                  bibliothèques à embarquer dans l'image Docker dédiée au TP.
                </p>

                <div className="creer-tp-champ">
                  <label htmlFor="langage-tp">
                    Langage de programmation *
                  </label>

                  <select
                    id="langage-tp"
                    value={langage}
                    onChange={(e) => setLangage(e.target.value)}
                    required
                  >
                    <option value="Python">Python</option>
                    <option value="JavaScript">JavaScript</option>
                    <option value="Java">Java</option>
                    <option value="C">C</option>
                    <option value="C++">C++</option>
                  </select>
                </div>

                <div className="creer-tp-champ">
                  <label htmlFor="fichier-tp">Fichier cible analysé *</label>
                  <input
                    id="fichier-tp"
                    type="text"
                    placeholder="Ex. : stats.py"
                    value={targetFile}
                    onChange={(e) => setTargetFile(e.target.value)}
                    required
                  />
                </div>

                {langage === "Python" && (
                  <div className="creer-tp-champ">
                    <label
                      htmlFor="deps-tp"
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: "6px",
                      }}
                    >
                      <Package size={15} />
                      Dépendances Python (optionnel — build Docker dynamique)
                    </label>
                    <input
                      id="deps-tp"
                      type="text"
                      placeholder="Ex. : numpy==2.1.3, pandas (laisser vide pour l'image standard)"
                      value={dependenciesRaw}
                      onChange={(e) => setDependenciesRaw(e.target.value)}
                    />
                    <span
                      style={{
                        fontSize: "12px",
                        color: "var(--texte-secondaire)",
                        marginTop: "4px",
                        display: "block",
                      }}
                    >
                      Si renseigné, CodeCheck construit automatiquement une
                      image Docker dédiée à ce TP. Les exécutions étudiantes
                      restent strictement hors-ligne (--network none).
                    </span>
                  </div>
                )}
              </section>

              <section className="creer-tp-section">
                <h2>Consignes & défi de modification</h2>
                <p className="creer-tp-section-description">
                  Expliquez précisément ce que les étudiants doivent réaliser
                  lors du défi pratique.
                </p>

                <div className="creer-tp-champ">
                  <label htmlFor="consignes-tp">Consignes *</label>
                  <textarea
                    id="consignes-tp"
                    placeholder="Ex. : Modifiez moyenne(notes) pour ignorer les valeurs None et lever ValueError si la liste est vide..."
                    value={consignes}
                    onChange={(e) => {
                      setConsignes(e.target.value);
                      setMessage("");
                      setErreur("");
                    }}
                    rows={6}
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
                            Construction de l'image Docker{" "}
                            <code>{createdTp.docker_image}</code> en cours...
                          </span>
                        </>
                      )}
                      {createdTp.image_status === "ready" && (
                        <>
                          <CheckCircle2 size={16} style={{ color: "#4ade80" }} />
                          <span>
                            Image sandbox prête :{" "}
                            <code>{createdTp.docker_image}</code>
                            {createdTp.image_build_log
                              ? ` — ${createdTp.image_build_log}`
                              : ""}
                          </span>
                        </>
                      )}
                      {createdTp.image_status === "failed" && (
                        <>
                          <AlertTriangle size={16} style={{ color: "#f87171" }} />
                          <span>
                            Échec du build Docker ({createdTp.image_build_log})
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
                  Réinitialiser
                </button>

                <button
                  type="submit"
                  className="creer-tp-bouton-principal"
                  disabled={envoi}
                >
                  {envoi ? "Enregistrement..." : "Créer et publier le TP →"}
                </button>
              </div>
            </form>
          </>
        )}

        <Link to="/enseignant" className="creer-tp-retour">
          ← Retour à l'espace enseignant
        </Link>
      </div>
    </main>
  );
}

export default CreerTpPage;
