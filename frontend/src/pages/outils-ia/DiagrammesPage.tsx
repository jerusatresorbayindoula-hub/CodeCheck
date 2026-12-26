
import { useState, type FormEvent } from "react";
import { Workflow, Sparkles, Send, Network } from "lucide-react";

export default function DiagrammesPage() {
  const [description, setDescription] = useState("");
  const [typeDiagramme, setTypeDiagramme] = useState("classes");

  function genererDiagramme(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();

    if (!description.trim()) return;

    alert(
      "La génération des diagrammes sera connectée au service IA dans une prochaine étape.",
    );
  }

  return (
    <main className="application">
      <section className="accueil">
        <p className="etiquette">
          <Sparkles size={16} /> OUTILS IA
        </p>

        <h1>
          Générateur de <span>diagrammes</span>
        </h1>

        <p className="description">
          Transformez votre code ou une idée en représentation visuelle
          pour mieux comprendre le fonctionnement d'un programme.
        </p>

        <section
          style={{
            maxWidth: "800px",
            margin: "40px auto",
            padding: "24px",
            border: "1px solid var(--bordure)",
            borderRadius: "16px",
            background: "var(--fond-secondaire)",
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: "12px",
              marginBottom: "24px",
            }}
          >
            <Workflow size={30} />

            <div>
              <h2 style={{ margin: 0 }}>Créer un diagramme</h2>
              <p
                style={{
                  margin: "5px 0 0",
                  color: "var(--texte-secondaire)",
                }}
              >
                Décrivez ce que vous souhaitez représenter.
              </p>
            </div>
          </div>

          <form onSubmit={genererDiagramme}>
            <label
              htmlFor="type-diagramme"
              style={{ display: "block", marginBottom: "8px" }}
            >
              Type de diagramme
            </label>

            <select
              id="type-diagramme"
              value={typeDiagramme}
              onChange={(e) => setTypeDiagramme(e.target.value)}
              style={{
                width: "100%",
                padding: "12px",
                marginBottom: "20px",
                border: "1px solid var(--bordure)",
                borderRadius: "8px",
                background: "var(--fond)",
                color: "var(--texte)",
              }}
            >
              <option value="classes">Diagramme de classes UML</option>
              <option value="sequence">Diagramme de séquence UML</option>
              <option value="flux">Organigramme / diagramme de flux</option>
            </select>

            <label
              htmlFor="description-diagramme"
              style={{ display: "block", marginBottom: "8px" }}
            >
              Votre description
            </label>

            <textarea
              id="description-diagramme"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Ex. : représente une classe Étudiant avec son nom, son âge et sa méthode étudier()."
              rows={5}
              required
              style={{
                width: "100%",
                boxSizing: "border-box",
                padding: "12px",
                marginBottom: "20px",
                border: "1px solid var(--bordure)",
                borderRadius: "8px",
                background: "var(--fond)",
                color: "var(--texte)",
                resize: "vertical",
              }}
            />

            <button
              type="submit"
              className="bouton-principal"
              disabled={!description.trim()}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: "8px",
              }}
            >
              <Send size={18} />
              Préparer mon diagramme
            </button>
          </form>

          <div
            style={{
              marginTop: "28px",
              padding: "18px",
              borderRadius: "12px",
              background: "var(--fond)",
            }}
          >
            <Network size={24} />

            <h3>Aperçu du futur espace de travail</h3>

            <p style={{ color: "var(--texte-secondaire)" }}>
              Le diagramme généré apparaîtra ici. Nous ajouterons ensuite
              l'affichage visuel, les questions sur le diagramme et la
              possibilité de le régénérer.
            </p>
          </div>
        </section>
      </section>
    </main>
  );
}
