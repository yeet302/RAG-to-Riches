"""Follow-up questions in the same conversation start from the previous turn's evidence."""
from orchestrator import merge_findings, previous_turn, remember_turn
from schemas import AgentFinding, CopilotResponse, Evidence

CART = Evidence(source_type="code", agent="code", summary="GET drops items",
                ref="src/frontend/pages/api/cart.ts@abc:L32-L43")


def answered(conversation_id="conv-1", evidence=(CART,)):
    return CopilotResponse(
        kind="diagnosis", question="Why is the cart empty?", answer="...", likely_cause="GET drops items",
        evidence=list(evidence), request_id="req-1", conversation_id=conversation_id,
        findings=[AgentFinding(agent="code", status="ok", summary="cart.ts drops items", evidence=list(evidence))],
    )


def test_follow_up_receives_the_previous_turns_evidence():
    remember_turn(answered())
    bundle = merge_findings([], previous_turn("conv-1"))
    assert bundle["previous_turn"]["likely_cause"] == "GET drops items"
    assert [e["ref"] for e in bundle["evidence"]] == [CART.ref]
    # The accuracy-results view continues a conversation by the original request ID.
    assert previous_turn("req-1") is not None


def test_new_evidence_is_not_duplicated_and_other_conversations_see_nothing():
    remember_turn(answered())
    finding = AgentFinding(agent="code", status="ok", summary="again", evidence=[CART])
    bundle = merge_findings([finding], previous_turn("conv-1"))
    assert [e["ref"] for e in bundle["evidence"]] == [CART.ref]
    assert previous_turn("conv-2") is None and previous_turn(None) is None


def test_turns_without_evidence_are_not_remembered():
    remember_turn(answered(evidence=()))
    assert previous_turn("conv-1") is None
