import type { Turn } from "../lib/turns";
import { currentActivity } from "../lib/turns";
import { renderMarkdown } from "../lib/markdown";
import { ChartView } from "./ChartView";
import { ClarificationCard } from "./ClarificationCard";
import { Details } from "./Details";
import { FeedbackBar } from "./FeedbackBar";
import { ResultTable } from "./ResultTable";

interface Props {
  turn: Turn;
  isLast: boolean;
  onClarify: (answer: string) => void;
  onFeedback: (turnId: string, rating: 1 | -1) => void;
}

export function TurnView({ turn, isLast, onClarify, onFeedback }: Props) {
  const running = turn.status === "running";
  const showResult = turn.result && turn.status !== "failed";

  return (
    <article className="turn">
      <div className="question">
        <p>{turn.question}</p>
      </div>

      <div className={`answer-card status-${turn.status}`}>
        {turn.rewritten && (
          <p className="rewritten" title="Pregunta de seguimiento interpretada con el contexto">
            ↳ {turn.rewritten}
          </p>
        )}

        {turn.clarification && (
          <ClarificationCard
            clarification={turn.clarification}
            answer={turn.clarificationAnswer}
            active={isLast && turn.status === "needs_clarification"}
            onAnswer={onClarify}
          />
        )}

        {running && !turn.answer && (
          <p className="activity" aria-live="polite">
            <span className="spinner" aria-hidden="true" />
            {currentActivity(turn)}…
            {turn.retries.length > 0 && <span className="badge warn">corrigiendo</span>}
          </p>
        )}

        {turn.answer && (
          <p className="answer-text" aria-live="polite">
            {renderMarkdown(turn.answer)}
            {running && <span className="cursor" aria-hidden="true" />}
          </p>
        )}

        {turn.status === "error" && <p className="error">⚠ {turn.error}</p>}

        {turn.chart && <ChartView chart={turn.chart} />}
        {showResult && turn.result && !(turn.chart?.kind === "kpi") && <ResultTable result={turn.result} />}

        <Details turn={turn} />

        {turn.done?.message_id && (turn.status === "answered" || turn.status === "failed") && (
          <FeedbackBar
            messageId={turn.done.message_id}
            given={turn.feedback}
            onGiven={(rating) => onFeedback(turn.id, rating)}
          />
        )}
      </div>
    </article>
  );
}
