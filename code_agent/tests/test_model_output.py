"""Strict JSON handoff, bounded tool execution, and safe failure diagnostics."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from code_agent.agent import CodeAgent, CodeModelResult, CodeModelOutputError, MODEL_FORMAT, parse_model_result, final_output_text


def payload(**changes):
    result = dict(summary="Verified source match", hypotheses=[], confidence=0.5,
                  evidence=[dict(path="ad.java", commit="abc123", start_line=1, end_line=2,
                                 summary="Verified GetAds implementation")],
                  upstream_refs_used=[], limitations=[])
    result.update(changes)
    return result


def agent_with_output(monkeypatch, raw, verified=None):
    agent = CodeAgent.__new__(CodeAgent)
    agent.settings = SimpleNamespace(project_endpoint="https://foundry.invalid", search_endpoint="https://search.invalid")
    agent.retriever = SimpleNamespace(url=lambda *args: "https://example.invalid/source")
    monkeypatch.setattr(agent, "_investigate", lambda *args: (raw, verified or {}, ["source"], {}))
    return agent


@pytest.mark.parametrize("raw,reason", [
    ("", "empty_output"), (None, "empty_output"),
    ("Here is the result: {}", "invalid_json"), ('{"summary":', "invalid_json"),
    ("[]", "schema_mismatch"), ("{}", "schema_mismatch"),
    (json.dumps(payload(confidence=5)), "schema_mismatch"),
    (json.dumps(payload(evidence="not a list")), "schema_mismatch"),
])
def test_bad_outputs_have_specific_safe_handoffs(monkeypatch, caplog, raw, reason):
    agent = agent_with_output(monkeypatch, raw)
    finding = asyncio.run(agent.run("GetAds", {"request_id": "parse-check"}))
    assert finding.status == "error" and not finding.evidence
    assert finding.error.code == "CODE_MODEL_RESPONSE_FAILED"
    assert finding.error.stage == "validation"
    assert f"model_output_reason={reason}" in caplog.text
    if raw:
        assert raw not in caplog.text


@pytest.mark.parametrize("fenced", [True, False])
def test_valid_output_keeps_only_source_ranges_actually_read(monkeypatch, fenced):
    result = payload()
    result["evidence"].append(dict(path="invented.java", commit="abc123", start_line=1, end_line=2,
                                   summary="Unverified source"))
    raw = json.dumps(result)
    if fenced:
        raw = "```json\n" + raw + "\n```"
    agent = agent_with_output(monkeypatch, raw, {("ad.java", "abc123"): {1, 2}})
    finding = asyncio.run(agent.run("GetAds", {"request_id": "valid-check"}))
    assert finding.status == "ok" and len(finding.evidence) == 1
    assert finding.evidence[0].ref == "ad.java@abc123:L1-L2"
    assert "invented" not in finding.model_dump_json()


def test_no_verified_source_never_becomes_success(monkeypatch):
    agent = agent_with_output(monkeypatch, json.dumps(payload()))
    finding = asyncio.run(agent.run("GetAds", {"request_id": "no-source"}))
    assert finding.status == "no_evidence" and not finding.evidence and not finding.hypotheses


def test_model_rounds_use_agent_format_without_forbidden_request_overrides(monkeypatch):
    requests = []
    references = []
    responses = [
        SimpleNamespace(output=[SimpleNamespace(type="function_call", name="read_source", call_id="read-1",
            arguments=json.dumps({"path":"ad.java", "ref":"untrusted-branch"}))], output_text="", status="completed"),
        SimpleNamespace(output=[], output_text=json.dumps(payload()), status="completed"),
    ]
    def create(**kwargs):
        requests.append(kwargs)
        return responses.pop(0)
    def read_source(**kwargs):
        references.append(kwargs["ref"])
        return {"path":"ad.java", "commit":"abc123", "lines":[{"line":1},{"line":2}]}
    agent = CodeAgent.__new__(CodeAgent)
    agent.settings = SimpleNamespace(repo="approved/repo")
    agent.retriever = SimpleNamespace(resolve_commit=lambda: "abc123", read_source=read_source)
    agent.client = SimpleNamespace(conversations=SimpleNamespace(create=lambda: SimpleNamespace(id="conv")),
                                   responses=SimpleNamespace(create=create))
    monkeypatch.setattr(agent, "_agent_reference", lambda: {"agent_reference":{"name":"test"}})
    raw, verified, _, _ = agent._investigate("GetAds", {})
    assert len(requests) == 2 and all("text" not in request for request in requests)
    assert all("agent_reference" in request["extra_body"] for request in requests)
    assert references == ["abc123"] and verified == {("ad.java","abc123"): {1,2}}
    assert parse_model_result(raw)["summary"] == "Verified source match"


def test_agent_definition_sets_strict_schema_once():
    definitions = []
    agent = CodeAgent.__new__(CodeAgent)
    agent.settings = SimpleNamespace(agent_name="test", model_deployment="deployment")
    def create_version(**kwargs):
        definitions.append(kwargs["definition"])
        return SimpleNamespace(name="test", version="7")
    agent.project = SimpleNamespace(agents=SimpleNamespace(create_version=create_version))
    agent._version = None
    reference = agent._agent_reference()
    agent._agent_reference()
    assert reference["agent_reference"]["version"] == "7"
    assert len(definitions) == 1
    serialized = definitions[0].as_dict()
    assert serialized["text"]["format"]["type"] == "json_schema"
    assert serialized["text"]["format"]["strict"] is True


@pytest.mark.parametrize("status,output,reason", [
    ("incomplete", [], "incomplete_response"),
    ("completed", [SimpleNamespace(type="function_call",name="unknown",arguments="{}",call_id="x")], "unfinished_tool_calls"),
])
def test_incomplete_or_unfinished_response_is_not_parsed_as_answer(monkeypatch, status, output, reason):
    agent = CodeAgent.__new__(CodeAgent)
    agent.settings = SimpleNamespace(repo="approved/repo")
    agent.retriever = SimpleNamespace(resolve_commit=lambda: "abc123")
    agent.client = SimpleNamespace(conversations=SimpleNamespace(create=lambda: SimpleNamespace(id="conv")),
        responses=SimpleNamespace(create=lambda **kwargs: SimpleNamespace(status=status,output=output,output_text="")))
    monkeypatch.setattr(agent, "_agent_reference", lambda: {})
    with pytest.raises(CodeModelOutputError, match=reason):
        agent._investigate("GetAds", {})


def test_final_message_is_parsed_instead_of_concatenated_intermediate_json():
    first = json.dumps(payload(summary="Intermediate analysis"))
    final = json.dumps(payload(summary="Final grounded result"))
    messages = [SimpleNamespace(type="message",role="assistant",status="completed",
        content=[SimpleNamespace(type="output_text",text=text)]) for text in [first,final]]
    response = SimpleNamespace(output=messages,output_text=first + final)
    assert parse_model_result(final_output_text(response))["summary"] == "Final grounded result"


def test_final_message_refusal_is_not_treated_as_json():
    response = SimpleNamespace(output=[SimpleNamespace(type="message",role="assistant",status="completed",
        content=[SimpleNamespace(type="refusal",refusal="private refusal body")])])
    with pytest.raises(CodeModelOutputError, match="refusal"):
        final_output_text(response)


# ---- Citations written slightly differently from what was read are kept, but only the lines read ----
SHA = "9f2c4e1a7b3d5f6e8a0c1b2d3e4f5a6b7c8d9e0f"
READ = {("src/ad/src/main/java/oteldemo/AdService.java", SHA): set(range(1, 181))}


def cite(**changes):
    item = dict(path="src/ad/src/main/java/oteldemo/AdService.java", commit=SHA, start_line=120, end_line=140,
                summary="GetAds throws UNAVAILABLE when adFailure is on")
    item.update(changes)
    return item


@pytest.mark.parametrize("item,expected", [
    (cite(), "L120-L140"),
    (cite(path="./src/ad/src/main/java/oteldemo/AdService.java"), "L120-L140"),   # leading ./
    (cite(path="/src/ad/src/main/java/oteldemo/AdService.java"), "L120-L140"),    # leading /
    (cite(commit=SHA[:7]), "L120-L140"),                                          # short commit
    (cite(commit=SHA.upper()), "L120-L140"),
    (cite(start_line=170, end_line=195), "L170-L180"),   # runs past the window read: keep the read part
])
def test_citations_are_matched_loosely_but_never_beyond_lines_read(monkeypatch, item, expected):
    agent = agent_with_output(monkeypatch, json.dumps(payload(evidence=[item])), READ)
    finding = asyncio.run(agent.run("GetAds", {"request_id": "loose"}))
    assert finding.status == "ok" and len(finding.evidence) == 1
    assert finding.evidence[0].ref == f"src/ad/src/main/java/oteldemo/AdService.java@{SHA}:{expected}"


@pytest.mark.parametrize("item,reason", [
    (cite(path="src/ad/Other.java"), "file_not_read"),
    (cite(commit="0000000"), "commit_not_read"),
    (cite(commit="9f2"), "commit_not_read"),                     # too short to identify a commit
    (cite(start_line=181, end_line=190), "lines_not_read"),      # nothing in the range was read
    (cite(start_line=10, end_line=5), "bad_line_numbers"),
    (cite(path=".github/../src/ad/src/main/java/oteldemo/AdService.java"), "file_not_read"),
])
def test_citations_of_unread_text_are_rejected_with_a_logged_reason(monkeypatch, caplog, item, reason):
    caplog.set_level("INFO", logger="code_agent")
    agent = agent_with_output(monkeypatch, json.dumps(payload(evidence=[item])), READ)
    finding = asyncio.run(agent.run("GetAds", {"request_id": "strict"}))
    assert finding.status == "no_evidence" and not finding.evidence
    assert f"stage=evidence outcome=rejected reason={reason}" in caplog.text
    assert "stage=evidence cited=1 accepted=0 files_seen=1" in caplog.text


def test_two_versions_of_a_file_need_the_commit():
    from code_agent.agent import verified_range
    read = {("a.java", "a" * 40): {1, 2}, ("a.java", "b" * 40): {1, 2}}
    assert verified_range(dict(path="a.java", commit="", start_line=1, end_line=2), read) == "commit_missing"
    assert verified_range(dict(path="a.java", commit="b" * 8, start_line=1, end_line=2), read) == ("a.java", "b" * 40, 1, 2)


# ---- Lines shown in search results count as read (the agent often answers without read_source) ----
def hit(start=101, end=140, commit=SHA, path="src/ad/src/main/java/oteldemo/AdService.java", shown=None):
    numbers = range(start, end + 1) if shown is None else shown
    return dict(path=path, commit=commit, start_line=start, end_line=end,
                content="\n".join(f"{n}: line {n}" for n in numbers))


def test_search_hits_count_only_the_numbered_lines_shown_at_the_pinned_commit():
    from code_agent.agent import lines_shown
    assert lines_shown(hit(), SHA) == set(range(101, 141))
    assert lines_shown(hit(shown=range(101, 120)), SHA) == set(range(101, 120))   # content was cut off
    assert lines_shown(hit(commit="0" * 40), SHA) == set()                        # another revision
    assert lines_shown(hit(shown=[99, 150, 120]), SHA) == {120}                    # outside the hit's range
    assert lines_shown({"path": "a", "commit": SHA, "start_line": "x"}, SHA) == set()


def test_answer_cited_from_search_results_keeps_its_evidence(monkeypatch, caplog):
    """The Dec 7 B-01 run: four search_code calls, no read_source, three citations, all rejected
    as file_not_read. Search hits at the pinned commit now count as lines the agent saw."""
    caplog.set_level("INFO", logger="code_agent")
    answer = payload(evidence=[cite(start_line=120, end_line=135), cite(path="src/flagd/demo.flagd.json", start_line=1, end_line=5)])
    responses = [
        SimpleNamespace(output=[SimpleNamespace(type="function_call", name="search_code", call_id="s-1",
                                                arguments=json.dumps({"query": "GetAds UNAVAILABLE"}))],
                        output_text="", status="completed"),
        SimpleNamespace(output=[], output_text=json.dumps(answer), status="completed"),
    ]
    agent = CodeAgent.__new__(CodeAgent)
    agent.settings = SimpleNamespace(repo="approved/repo", project_endpoint="https://foundry.invalid",
                                     search_endpoint="https://search.invalid")
    agent.retriever = SimpleNamespace(resolve_commit=lambda: SHA, search_code=lambda **kwargs: [hit()],
                                      url=lambda *args: "https://example.invalid/source")
    agent.client = SimpleNamespace(conversations=SimpleNamespace(create=lambda: SimpleNamespace(id="conv")),
                                   responses=SimpleNamespace(create=lambda **kwargs: responses.pop(0)))
    monkeypatch.setattr(agent, "_agent_reference", lambda: {"agent_reference": {"name": "test"}})
    finding = asyncio.run(agent.run("GetAds", {"request_id": "search-only"}))
    assert finding.status == "ok"
    assert [e.ref for e in finding.evidence] == [f"src/ad/src/main/java/oteldemo/AdService.java@{SHA}:L120-L135"]
    assert "reason=file_not_read path=src/flagd/demo.flagd.json" in caplog.text   # never shown: still rejected
    assert "stage=evidence cited=2 accepted=1 files_seen=1" in caplog.text


def test_prompt_traces_the_whole_request_path_and_checks_flag_defaults():
    """C-CART: the cart page was empty because the frontend API route dropped items, but the agent
    blamed a backend path that only runs behind the cartFailure flag, which is off by default."""
    from code_agent.agent import INSTRUCTIONS as SYSTEM_PROMPT
    assert "follow the whole request path: the page, the web/API layer that" in SYSTEM_PROMPT
    assert "find that flag's default in the repository's configuration" in SYSTEM_PROMPT
    assert "Never rely on predetermined service or failure keyword lists." in SYSTEM_PROMPT   # still general
