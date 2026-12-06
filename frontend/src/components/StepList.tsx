import { useId, useState } from 'react';
import { api } from '../api';
import type { Evidence, Step } from '../types';
import ValueChanges from './ValueChanges';

const RISK: Record<Step['risk'], string> = {
  low: 'Low risk',
  medium: 'Medium risk',
  high: 'High risk',
  other_team: 'Other team',
};

// Plain-language phase headings; each fix in a phase is still called "Fix N".
const GROUP: Record<Step['kind'], { title: string; description: string }> = {
  verify: { title: 'Check the cause', description: 'Confirm what is happening before changing anything.' },
  mitigation: { title: 'Stop the impact', description: 'Quick changes that reduce the impact right away.' },
  fix: { title: 'Fix the cause', description: 'Changes that remove the underlying problem.' },
  escalate: { title: 'Bring in the owning team', description: 'Hand over to the team that owns this component.' },
};

type Outcome = 'worked' | 'failed' | undefined;

interface Props {
  steps: Step[];
  question: string;
  conversationId: string;
  evidence: Evidence[];
  onSource: (ref: string) => void;
}

const motion = (): ScrollBehavior => (window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth');

export default function StepList({ steps, question, conversationId, evidence, onSource }: Props) {
  const planId = useId();
  const [open, setOpen] = useState<Set<number>>(() => new Set([0]));   // each fix opens and closes on its own
  const [outcomes, setOutcomes] = useState<Outcome[]>([]);
  const [copied, setCopied] = useState<number | null>(null);
  const [copyError, setCopyError] = useState<number | null>(null);
  const [saveFailed, setSaveFailed] = useState(false);
  const tried = outcomes.filter(Boolean).length;
  // A check that worked only confirms the cause, so it leads to the next fix instead of closing the plan.
  const resolvedBy = outcomes.findIndex((outcome, i) => outcome === 'worked' && steps[i].kind !== 'verify');
  const allTried = steps.every((_, i) => outcomes[i]);
  const worked = steps.map((_, i) => i).filter((i) => outcomes[i] === 'worked');
  const workedNames = worked.length === 1 ? `Fix ${worked[0] + 1}`
    : `Fixes ${worked.slice(0, -1).map((i) => i + 1).join(', ')} and ${worked[worked.length - 1] + 1}`;
  const allOpen = open.size === steps.length;

  // Keep the recommended sequence and original feedback indices, including when a kind recurs.
  const groups: { kind: Step['kind']; actions: { step: Step; index: number }[] }[] = [];
  steps.forEach((step, index) => {
    if (groups[groups.length - 1]?.kind !== step.kind) groups.push({ kind: step.kind, actions: [] });
    groups[groups.length - 1].actions.push({ step, index });
  });

  const toggle = (index: number) => setOpen((current) => {
    const next = new Set(current);
    if (next.has(index)) next.delete(index); else next.add(index);
    return next;
  });
  const reveal = (id: string) => requestAnimationFrame(() =>
    document.getElementById(id)?.scrollIntoView({ behavior: motion(), block: 'nearest' }));

  const answer = (index: number, worked: boolean) => {
    setSaveFailed(false);
    api.feedback(question, index, worked, conversationId).catch(() => setSaveFailed(true));
    const next = [...outcomes];
    next[index] = worked ? 'worked' : 'failed';
    setOutcomes(next);
    if (worked && steps[index].kind !== 'verify') {   // resolved: close every fix and show the summary
      setOpen(new Set());
      reveal(`${planId}-status`);
      return;
    }
    // Close this fix and open the next one that has not been tried.
    const after = steps.findIndex((_, i) => i > index && !next[i]);
    const target = after >= 0 ? after : steps.findIndex((_, i) => !next[i]);
    setOpen((current) => {
      const updated = new Set(current);
      updated.delete(index);
      if (target >= 0) updated.add(target);
      return updated;
    });
    reveal(target >= 0 ? `${planId}-action-${target}` : `${planId}-status`);
  };

  const undo = (index: number) => {
    const next = [...outcomes];
    next[index] = undefined;
    setOutcomes(next);
    setOpen((current) => new Set(current).add(index));
    reveal(`${planId}-action-${index}`);
  };

  const copy = async (index: number, command: string) => {
    setCopied(null);
    setCopyError(null);
    try {
      await navigator.clipboard.writeText(command);
      setCopied(index);
    } catch {
      setCopyError(index);
    }
  };

  return (
    <section className="card solutions-plan" aria-labelledby={`${planId}-title`}>
      <header className="card-head">
        <div>
          <p className="eyebrow">Action plan</p>
          <h2 id={`${planId}-title`}>Suggested fixes</h2>
        </div>
        <div className="card-head-side">
          <span className="muted small">{steps.length} {steps.length === 1 ? 'fix' : 'fixes'}{tried ? ` · ${tried} tried` : ''}</span>
          {steps.length > 1 && <button type="button" className="link small"
            onClick={() => setOpen(allOpen ? new Set() : new Set(steps.map((_, i) => i)))}>{allOpen ? 'Collapse all' : 'Expand all'}</button>}
        </div>
      </header>
      <p className="solutions-intro">Try the fixes in the order shown. Each one explains why it should help, what to change or run, and what to check afterward. Mark whether it worked, and the next fix opens.</p>

      <div id={`${planId}-status`} role="status" className="solutions-status">
        {resolvedBy >= 0 && <div className="resolved-note">
          <p><b>Fix {resolvedBy + 1} worked.</b> Check that the original problem is gone. You can still open the other fixes if you need them.</p>
          <button type="button" className="link small" onClick={() => undo(resolvedBy)}>Undo</button>
        </div>}
        {resolvedBy < 0 && allTried && worked.length > 0 && <div className="resolved-note">
          <p><b>{workedNames} worked.</b> {worked.length === 1 ? 'It was a check' : 'They were checks'}, so {worked.length === 1 ? 'it confirms' : 'they confirm'} what is happening but {worked.length === 1 ? "doesn't" : "don't"} change anything. Make the change {worked.length === 1 ? 'it points' : 'they point'} to, then check that the original problem is gone.</p>
        </div>}
        {resolvedBy < 0 && allTried && worked.length === 0 && <div className="resolved-note warn">
          <p><b>None of these fixes solved it.</b> Use the sources below to keep investigating, or bring in the team that owns the component.</p>
        </div>}
        {saveFailed && <p className="muted small">Your answer is shown here, but it could not be saved to the server.</p>}
      </div>

      <div className="solution-groups">
        {groups.map((group) => (
          <section className="solution-group" key={group.actions[0].index} aria-labelledby={`${planId}-group-${group.actions[0].index}`}>
            <div className="solution-group-heading">
              <h3 id={`${planId}-group-${group.actions[0].index}`}>{GROUP[group.kind].title}</h3>
              <p>{GROUP[group.kind].description}</p>
            </div>
            <ol className="solution-actions" role="list" start={group.actions[0].index + 1}>
              {group.actions.map(({ step, index }) => {
                const outcome = outcomes[index];
                const isOpen = open.has(index);
                const bodyId = `${planId}-body-${index}`;
                const sources = evidence.filter((item, sourceIndex) => step.evidence_refs.includes(item.ref)
                  && evidence.findIndex((source) => source.ref === item.ref) === sourceIndex);
                const hasNext = steps.some((_, i) => i !== index && !outcomes[i]);
                return (
                  <li id={`${planId}-action-${index}`} key={index} value={index + 1}
                    className={`solution-action${isOpen ? ' open' : ''}${outcome ? ` ${outcome}` : ''}`}>
                    <h4 className="solution-action-h">
                      <button type="button" className="solution-toggle" aria-expanded={isOpen} aria-controls={bodyId} onClick={() => toggle(index)}>
                        <span className="solution-number" aria-hidden="true">{outcome === 'worked' ? '✓' : index + 1}</span>
                        <span className="solution-action-title">
                          <span className="solution-state">Fix {index + 1}{outcome === 'worked' ? ' · Worked' : outcome === 'failed' ? " · Didn't work" : ''}</span>
                          <span className="solution-title-text">{step.title}</span>
                        </span>
                        <span className={`risk ${step.risk}`}>{RISK[step.risk]}</span>
                        <span className="chevron" aria-hidden="true" />
                      </button>
                    </h4>
                    {isOpen && <div className="solution-action-body" id={bodyId}>
                      {!!step.changes?.length && <ValueChanges changes={step.changes} evidence={evidence} onSource={onSource} />}
                      <div className="solution-reason"><span className="solution-label">Why this helps</span><p>{step.why}</p></div>
                      {step.command && (
                        <div className="solution-change">
                          <div className="solution-change-heading">
                            <span className="solution-label">Change or command</span>
                            <button type="button" className="solution-copy" onClick={() => void copy(index, step.command!)}
                              aria-label={`Copy command for fix ${index + 1}`}>{copied === index ? '✓ Copied' : 'Copy'}</button>
                          </div>
                          <pre className="command" tabIndex={0} aria-label={`Command for fix ${index + 1}`}><code>{step.command}</code></pre>
                          <span className="sr-only" role="status">{copied === index ? `Command for fix ${index + 1} copied.` : ''}</span>
                          {copyError === index && <p className="small" role="status">Copy unavailable. Select the command above and copy it manually.</p>}
                        </div>
                      )}
                      {step.expect && <div className="solution-expect"><span className="solution-label">What to check afterward</span><p>{step.expect}</p></div>}
                      {sources.length > 0 && (
                        <div className="solution-sources"><span>Based on</span>
                          {sources.map((source) => <button type="button" key={source.ref} title={source.summary}
                            onClick={() => onSource(source.ref)}>Source {evidence.indexOf(source) + 1}</button>)}
                        </div>
                      )}
                      <div className="solution-feedback">
                        {outcome ? <>
                          <span>You marked this as <b>{outcome === 'worked' ? 'worked' : "didn't work"}</b>.</span>
                          <div><button type="button" onClick={() => undo(index)}>Change answer</button></div>
                        </> : <>
                          <span>Did this fix work?</span>
                          <div>
                            <button type="button" className="solution-worked" onClick={() => answer(index, true)}>✓ Yes, it worked</button>
                            <button type="button" onClick={() => answer(index, false)}>{hasNext ? 'No, try the next fix' : 'No'}</button>
                          </div>
                        </>}
                      </div>
                    </div>}
                  </li>
                );
              })}
            </ol>
          </section>
        ))}
      </div>
      <p className="solutions-footnote">Suggested from the investigation evidence. A change or command is shown only when a source supports it.</p>
    </section>
  );
}
