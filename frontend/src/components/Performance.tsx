import { duration, stepLabel } from '../duration';
import type { CopilotResponse } from '../types';
import RoutingFlow from './RoutingFlow';

export default function Performance({ response }: { response: CopilotResponse }) {
  const report = response.performance;
  if (!report) return null;
  const maximum = Math.max(...report.steps.map((step) => step.latency_ms), 0.001);
  return (
    <details className="more-info performance">
      <summary>
        <span className="more-info-title">Timing and routing</span>
        <span className="more-info-meta">{duration(report.total_ms)} · slowest step: {stepLabel(report.slowest_step)}</span>
      </summary>
      <div className="more-info-body">
        <dl className="performance-head">
          <div><dt>Agents used</dt>
            <dd className="agent-chips">{response.agents_used.map((agent) => <span key={agent} className={`agent-chip ${agent}`}>{agent}</span>)}</dd>
          </div>
          <div><dt>Total time</dt><dd className="elapsed">{duration(report.total_ms)}</dd></div>
          <div><dt>Slowest step</dt><dd className="elapsed">{stepLabel(report.slowest_step)}</dd></div>
        </dl>
        {response.analysis?.reason && <p className="muted small">{response.analysis.reason}</p>}
        <RoutingFlow response={response} />
        <div className="timing-bars">
          {report.steps.map((step) => <div className="timing-row" key={step.name}>
            <span>{stepLabel(step.name)}{step.parallel && <small className="muted"> (parallel)</small>}</span>
            <div className="timing-track"><span className={step.name === report.slowest_step ? 'bottleneck' : ''} style={{ width: `${Math.max(1, step.latency_ms / maximum * 100)}%` }} /></div>
            <span>{duration(step.latency_ms)}</span>
          </div>)}
        </div>
        {report.recommendations.length > 0 && <div>
          <h4 className="more-info-subtitle">Where the time went and what to change</h4>
          <ul className="more-info-list">{report.recommendations.map((idea) => <li key={idea}>{idea}</li>)}</ul>
        </div>}
        <p className="muted small">Parallel calls overlap, so the total is less than the sum of the steps.</p>
      </div>
    </details>
  );
}
