import { useCallback, useEffect, useState, type FormEvent } from "react";

import { ApiError, approveCandidate, listCandidates, rejectCandidate } from "../api/client";
import type { Candidate } from "../api/types";

const TOKEN_KEY = "analista-datos-ia:admin-token";

/** Revisión de ejemplos candidatos: aprobar (con corrección opcional) o rechazar. */
export function AdminPage() {
  const [token, setToken] = useState(() => sessionStorage.getItem(TOKEN_KEY) ?? "");
  const [draftToken, setDraftToken] = useState("");
  const [candidates, setCandidates] = useState<Candidate[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async (value: string) => {
    setError(null);
    try {
      setCandidates(await listCandidates(value));
      sessionStorage.setItem(TOKEN_KEY, value);
    } catch (e) {
      setCandidates(null);
      setError(e instanceof ApiError ? e.message : "No se pudo conectar con el servidor.");
      if (e instanceof ApiError && e.status === 401) {
        sessionStorage.removeItem(TOKEN_KEY);
        setToken("");
      }
    }
  }, []);

  useEffect(() => {
    if (token) void load(token);
  }, [token, load]);

  const login = (event: FormEvent) => {
    event.preventDefault();
    setToken(draftToken.trim());
  };

  const remove = (id: string) => setCandidates((list) => list?.filter((c) => c.id !== id) ?? null);

  return (
    <div className="admin">
      <header className="admin-header">
        <div>
          <h1>Revisión de ejemplos</h1>
          <p className="muted">
            Las respuestas valoradas por los usuarios llegan aquí. Al aprobarlas, el SQL se valida, se ejecuta y se
            añade al RAG como ejemplo: el agente lo usará en preguntas parecidas.
          </p>
        </div>
        <a href="/">← Volver al chat</a>
      </header>

      {!token ? (
        <form className="admin-login" onSubmit={login}>
          <input
            type="password"
            value={draftToken}
            onChange={(e) => setDraftToken(e.target.value)}
            placeholder="ADMIN_TOKEN"
            aria-label="Token de administración"
          />
          <button type="submit" disabled={!draftToken.trim()}>
            Entrar
          </button>
        </form>
      ) : (
        <p className="muted small">
          {candidates ? `${candidates.length} pendientes` : "Cargando…"} ·{" "}
          <button type="button" className="link" onClick={() => void load(token)}>
            Actualizar
          </button>
        </p>
      )}
      {error && <p className="error">⚠ {error}</p>}

      {candidates?.length === 0 && <p className="muted">No hay ejemplos pendientes de revisión.</p>}
      {candidates?.map((candidate) => (
        <CandidateCard key={candidate.id} candidate={candidate} token={token} onDone={remove} />
      ))}
    </div>
  );
}

interface CardProps {
  candidate: Candidate;
  token: string;
  onDone: (id: string) => void;
}

export function CandidateCard({ candidate, token, onDone }: CardProps) {
  const [question, setQuestion] = useState(candidate.question);
  const [sql, setSql] = useState(candidate.sql ?? "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const act = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      onDone(candidate.id);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "No se pudo conectar con el servidor.");
    } finally {
      setBusy(false);
    }
  };

  const approve = () =>
    act(() =>
      approveCandidate(token, candidate.id, {
        question: question !== candidate.question ? question : undefined,
        sql: sql !== (candidate.sql ?? "") ? sql : undefined,
      }),
    );

  const negative = candidate.source === "thumbs_down";
  return (
    <article className={`candidate ${negative ? "negative" : "positive"}`}>
      <p className="candidate-source small">
        {negative ? "👎 Marcada como incorrecta: corrige el SQL antes de aprobar" : "👍 Marcada como correcta"}
      </p>
      {candidate.comment && <p className="candidate-comment">«{candidate.comment}»</p>}
      <label>
        Pregunta
        <input value={question} onChange={(e) => setQuestion(e.target.value)} />
      </label>
      {candidate.answer && <p className="muted small">Respuesta del agente: {candidate.answer}</p>}
      <label>
        SQL
        <textarea value={sql} onChange={(e) => setSql(e.target.value)} rows={Math.min(14, sql.split("\n").length + 1)} spellCheck={false} />
      </label>
      {error && <p className="error small">⚠ {error}</p>}
      <div className="candidate-actions">
        <button type="button" onClick={approve} disabled={busy || !sql.trim() || question.trim().length < 3}>
          {negative ? "Aprobar con esta corrección" : "Aprobar"}
        </button>
        <button type="button" className="secondary" onClick={() => act(() => rejectCandidate(token, candidate.id))} disabled={busy}>
          Rechazar
        </button>
      </div>
    </article>
  );
}
