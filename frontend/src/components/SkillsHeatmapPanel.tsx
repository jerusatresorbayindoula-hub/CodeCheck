import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, Grid3x3, Loader2, RefreshCw } from "lucide-react";

import { ApiError, getStoredToken } from "../api/client";

export type SkillStatus =
  | "mastered"
  | "developing"
  | "at_risk"
  | "not_evaluated";

export type RemediationPriority = "high" | "medium";

export interface SkillFilterClassOut {
  id: string;
  code: string;
  name: string;
}

export interface SkillFilterAssignmentOut {
  id: string;
  title: string;
  class_code: string;
}

export interface SkillColumnOut {
  skill_id: string;
  label: string;
  description: string;
  evaluated_students: number;
  not_evaluated_students: number;
  mastered_count: number;
  developing_count: number;
  at_risk_count: number;
  average_score: number | null;
  status: SkillStatus;
  status_label: string;
}

export interface SkillCellOut {
  skill_id: string;
  label: string;
  score: number | null;
  status: SkillStatus;
  status_label: string;
  passed_count: number;
  total_count: number;
  evidence_summary: string;
}

export interface StudentSkillRowOut {
  student_key: string;
  student_name: string;
  submission_count: number;
  average_score: number | null;
  evaluated_skills_count: number;
  weak_skills: string[];
  skills: Record<string, SkillCellOut>;
}

export interface RemediationItemOut {
  skill_id: string;
  label: string;
  priority: RemediationPriority;
  priority_label: string;
  average_score: number;
  evaluated_students: number;
  affected_students_count: number;
  at_risk_students: string[];
  developing_students: string[];
  diagnosis: string;
  recommended_actions: string[];
}

export interface SkillsHeatmapResponse {
  class_code: string | null;
  assignment_id: string | null;
  available_classes: SkillFilterClassOut[];
  available_assignments: SkillFilterAssignmentOut[];
  total_submissions: number;
  total_students: number;
  evaluated_skills_count: number;
  overall_average_score: number | null;
  columns: SkillColumnOut[];
  rows: StudentSkillRowOut[];
  remediation_plan: RemediationItemOut[];
}

const API_BASE =
  (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ||
  "http://localhost:8000/api";

export async function fetchSkillsHeatmap(params?: {
  class_code?: string;
  assignment_id?: string;
  signal?: AbortSignal;
}): Promise<SkillsHeatmapResponse> {
  const qs = new URLSearchParams();
  if (params?.class_code) qs.set("class_code", params.class_code);
  if (params?.assignment_id) qs.set("assignment_id", params.assignment_id);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";

  const token = getStoredToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  };

  const response = await fetch(
    `${API_BASE}/analytics/class/skills-heatmap${suffix}`,
    {
      method: "GET",
      headers,
      signal: params?.signal,
    }
  );

  if (!response.ok) {
    let message = `Erreur serveur (${response.status}).`;
    try {
      const data = await response.json();
      if (typeof data?.detail === "string") {
        message = data.detail;
      } else if (Array.isArray(data?.detail) && data.detail[0]?.msg) {
        message = String(data.detail[0].msg);
      }
    } catch {
      // Garde le message generique si la reponse n'est pas en JSON
    }
    throw new ApiError(message, response.status);
  }

  return (await response.json()) as SkillsHeatmapResponse;
}

type Langue = "fr" | "en" | "wo";

const labelsByLang: Record<
  Langue,
  {
    title: string;
    subtitle: string;
    allClasses: string;
    refresh: string;
    loading: string;
    loadError: string;
    students: string;
    submissions: string;
    globalAverage: string;
    notEvaluated: string;
    mastered: string;
    developing: string;
    atRisk: string;
    studentCol: string;
    averageCol: string;
    emptyTitle: string;
    emptyDesc: string;
    remediationTitle: string;
    remediationEmpty: string;
    priorityHigh: string;
    priorityMedium: string;
    toWorkOn: string;
    fragile: string;
  }
