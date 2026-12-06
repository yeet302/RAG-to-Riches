"""Selective routing, bounded specialist calls, and grounded answer generation."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import OrderedDict
from typing import Callable
from uuid import uuid4

import httpx
from agents import Agent, build_agents
from answer_synthesis import generate_answer
from confidence import apply_confidence
from failures import annotate_errors, normalize_failure
from router import RoutePlan
from query_analysis import analyze_question
from schemas import AgentFinding, AnswerMode, CopilotResponse, Evidence, RoutingMode, TraceEvent, PipelineError
from settings import Settings
from schemas import StepTiming
from performance import summarize

log = logging.getLogger("orchestrator")
SETTINGS = Settings.from_env()


AGENTS: dict[str, Agent] = build_agents(SETTINGS)

# Follow-ups reuse the previous turn's validated evidence; in-memory and bounded, lost on restart.
_MAX_CONVERSATIONS = 200
_MAX_PRIOR_EVIDENCE = 12
_previous_turns: OrderedDict[str, dict] = OrderedDict()


def remember_turn(response: CopilotResponse) -> None:
    usable = [f for f in response.findings if f.status == "ok"]
    turn = {
        "question": response.question,
        "likely_cause": response.likely_cause,
        "summaries": {f.agent: f.summary for f in usable},
        "hypotheses": list(dict.fromkeys(h for f in usable for h in f.hypotheses))[:5],
        "evidence": [e.model_dump() for e in response.evidence[:_MAX_PRIOR_EVIDENCE]],
    }
    if not turn["evidence"]:
        return
    for key in {response.conversation_id, response.request_id} - {None}:
        _previous_turns[key] = turn
        _previous_turns.move_to_end(key)
    while len(_previous_turns) > _MAX_CONVERSATIONS:
        _previous_turns.popitem(last=False)


def previous_turn(conversation_id: str | None) -> dict | None:
    return _previous_turns.get(conversation_id) if conversation_id else None


def merge_findings(findings: list[AgentFinding], prior: dict | None = None) -> dict:
    """Only successful, validated evidence crosses the second-stage boundary."""
    usable = [f for f in findings if f.status == "ok"]
    bundle = {
        "summaries": {f.agent: f.summary for f in usable},
        "hypotheses": list(dict.fromkeys(h for f in usable for h in f.hypotheses)),
        "evidence": [e.model_dump() for f in usable for e in f.evidence],
        "sources_unavailable": list(dict.fromkeys(s for f in findings for s in f.sources_unavailable)),
        "agent_statuses": {f.agent: f.status for f in findings},
        "errors": [f.error.model_dump() for f in findings if f.error is not None],
    }
    if prior:
        bundle["previous_turn"] = {k: prior[k] for k in ("question", "likely_cause", "summaries", "hypotheses")}
        refs = {e.get("ref") for e in bundle["evidence"]}
        bundle["evidence"] += [e for e in prior["evidence"] if e.get("ref") not in refs]
    return bundle


async def call_agent(name: str, registry: dict[str, Agent], question: str,
                     context: dict, timeout: float) -> AgentFinding:
    started = time.perf_counter()
    try:
        result = await asyncio.wait_for(registry[name].run(question, context), timeout=timeout)
        finding = AgentFinding.model_validate(result.model_dump() if isinstance(result, AgentFinding) else result)
        if finding.agent != name or any(e.agent not in (None, name) for e in finding.evidence):
            raise ValueError("Specialist identity mismatch")
        if finding.error is not None:
            if finding.error.agent not in (None, name):
                raise ValueError("Specialist error identity mismatch")
            finding.error.agent = name
        for evidence in finding.evidence:
            evidence.agent = name
        if finding.status == "ok" and not finding.evidence:
            finding = finding.model_copy(update={"status": "no_evidence", "confidence": 0.0})
    except (asyncio.TimeoutError, httpx.TimeoutException):
        finding = AgentFinding(agent=name, status="error", summary=f"{name} agent timed out.",
                               sources_unavailable=[f"{name} agent timed out"], error=PipelineError(
                                   code="AGENT_TIMEOUT", agent=name, stage="dispatch",
                                   message=f"The {name} agent exceeded its response deadline ({timeout:g} seconds).",
                                   resolution="Retry a narrower query or check the agent and its source latency.", retryable=True))
    except httpx.HTTPStatusError as exc:
        denied = exc.response.status_code in (401, 403)
        finding = AgentFinding(agent=name, status="no_access" if denied else "error",
                               summary=f"{name} agent returned HTTP {exc.response.status_code}.",
                               sources_unavailable=[f"{name} agent HTTP {exc.response.status_code}"], error=PipelineError(
                                   code="AGENT_ACCESS_DENIED" if denied else "AGENT_HTTP_ERROR",
                                   agent=name, stage="dispatch", http_status=exc.response.status_code,
                                   message=f"The {name} endpoint returned HTTP {exc.response.status_code}.",
                                   resolution="Check the service token and endpoint access." if denied
                                       else "Check the endpoint URL and agent service logs, then retry.",
                                   retryable=exc.response.status_code == 429 or exc.response.status_code >= 500))
    except httpx.RequestError:
        finding = AgentFinding(agent=name, status="error", summary=f"{name} agent could not be reached.",
                               sources_unavailable=[f"{name} agent connection failed"], error=PipelineError(
                                   code="AGENT_UNREACHABLE", agent=name, stage="dispatch",
                                   message=f"The {name} endpoint could not be reached.",
                                   resolution="Start the service and check its configured URL and network access.", retryable=True))
    except Exception as exc:
        # Never include an endpoint, credential, remote body, or raw exception in a user response.
        log.warning("request_id=%s agent=%s failure_type=%s", context["request_id"], name, type(exc).__name__)
        finding = AgentFinding(agent=name, status="error", summary=f"{name} agent failed or returned invalid JSON.",
                               sources_unavailable=[f"{name} agent failed or returned invalid JSON"], error=PipelineError(
                                   code="AGENT_INVALID_RESPONSE", agent=name, stage="validation",
                                   message=f"The {name} agent failed or returned an invalid handoff.",
                                   resolution="Check the agent logs and its shared request/response schema using the request ID."))
    finding = normalize_failure(finding)
    if finding.status in {"error", "no_access"} and not finding.sources_unavailable:
        finding.sources_unavailable = [f"{name} agent reported {finding.status}"]
    finding.latency_ms = max(0, round((time.perf_counter() - started) * 1000))
    log.info("request_id=%s agent=%s status=%s latency_ms=%s", context["request_id"], name,
             finding.status, finding.latency_ms)
    return finding


def synthesize(question: str, plan: RoutePlan, findings: list[AgentFinding],
               trace: list[TraceEvent], context: dict) -> CopilotResponse:
    """Collect usable evidence and build the deterministic fallback before generation."""
    evidence: list[Evidence] = []
    seen = set()
    # Preserve first-stage evidence before the codebase follow-up.
    for finding in findings:
        if finding.status != "ok":
            continue
        for item in finding.evidence:
            key = (item.source_type, item.ref, item.link)
            if key not in seen:
                seen.add(key)
                evidence.append(item)
    unavailable = list(dict.fromkeys(s for f in findings for s in f.sources_unavailable))
    partial = bool(unavailable) or any(f.status in {"error", "no_access"} for f in findings)
    if evidence:
        answer = "I found the following relevant sources:\n\n" + "\n".join(
            f"- {e.summary} [{e.ref}]" for e in evidence)
        if plan.intent == "incident":
            answer += "\n\nThese matches are investigation evidence; they do not yet establish a root cause."
        if partial:
            answer += "\n\nSome sources were unavailable; this answer is incomplete."
    else:
        answer = "I could not find supporting evidence in the available sources."
        if partial:
            answer += " Some agents or sources were unavailable."
    no_evidence = [f.agent for f in findings if f.status == "no_evidence"]
    if no_evidence:
        answer += "\n\nNo matching evidence returned by: " + ", ".join(no_evidence) + "."
    # Specialist scores are retrieval relevance, never root-cause probability. The answer's
    # confidence is computed after synthesis by confidence.py from observable, measured signals.
    return CopilotResponse(
        kind="diagnosis" if plan.intent == "incident" else "answer", question=question,
        answer=answer, evidence=evidence, sources_unavailable=unavailable,
        agents_used=[f.agent for f in findings], trace=trace, findings=findings, partial=partial,
        request_id=context["request_id"], conversation_id=context.get("conversation_id"), demo=False,
    )


async def investigate(question: str, *, incident_id: str | None = None,
                      conversation_id: str | None = None, agents: dict[str, Agent] | None = None,
                      settings: Settings | None = None,
                      routing_mode: RoutingMode | None = None,
                      answer_mode: AnswerMode | None = None,
                      on_progress: Callable[[dict], None] | None = None) -> CopilotResponse:
    emit = on_progress or (lambda event: None)
    emit({"phase": "planning"})
    request_started = time.perf_counter()
    timings = []
    question = question.strip()
    if not question or len(question) > 2000:
        raise ValueError("question must contain 1 to 2000 characters")
    settings = settings or SETTINGS
    registry = agents if agents is not None else (AGENTS if settings is SETTINGS else build_agents(settings))
    setup_ms = (time.perf_counter() - request_started) * 1000
    timings.append(StepTiming(name="setup", latency_ms=setup_ms))
    routing_started = time.perf_counter()
    analysis = await analyze_question(question, settings, routing_mode)
    routing_ms = (time.perf_counter() - routing_started) * 1000
    timings.append(StepTiming(name="routing", latency_ms=routing_ms))
    plan = RoutePlan(analysis.intent, analysis.stage1, analysis.stage2, analysis.reason)
    emit({"phase": "collecting", "agents": plan.stage1 + plan.stage2})
    assignments = {assignment.agent: assignment for assignment in analysis.assignments}
    context = {"request_id": str(uuid4()), "intent": plan.intent,
               "original_question": question,
               "incident_id": incident_id, "conversation_id": conversation_id}
    prior = previous_turn(conversation_id)
    if prior:
        context["evidence_bundle"] = merge_findings([], prior)
    route_action = f"Routed with {analysis.source} as '{plan.intent}': {plan.reason}"
    if analysis.warning:
        route_action += f" {analysis.warning}"
    trace = [TraceEvent(stage=0, agent="orchestrator", action=route_action, latency_ms=round(routing_ms))]
    findings = []

    async def dispatch(name: str, parallel: bool) -> AgentFinding:
        emit({"phase": "agent", "agent": name, "status": "running"})
        agent_started = time.perf_counter()
        finding = await call_agent(name, registry, assignments[name].question,
            {**context, "task": assignments[name].task}, settings.timeout_for(name))
        timings.append(StepTiming(name=f"agent:{name}",
            latency_ms=(time.perf_counter() - agent_started) * 1000, parallel=parallel))
        emit({"phase": "agent", "agent": name, "status": finding.status})
        return finding

    for stage, names in ((1, plan.stage1), (2, plan.stage2)):
        if not names:
            continue
        if stage == 2:
            merge_started = time.perf_counter()
            context["evidence_bundle"] = merge_findings(findings, prior)
            timings.append(StepTiming(name="evidence_handoff",
                latency_ms=(time.perf_counter() - merge_started) * 1000))
        # Give each concurrent specialist its own context and its generated assignment.
        results = await asyncio.gather(*(dispatch(name, len(names) > 1) for name in names))
        findings.extend(results)
        trace.extend(TraceEvent(stage=stage, agent=f.agent, action=f.summary,
                                parallel=len(names) > 1, latency_ms=f.latency_ms) for f in results)
    emit({"phase": "synthesis"})
    combine_started = time.perf_counter()
    response = synthesize(question, plan, findings, trace, context)
    response.analysis = analysis
    combine_ms = (time.perf_counter() - combine_started) * 1000
    timings.append(StepTiming(name="combine", latency_ms=combine_ms))
    response.trace.append(TraceEvent(stage=3, agent="orchestrator",
        action="Combined validated evidence with source references", latency_ms=round(combine_ms)))
    answer_started = time.perf_counter()
    response = await generate_answer(response, settings, answer_mode)
    timings.append(StepTiming(name="answer_generation",
        latency_ms=(time.perf_counter() - answer_started) * 1000))
    finalization_started = time.perf_counter()
    response = apply_confidence(annotate_errors(response))
    timings.append(StepTiming(name="finalization",
        latency_ms=(time.perf_counter() - finalization_started) * 1000))
    response.performance = summarize((time.perf_counter() - request_started) * 1000, timings,
                                     analysis=analysis, settings=settings, findings=findings)
    log.info("request_id=%s total_ms=%s slowest_step=%s", response.request_id,
             response.performance.total_ms, response.performance.slowest_step)
    remember_turn(response)
    return response
