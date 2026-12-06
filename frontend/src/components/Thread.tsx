import type { Message } from '../types';
import AnswerCard from './AnswerCard';
import DiagnosisCard from './DiagnosisCard';
import Trace from './Trace';
import Performance from './Performance';
import InvestigationProgress from './InvestigationProgress';

interface Props {
  messages: Message[];
  onAsk: (q: string) => void;
  conversationId: string;
}

export default function Thread({ messages, onAsk, conversationId }: Props) {
  return (
    <div className="thread" aria-live="polite">
      {messages.map((m) => {
        if (m.role === 'user') {
          return (
            <div key={m.id} className="msg user">
              {m.incident && (
                <div className="msg-incident">
                  <span className={`sev ${m.incident.severity.toLowerCase()}`}>{m.incident.severity}</span>
                  <span className="muted small">{m.incident.id} · {m.incident.title}</span>
                </div>
              )}
              <p>{m.text}</p>
            </div>
          );
        }
        if (m.status === 'loading') {
          return (
            <InvestigationProgress key={m.id} events={m.progress ?? []} />
          );
        }
        if (m.status === 'error') {
          return (
            <div key={m.id} className="card error-card">
              <p className="strong">Copilot couldn't answer that.</p>
              <p className="muted small">{m.error}</p>
              <button className="btn ghost" onClick={() => onAsk(m.question)}>Try again</button>
            </div>
          );
        }
        const r = m.response;
        return (
          <div key={m.id} className="msg assistant">
            {r.synthesis && (
              <div className="answer-provenance">
                <span className="pill">
                  {r.synthesis.source === 'llm' ? 'AI answer' : r.synthesis.source === 'evidence_fallback' ? 'Evidence fallback' : 'Evidence list'}
                </span>
                <span className={r.accuracy_recorded ? 'muted small' : 'error-text small'}>
                  {r.accuracy_recorded ? 'Saved to Accuracy results' : 'Could not be saved to Accuracy results'}
                </span>
                {r.synthesis.warning && <p className="muted small" role="status">{r.synthesis.warning}</p>}
              </div>
            )}
            {r.errors?.length > 0 && (
              <section className="card error-card" aria-label="Investigation issues">
                <p className="strong">{r.pipeline_status === 'failed' ? 'The investigation could not finish.' : 'Some parts of the investigation need attention.'}</p>
                <ul>
                  {r.errors.map((error, index) => (
                    <li key={`${error.code}-${error.agent ?? 'orchestrator'}-${index}`}>
                      <p><code>{error.code}</code>{error.http_status ? ` (HTTP ${error.http_status})` : ''}: {error.message}</p>
                      <p className="muted small">{error.resolution}</p>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {r.kind === 'diagnosis' ? (
              <DiagnosisCard response={r} conversationId={conversationId} />
            ) : (
              <AnswerCard response={r} onAsk={onAsk} conversationId={conversationId} />
            )}
            {/* Details for anyone who wants them, closed by default, below the answer. */}
            <Performance response={r} />
            {r.analysis && (
              <details className="more-info">
                <summary>
                  <span className="more-info-title">Question analysis</span>
                  <span className="more-info-meta">{r.analysis.fast_path ? 'Fast path, no planning call' : r.analysis.source === 'llm' ? 'Planned by Azure AI' : r.analysis.source === 'keyword_fallback' ? 'Keyword fallback' : 'Keyword routing'}</span>
                </summary>
                <div className="more-info-body">
                  <p>{r.analysis.summary}</p>
                  <p className="muted small">{r.analysis.reason}</p>
                  {r.analysis.warning && <p className="warning-text" role="status">{r.analysis.warning}</p>}
                  <ol className="assignment-list">
                    {r.analysis.assignments?.slice().sort((a, b) => a.stage - b.stage).map((assignment) => (
                      <li key={assignment.agent}>
                        <p><span className={`agent-chip ${assignment.agent}`}>{assignment.agent}</span> <span className="muted small">Stage {assignment.stage}</span></p>
                        <p>{assignment.question}</p>
                        <p className="muted small">{assignment.task}</p>
                      </li>
                    ))}
                  </ol>
                </div>
              </details>
            )}
            <Trace trace={r.trace} agents={r.agents_used} performance={r.performance} />
          </div>
        );
      })}
    </div>
  );
}