> = {
  fr: {
    title: "Cartographie des compétences (Skills Heatmap)",
    subtitle:
      "Synthèse déterministe par étudiant et par compétence à partir des preuves évaluées. Sans donnée, une compétence reste « non évalué ».",
    allClasses: "Toutes mes classes",
    refresh: "Actualiser",
    loading: "Chargement de la cartographie...",
    loadError: "Impossible de charger la cartographie des compétences.",
    students: "étudiant(s)",
    submissions: "soumission(s)",
    globalAverage: "Moyenne globale",
    notEvaluated: "non évalué",
    mastered: "Maîtrisé (≥ 80 %)",
    developing: "Fragile (50–79 %)",
    atRisk: "À travailler (< 50 %)",
    studentCol: "Étudiant",
    averageCol: "Moy.",
    emptyTitle: "Aucune soumission pour ce filtre.",
    emptyDesc:
      "Les compétences apparaîtront dès que des étudiants auront soumis des travaux dans vos classes.",
    remediationTitle: "Plan de remédiation",
    remediationEmpty:
      "Aucune compétence fragile ou à travailler sur les données évaluées.",
    priorityHigh: "Priorité haute",
    priorityMedium: "Priorité moyenne",
    toWorkOn: "À travailler",
    fragile: "Fragiles",
  },
  en: {
    title: "Skills Heatmap",
    subtitle:
      "Deterministic matrix by student and skill built from evaluated evidence. Without data, a skill remains « not evaluated ».",
    allClasses: "All my classes",
    refresh: "Refresh",
    loading: "Loading skills heatmap...",
    loadError: "Unable to load skills heatmap.",
    students: "student(s)",
    submissions: "submission(s)",
    globalAverage: "Overall average",
    notEvaluated: "non évalué",
    mastered: "Mastered (≥ 80%)",
    developing: "Developing (50–79%)",
    atRisk: "At risk (< 50%)",
    studentCol: "Student",
    averageCol: "Avg.",
    emptyTitle: "No submissions for this filter.",
    emptyDesc:
      "Skills will appear once students submit work in your classes.",
    remediationTitle: "Remediation plan",
    remediationEmpty: "No weak skills detected on evaluated data.",
    priorityHigh: "High priority",
    priorityMedium: "Medium priority",
    toWorkOn: "At risk",
    fragile: "Developing",
  },
  wo: {
    title: "Cartographie bu xam-xam (Skills Heatmap)",
    subtitle:
      "Xool xam-xam yi ci jàngkat bu nekk. Bu amul donée, di na wax « non évalué ».",
    allClasses: "Samay klase yépp",
    refresh: "Yeesal",
    loading: "Mi ngi yeb...",
    loadError: "Mënul a yeb cartographie bi.",
    students: "jàngkat",
    submissions: "yónnee",
    globalAverage: "Diggante",
    notEvaluated: "non évalué",
    mastered: "Baax (≥ 80 %)",
    developing: "Diggante (50–79 %)",
    atRisk: "Wara liggéey (< 50 %)",
    studentCol: "Jàngkat",
    averageCol: "Digg.",
    emptyTitle: "Amul yónnee ci tànn bii.",
    emptyDesc: "Xam-xam yi dinañu feeñ bu ñu yónnee liggéey.",
    remediationTitle: "Pëlanu ndimbal",
    remediationEmpty: "Amul xam-xam bu néew ci donée yi.",
    priorityHigh: "Lu jëkk (kóon)",
    priorityMedium: "Diggante",
    toWorkOn: "Wara liggéey",
    fragile: "Diggante",
  },
};

