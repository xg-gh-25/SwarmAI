"""Test helper: the old ``ReviewHookBridge`` call shape over ``hook_bridge``'s
stateless functions, for tests of the review flow itself (not of the binding, which
``test_run_protocol_hook_bridge`` covers). ``track_tool_use`` records the spawn a host
PreToolUse would and returns the prompt the expert gets (unchanged since T2)."""
from __future__ import annotations

from core.run_protocol import hook_bridge as hb


class ReviewHookBridge:
    prompt_sha = staticmethod(hb.prompt_sha)

    def __init__(self, store, session_id: str):
        self.store, self.session_id = store, session_id

    def track_tool_use(self, tool_use_id: str, prompt: str):
        return prompt if hb.bind_spawn(self.store, prompt, tool_use_id) else None

    def record_answer(self, prompt: str, final_text: str, *, completed_at: str):
        return hb.record_answer(self.store, prompt, final_text, completed_at=completed_at)

    def record_usage(self, usage, *, completed_at: str) -> None:
        hb.record_usage(self.store, usage, completed_at=completed_at)


def record_fix_pass(review, value, *, at: str, attempt: int):
    """Write the events of the fixing pass *value* (``plan_fix_handoff``) one by one, with no
    R2 handout: the log a pass left half-written has. Returns the plan's result."""
    result, specs = review.plan_fix_handoff(value, at=at, attempt=attempt)
    for spec in specs:
        spec = dict(spec)
        review.store.append_new(writer=review.store.authority.writer("cli"),
                                kind=spec.pop("kind"), at=spec.pop("at"),
                                payload=spec.pop("payload"), **spec)
    return result


def answer_review(engine, started, text: str = "NO FINDINGS", *, session_id: str = "s",
                  at: str = "2026-10-22T00:00:00+00:00") -> list[str]:
    """Spawn and answer every handout *started* (``review_start``'s result) with *text*,
    with its usage recorded, as the host's hooks would. Every pipeline change gets a
    correctness review, so a test that drives REVIEW answers it. Returns the expert ids."""
    bridge = ReviewHookBridge(engine.store, session_id)
    experts = []
    for i, handout in enumerate(started.get("handouts") or ()):
        bound = bridge.track_tool_use(f"review-{i}", handout["prompt"])
        assert bound, "the handout was not bound"
        bridge.record_answer(bound, text, completed_at=at)
        bridge.record_usage({"input_tokens": 10, "output_tokens": 5, "responses": 1},
                            completed_at=at)
        experts.append(handout["event"]["payload"]["expert_id"])
    return experts
