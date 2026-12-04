import { useEffect, useMemo, useRef, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { api } from '../api';
import type { AccuracyResult, AccuracyReview, CopilotResponse, Message } from '../types';
import Thread from './Thread';

// Past investigations, shown like a chat history: a list of the questions on the left and the full
// result of the chosen one on the right. On a phone the result opens as its own page. The chosen
// result is kept in the address (#/results/<request id>), so Back returns to the list and a link or
// refresh reopens the same result.

type Filter = 'all' | 'review' | 'reviewed' | 'problems';

const FILTERS: { id: Filter; label: string; test: (row: AccuracyResult) => boolean }[] = [
  { id: 'all', label: 'All', test: () => true },
  { id: 'review', label: 'Needs review', test: (row) => row.correct === 'Not reviewed' },
  { id: 'reviewed', label: 'Reviewed', test: (row) => row.correct !== 'Not reviewed' },
  { id: 'problems', label: 'Failed or partial', test: (row) => row.response.pipeline_status !== 'ok' },
];

const RUN_STATUS: Record<CopilotResponse['pipeline_status'], { label: string; tone: string }> = {
  ok: { label: 'Completed', tone: 'good' },
  partial: { label: 'Partial', tone: 'warn' },
  failed: { label: 'Failed', tone: 'bad' },
  no_evidence: { label: 'No evidence', tone: 'neutral' },
};

const REVIEW_STATUS: Record<AccuracyReview['correct'], { label: string; tone: string }> = {
  'Not reviewed': { label: 'Needs review', tone: 'todo' },
  Yes: { label: 'Correct', tone: 'good' },
  Partly: { label: 'Partly correct', tone: 'warn' },
  No: { label: 'Incorrect', tone: 'bad' },
};

export const resultsHash = (id?: string) => (id ? `#/results/${encodeURIComponent(id)}` : '#/results');
const idFromHash = () => {
  const match = window.location.hash.match(/^#\/results\/(.+)$/);
  return match ? decodeURIComponent(match[1]) : null;
};
const seconds = (ms: number) => `${(ms / 1000).toFixed(1)} s`;
const question = (row: AccuracyResult) => row.response.question || row.bug;
const motion = (): ScrollBehavior => (window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth');

function dayLabel(iso: string): string {
  const day = new Date(iso);
  const today = new Date();
  const yesterday = new Date(); yesterday.setDate(today.getDate() - 1);
  if (day.toDateString() === today.toDateString()) return 'Today';
  if (day.toDateString() === yesterday.toDateString()) return 'Yesterday';
  return day.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' });
}

function Badge({ tone, children }: { tone: string; children: string }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

interface Props {
  onAsk: (question: string) => void;
}

export default function AccuracyResults({ onAsk }: Props) {
  const [rows, setRows] = useState<AccuracyResult[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(idFromHash);
  const [review, setReview] = useState<AccuracyReview | null>(null);
  const [filter, setFilter] = useState<Filter>('all');
  const [search, setSearch] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const detailRef = useRef<HTMLElement>(null);
  const titleRef = useRef<HTMLHeadingElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  // Briefly highlight the opened result so it is clear what just appeared.
  const pulse = () => {
    const el = detailRef.current;
    if (!el) return;
    el.classList.remove('flash');
    void el.offsetWidth;   // restart the animation
    el.classList.add('flash');
  };

  const load = () => {
    setLoading(true); setError('');
    api.accuracy().then(setRows).catch((e) => setError(e.message)).finally(() => setLoading(false));
  };
  useEffect(load, []);

  // Back and Forward move between the list and opened results.
  useEffect(() => {
    const sync = () => setSelectedId(idFromHash());
    window.addEventListener('popstate', sync);
    return () => window.removeEventListener('popstate', sync);
  }, []);

  const selected = rows.find((row) => row.request_id === selectedId) ?? null;

  useEffect(() => {
    if (!selected) { setReview(null); return; }
    setNotice('');
    setReview({ bug: selected.bug, expected_cause: selected.expected_cause, correct: selected.correct,
      fix_worked: selected.fix_worked, notes: selected.notes });
  }, [selected?.request_id]);

  // Show the opened result: bring its top into view, move focus to its title, and highlight it briefly.
  useEffect(() => {
    if (!selected || !detailRef.current) return;
    const top = detailRef.current.getBoundingClientRect().top;
    const offScreen = top < 0 || top > window.innerHeight * 0.4;
    if (offScreen || window.matchMedia('(max-width: 899px)').matches) {
      detailRef.current.scrollIntoView({ behavior: motion(), block: 'start' });
    }
    titleRef.current?.focus({ preventScroll: true });
    pulse();
    listRef.current?.querySelector('[aria-current="true"]')?.scrollIntoView({ block: 'nearest' });
  }, [selected?.request_id]);

  const counts = useMemo(() => Object.fromEntries(FILTERS.map((f) => [f.id, rows.filter(f.test).length])), [rows]);
  const visible = useMemo(() => {
    const words = search.trim().toLowerCase();
    const test = FILTERS.find((f) => f.id === filter)!.test;
    return rows.filter((row) => test(row) && (!words || `${question(row)} ${row.bug} ${row.response.answer}`.toLowerCase().includes(words)));
  }, [rows, filter, search]);
  const groups = useMemo(() => {
    const out: { day: string; rows: AccuracyResult[] }[] = [];
    for (const row of visible) {
      const day = dayLabel(row.created_at);
      if (out[out.length - 1]?.day === day) out[out.length - 1].rows.push(row);
      else out.push({ day, rows: [row] });
    }
    return out;
  }, [visible]);

  const open = (row: AccuracyResult) => {
    if (row.request_id === selectedId) {   // already open: show it again
      detailRef.current?.scrollIntoView({ behavior: motion(), block: 'start' });
      pulse();
      return;
    }
    window.history.pushState(null, '', resultsHash(row.request_id));
    setSelectedId(row.request_id);
  };
  const close = () => {
    const id = selectedId;
    window.history.pushState(null, '', resultsHash());
    setSelectedId(null);
    requestAnimationFrame(() => document.getElementById(`history-${id}`)?.scrollIntoView({ block: 'center' }));
  };

  const position = visible.findIndex((row) => row.request_id === selectedId);
  const newer = position > 0 ? visible[position - 1] : null;
  const older = position >= 0 && position < visible.length - 1 ? visible[position + 1] : null;
  const onListKey = (event: KeyboardEvent) => {
    const next = event.key === 'ArrowDown' ? (position < 0 ? visible[0] : older) : event.key === 'ArrowUp' ? newer : null;
    if (!next) return;
    event.preventDefault();
    open(next);
    requestAnimationFrame(() => document.getElementById(`history-${next.request_id}`)?.focus());
  };

  const save = async () => {
    if (!selected || !review) return;
    setBusy(true); setError(''); setNotice('');
    try {
      const updated = await api.reviewAccuracy(selected.request_id, review);
      setRows((current) => current.map((row) => row.request_id === updated.request_id ? updated : row));
      setNotice('Review saved. The CSV export includes your changes.');
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(false); }
  };

  const messages: Message[] = selected
    ? [{ id: `result-${selected.request_id}`, role: 'assistant', status: 'done', response: { ...selected.response, accuracy_recorded: true } }]
    : [];

  return <section className="accuracy-workbench">
    <div className="workbench-heading"><div><h1>Accuracy results</h1><p className="muted">Every question you ask is saved here. Open one to see its full result, then record whether it was right.</p></div>
      <a className="btn dark export-link" href={api.accuracyExportUrl}>Download CSV</a>
    </div>
    <p className="source-notice">Local results log. Export these rows to the shared accuracy sheet when it is ready. Historical command-line runs remain in results/accuracy_results.csv.</p>
    {error && <p className="error-text" role="alert">{error}</p>}
    {loading && !rows.length && <p role="status">Loading saved investigations...</p>}
    {!loading && !rows.length && !error && <div className="card"><h2>No investigations yet</h2><p>Open Investigate, ask a question, and come back here to see and review the saved result.</p></div>}

    {rows.length > 0 && <div className={`history-layout${selected ? ' has-selection' : ''}`}>
      <aside className="history-list" aria-label="Past questions">
        <div className="history-tools">
          <input type="search" className="history-search" placeholder="Search questions and answers" aria-label="Search questions and answers"
            value={search} onChange={(e) => setSearch(e.target.value)} />
          <button className="btn ghost icon" onClick={load} disabled={loading} aria-label="Refresh" title="Refresh">{loading ? '…' : '↻'}</button>
        </div>
        <div className="history-filters" role="group" aria-label="Show">
          {FILTERS.map((f) => <button key={f.id} aria-pressed={filter === f.id} onClick={() => setFilter(f.id)}>{f.label} <span>{counts[f.id]}</span></button>)}
        </div>
        <div className="history-scroll" ref={listRef} onKeyDown={onListKey}>
          {!visible.length && <p className="muted small history-empty">No questions match.</p>}
          {groups.map((group) => <div key={group.day}>
            <h3 className="history-day">{group.day}</h3>
            <ul>{group.rows.map((row) => {
              const run = RUN_STATUS[row.response.pipeline_status] ?? RUN_STATUS.failed;
              const verdict = REVIEW_STATUS[row.correct];
              return <li key={row.request_id}>
                <button id={`history-${row.request_id}`} className="history-item" aria-current={row.request_id === selectedId}
                  onClick={() => open(row)}>
                  <span className="history-q">{question(row)}</span>
                  <span className="history-meta">
                    <time dateTime={row.created_at}>{new Date(row.created_at).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}</time>
                    {row.response.performance && <span>{seconds(row.response.performance.total_ms)}</span>}
                    <Badge tone={run.tone}>{run.label}</Badge>
                    <Badge tone={verdict.tone}>{verdict.label}</Badge>
                  </span>
                </button>
              </li>;
            })}</ul>
          </div>)}
        </div>
        <p className="muted small history-foot">The {rows.length} most recent questions. Download CSV has every saved investigation.</p>
      </aside>

      <section className="history-detail" ref={detailRef} aria-label="Selected result">
        {!selected ? <div className="history-placeholder">
          <p className="strong">Choose a question</p>
          <p className="muted small">Its full answer, evidence, timings and review form open here.</p>
        </div> : <div className="history-result">
          <div className="detail-bar">
            <button className="link back" onClick={close}>← All questions</button>
            <span className="spacer" />
            <button className="btn ghost small-btn" disabled={!newer} onClick={() => newer && open(newer)} aria-label="Newer question">↑ Newer</button>
            <button className="btn ghost small-btn" disabled={!older} onClick={() => older && open(older)} aria-label="Older question">↓ Older</button>
          </div>
          <header className="detail-head">
            <p className="muted small">{new Date(selected.created_at).toLocaleString()} · {selected.run_type}
              {selected.response.performance ? ` · ${seconds(selected.response.performance.total_ms)}` : ''}</p>
            <h2 ref={titleRef} tabIndex={-1}>{question(selected)}</h2>
            {selected.bug !== question(selected) && <p className="muted small">Case: {selected.bug}</p>}
            <div className="detail-actions">
              <Badge tone={(RUN_STATUS[selected.response.pipeline_status] ?? RUN_STATUS.failed).tone}>{(RUN_STATUS[selected.response.pipeline_status] ?? RUN_STATUS.failed).label}</Badge>
              <Badge tone={REVIEW_STATUS[selected.correct].tone}>{REVIEW_STATUS[selected.correct].label}</Badge>
              <span className="spacer" />
              <a className="btn ghost small-btn" href={`#review-${selected.request_id}`} onClick={(e) => {
                e.preventDefault(); document.getElementById(`review-${selected.request_id}`)?.scrollIntoView({ behavior: motion(), block: 'start' });
              }}>Review ↓</a>
              <button className="btn ghost small-btn" onClick={() => onAsk(question(selected))}>Ask again</button>
            </div>
          </header>

          <Thread messages={messages} onAsk={onAsk} conversationId={selected.request_id} answerFirst />

          {review && <section className="card review-card" id={`review-${selected.request_id}`} aria-label="Review this result">
            <h2>Review this result</h2><p className="muted small">Request {selected.request_id}</p>
            <form onSubmit={(event) => { event.preventDefault(); void save(); }}>
              <label>Bug or case name<input required maxLength={300} value={review.bug} onChange={(e) => setReview({...review, bug: e.target.value})} /></label>
              <label>Expected cause<textarea aria-label="Expected cause" required maxLength={2000} value={review.expected_cause} onChange={(e) => setReview({...review, expected_cause: e.target.value})} /></label>
              <div className="review-outcomes"><label>Correct?<select value={review.correct} onChange={(e) => setReview({...review, correct: e.target.value as AccuracyReview['correct']})}>{['Not reviewed', 'Yes', 'No', 'Partly'].map((value) => <option key={value}>{value}</option>)}</select></label>
                <label>Fix worked?<select value={review.fix_worked} onChange={(e) => setReview({...review, fix_worked: e.target.value as AccuracyReview['fix_worked']})}>{['Not tested', 'Yes', 'No'].map((value) => <option key={value}>{value}</option>)}</select></label></div>
              <label>Verification notes<textarea aria-label="Verification notes" maxLength={2000} placeholder="What evidence supports your review? What happened after the fix?" value={review.notes} onChange={(e) => setReview({...review, notes: e.target.value})} /></label>
              <p className="muted small">Mark a fix successful only after applying it and repeating the original scenario.</p>
              <button className="btn primary" disabled={busy}>{busy ? 'Saving...' : 'Save review'}</button>
              {notice && <p className="saved-note" role="status">{notice}</p>}
            </form>
          </section>}
        </div>}
      </section>
    </div>}
  </section>;
}