function getCellStyle(status: SkillStatus): {
  background: string;
  border: string;
  color: string;
} {
  switch (status) {
    case "mastered":
      return {
        background: "rgba(34, 197, 94, 0.16)",
        border: "1px solid rgba(74, 222, 128, 0.45)",
        color: "#4ade80",
      };
    case "developing":
      return {
        background: "rgba(245, 158, 11, 0.16)",
        border: "1px solid rgba(251, 191, 36, 0.45)",
        color: "#fbbf24",
      };
    case "at_risk":
      return {
        background: "rgba(239, 68, 68, 0.16)",
        border: "1px solid rgba(248, 113, 113, 0.45)",
        color: "#f87171",
      };
    case "not_evaluated":
    default:
      return {
        background: "var(--fond)",
        border: "1px dashed var(--bordure)",
        color: "var(--texte-secondaire)",
      };
  }
}

export interface SkillsHeatmapPanelProps {
  assignmentId?: string;
  langue?: Langue;
}

export default function SkillsHeatmapPanel({
  assignmentId,
  langue = "fr",
}: SkillsHeatmapPanelProps) {
  const t = labelsByLang[langue];
  const [selectedClass, setSelectedClass] = useState("");
  const [reloadTick, setReloadTick] = useState(0);
  const [data, setData] = useState<SkillsHeatmapResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");

    fetchSkillsHeatmap({
      class_code: selectedClass || undefined,
      assignment_id: assignmentId || undefined,
      signal: controller.signal,
    })
      .then((res) => {
        setData(res);
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError(err instanceof Error ? err.message : t.loadError);
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => controller.abort();
  }, [selectedClass, assignmentId, reloadTick, t.loadError]);

  const classOptions = useMemo(() => data?.available_classes ?? [], [data]);

  function formatScore(score: number | null): string {
    if (score === null || score === undefined || Number.isNaN(score)) {
      return t.notEvaluated;
    }
    return `${score.toFixed(1).replace(/\.0$/, "")} %`;
  }

  return (
    <section
      style={{
        marginBottom: "18px",
        padding: "16px",
        borderRadius: "12px",
        border: "1px solid var(--bordure)",
        background: "var(--fond-secondaire)",
      }}
      aria-label={t.title}
    >
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "flex-start",
          flexWrap: "wrap",
          gap: "12px",
          marginBottom: "12px",
        }}
      >
        <div>
          <h3
            style={{
              margin: "0 0 4px",
              fontSize: "15px",
              display: "inline-flex",
              alignItems: "center",
              gap: "8px",
              color: "var(--texte)",
            }}
          >
            <Grid3x3 size={16} style={{ color: "var(--bleu-clair)" }} />
            {t.title}
          </h3>
          <p
            style={{
              margin: 0,
              fontSize: "12px",
              color: "var(--texte-secondaire)",
              maxWidth: "680px",
            }}
          >
            {t.subtitle}
          </p>
        </div>

        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: "8px",
            flexWrap: "wrap",
          }}
        >
          <select
            value={selectedClass}
            onChange={(e) => setSelectedClass(e.target.value)}
            aria-label={t.allClasses}
            style={{
              padding: "7px 10px",
              borderRadius: "8px",
              border: "1px solid var(--bordure)",
              background: "var(--fond)",
              color: "var(--texte)",
              fontSize: "13px",
            }}
          >
            <option value="">{t.allClasses}</option>
            {classOptions.map((cls) => (
              <option key={cls.id} value={cls.code}>
                {cls.code} — {cls.name}
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => setReloadTick((tick) => tick + 1)}
            disabled={loading}
            style={{
              padding: "7px 10px",
              borderRadius: "8px",
              border: "1px solid var(--bordure)",
              background: "var(--fond)",
              color: "var(--texte)",
              fontSize: "13px",
              fontWeight: 600,
              cursor: loading ? "wait" : "pointer",
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
            }}
          >
            {loading ? (
              <Loader2 size={14} className="animate-spin" />
            ) : (
              <RefreshCw size={14} />
            )}
            {t.refresh}
          </button>
        </div>
      </div>

      {data && (
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            gap: "12px",
            alignItems: "center",
            justifyContent: "space-between",
            fontSize: "12px",
            color: "var(--texte-secondaire)",
            marginBottom: "12px",
          }}
        >
          <span>
            <strong style={{ color: "var(--texte)" }}>
              {data.total_students}
            </strong>{" "}
            {t.students} ·{" "}
            <strong style={{ color: "var(--texte)" }}>
              {data.total_submissions}
            </strong>{" "}
            {t.submissions} · {t.globalAverage} :{" "}
            <strong style={{ color: "var(--texte)" }}>
              {formatScore(data.overall_average_score)}
            </strong>
          </span>

          <div style={{ display: "flex", flexWrap: "wrap", gap: "10px" }}>
            <span style={{ color: "#4ade80" }}>● {t.mastered}</span>
            <span style={{ color: "#fbbf24" }}>● {t.developing}</span>
            <span style={{ color: "#f87171" }}>● {t.atRisk}</span>
            <span style={{ color: "var(--texte-secondaire)" }}>
              ○ {t.notEvaluated}
            </span>
          </div>
        </div>
      )}

      {error && (
        <p style={{ color: "#f87171", fontSize: "13px", margin: "8px 0" }}>
          {error}
        </p>
      )}

      {loading && !data && (
        <p
          style={{
            fontSize: "13px",
            color: "var(--texte-secondaire)",
            margin: "12px 0",
          }}
        >
          {t.loading}
        </p>
      )}

      {data && data.rows.length === 0 && (
        <div
          style={{
            padding: "16px",
            borderRadius: "10px",
            border: "1px dashed var(--bordure)",
            background: "var(--fond)",
            fontSize: "13px",
            color: "var(--texte-secondaire)",
          }}
        >
          <strong style={{ color: "var(--texte)", display: "block" }}>
            {t.emptyTitle}
          </strong>
          {t.emptyDesc}
        </div>
      )}

      {data && data.rows.length > 0 && (
        <div style={{ overflowX: "auto", marginBottom: "14px" }}>
          <table
            style={{
              width: "100%",
              borderCollapse: "separate",
              borderSpacing: "6px",
              fontSize: "12px",
            }}
          >
            <thead>
              <tr>
                <th
                  style={{
                    textAlign: "left",
                    padding: "6px 8px",
                    color: "var(--texte-secondaire)",
                    minWidth: "150px",
                  }}
                >
                  {t.studentCol}
                </th>
                <th
                  style={{
                    textAlign: "center",
                    padding: "6px 8px",
                    color: "var(--texte-secondaire)",
                    minWidth: "78px",
                  }}
                >
                  {t.averageCol}
                </th>
                {data.columns.map((col) => (
                  <th
                    key={col.skill_id}
                    title={col.description}
                    style={{
                      textAlign: "center",
                      padding: "6px 8px",
                      color: "var(--texte)",
                      minWidth: "110px",
                      fontWeight: 600,
                    }}
                  >
                    <div>{col.label}</div>
                    <div
                      style={{
                        fontSize: "11px",
                        fontWeight: 500,
                        color: "var(--texte-secondaire)",
                        marginTop: "2px",
                      }}
                    >
                      {col.average_score === null
                        ? t.notEvaluated
                        : formatScore(col.average_score)}
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rows.map((row) => (
                <tr key={row.student_key}>
                  <td
                    style={{
                      padding: "8px",
                      fontWeight: 600,
                      color: "var(--texte)",
                      background: "var(--fond)",
                      border: "1px solid var(--bordure)",
                      borderRadius: "8px",
                    }}
                  >
                    {row.student_name}
                  </td>
                  <td
                    style={{
                      padding: "8px",
                      textAlign: "center",
                      fontWeight: 700,
                      borderRadius: "8px",
                      background: "var(--fond)",
                      border: "1px solid var(--bordure)",
                      color:
                        row.average_score === null
                          ? "var(--texte-secondaire)"
                          : "var(--texte)",
                    }}
                  >
                    {formatScore(row.average_score)}
                  </td>
                  {data.columns.map((col) => {
                    const cell = row.skills[col.skill_id];
                    const isEvaluated =
                      cell !== undefined &&
                      cell.status !== "not_evaluated" &&
                      cell.score !== null;
                    const style = getCellStyle(
                      cell && isEvaluated ? cell.status : "not_evaluated"
                    );
                    const tooltip =
                      cell && isEvaluated
                        ? `${cell.status_label} — ${cell.evidence_summary}`
                        : t.notEvaluated;

                    return (
                      <td
                        key={col.skill_id}
                        title={tooltip}
                        style={{
                          padding: "8px 6px",
                          textAlign: "center",
                          borderRadius: "8px",
                          fontWeight: 600,
                          ...style,
                        }}
                      >
                        <div>
                          {cell && isEvaluated
                            ? formatScore(cell.score)
                            : t.notEvaluated}
                        </div>
                        {cell && isEvaluated && cell.total_count > 0 && (
                          <div style={{ fontSize: "10px", opacity: 0.85 }}>
                            {cell.passed_count}/{cell.total_count}
                          </div>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {data && data.rows.length > 0 && (
        <div
          style={{
            paddingTop: "12px",
            borderTop: "1px solid var(--bordure)",
          }}
        >
          <h4
            style={{
              margin: "0 0 10px",
              fontSize: "13px",
              display: "inline-flex",
              alignItems: "center",
              gap: "6px",
              color: "var(--texte)",
            }}
          >
            {data.remediation_plan.length > 0 ? (
              <AlertTriangle size={15} style={{ color: "#fbbf24" }} />
            ) : (
              <CheckCircle2 size={15} style={{ color: "#4ade80" }} />
            )}
            {t.remediationTitle}
          </h4>

          {data.remediation_plan.length === 0 ? (
            <p
              style={{
                margin: 0,
                fontSize: "12px",
                color: "var(--texte-secondaire)",
              }}
            >
              {t.remediationEmpty}
            </p>
          ) : (
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))",
                gap: "10px",
              }}
            >
              {data.remediation_plan.map((item) => {
                const isHigh = item.priority === "high";
                return (
                  <article
                    key={item.skill_id}
                    style={{
                      padding: "12px",
                      borderRadius: "10px",
                      border: `1px solid ${
                        isHigh
                          ? "rgba(248, 113, 113, 0.45)"
                          : "rgba(251, 191, 36, 0.45)"
                      }`,
                      background: "var(--fond)",
                      fontSize: "12px",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: "8px",
                        marginBottom: "6px",
                      }}
                    >
                      <strong style={{ color: "var(--texte)" }}>
                        {item.label}
                      </strong>
                      <span
                        style={{
                          padding: "2px 8px",
                          borderRadius: "999px",
                          fontSize: "11px",
                          fontWeight: 700,
                          color: isHigh ? "#f87171" : "#fbbf24",
                          background: isHigh
                            ? "rgba(239, 68, 68, 0.14)"
                            : "rgba(245, 158, 11, 0.14)",
                        }}
                      >
                        {isHigh ? t.priorityHigh : t.priorityMedium}
                      </span>
                    </div>

                    <p
                      style={{
                        margin: "0 0 6px",
                        color: "var(--texte-secondaire)",
                      }}
                    >
                      {item.diagnosis}
                    </p>

                    {item.at_risk_students.length > 0 && (
                      <p style={{ margin: "0 0 4px", color: "#f87171" }}>
                        <strong>{t.toWorkOn} :</strong>{" "}
                        {item.at_risk_students.join(", ")}
                      </p>
                    )}
                    {item.developing_students.length > 0 && (
                      <p style={{ margin: "0 0 6px", color: "#fbbf24" }}>
                        <strong>{t.fragile} :</strong>{" "}
                        {item.developing_students.join(", ")}
                      </p>
                    )}

                    <ul
                      style={{
                        margin: "6px 0 0",
                        paddingLeft: "18px",
                        color: "var(--texte)",
                        lineHeight: 1.5,
                      }}
                    >
                      {item.recommended_actions.map((action, idx) => (
                        <li key={idx}>{action}</li>
                      ))}
                    </ul>
                  </article>
                );
              })}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
