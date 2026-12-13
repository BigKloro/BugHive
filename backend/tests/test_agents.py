"""Offline end-to-end tests for the slim LangGraph test-gen swarm using a scripted fake LLM."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from langchain_core.messages import BaseMessage

from app.agents.graph import stream_test_generation
from app.agents.nodes import run_sanity_checks, spec_analyst_node
from app.agents.schemas import ReviewLLMOutput, WriterBatch, WriterOutput
from app.agents.schemas import TestCaseDraft as CaseDraft
from app.core.config import ModelPairingConfig
from app.rag.schemas import RequirementSpec

SPEC = """# REQ-CART-01 Add to cart
Adding a product shows a cart badge with the item count.

# REQ-CHECKOUT-01 Checkout total
The overview page shows the item total plus tax.
"""


def _case(dim: str, *, leak_selector: bool = False) -> CaseDraft:
    target = "the button with id #add-to-cart" if leak_selector else "the Add to cart button"
    return CaseDraft(
        test_id="TC-X-01",
        dimension=dim,
        title=f"{dim} cart check",
        severity="high",
        navigation_goal=f"Open the product list and click {target} on the first product.",
        expected_observable_assertion=f"The cart badge shows 1 item ({dim}).",
        source_req_ids=["REQ-CART-01"],
    )


class FakeSwarmLLM:
    """Scripted stand-in for LocalCLIChat: answers writer and reviewer structured calls."""

    def __init__(
        self,
        reject_dims: frozenset[str] = frozenset(),
        fail_dims: frozenset[str] = frozenset(),
        selector_first_attempt: frozenset[str] = frozenset(),
    ) -> None:
        self.reject_dims = reject_dims
        self.fail_dims = fail_dims
        self.selector_first_attempt = selector_first_attempt
        self.calls: list[tuple[str, str]] = []
        self.writer_prompts: list[str] = []

    def factory(self, role: str = "worker", pairing: ModelPairingConfig | None = None) -> Any:
        return _Bound(self)


class _Bound:
    def __init__(self, owner: FakeSwarmLLM) -> None:
        self.owner = owner

    def with_structured_output(self, schema: type) -> _Bound:
        self.schema = schema
        return self

    async def ainvoke(self, messages: list[BaseMessage]) -> Any:
        system, human = (str(m.content) for m in messages)
        owner = self.owner
        if self.schema is WriterBatch:
            dim = re.search(r"dimension='(\w+)'", system).group(1)  # type: ignore[union-attr]
            owner.calls.append(("writer", dim))
            owner.writer_prompts.append(human)
            if dim in owner.fail_dims:
                raise RuntimeError("CLI exploded")
            first = sum(1 for kind, d in owner.calls if kind == "writer" and d == dim) == 1
            return WriterBatch(
                test_cases=[_case(dim, leak_selector=first and dim in owner.selector_first_attempt)]
            )
        assert self.schema is ReviewLLMOutput
        dim = re.search(r"Dimension: (\w+)", human).group(1)  # type: ignore[union-attr]
        owner.calls.append(("reviewer", dim))
        if dim in owner.reject_dims:
            return ReviewLLMOutput(passed=False, feedback="Assertion is vague.")
        return ReviewLLMOutput(passed=True)


async def _run(fake: FakeSwarmLLM) -> list[dict[str, Any]]:
    return [
        ev
        async for ev in stream_test_generation(
            run_id="sit_test",
            title="Cart release",
            target_url="https://shop.example.test",
            preset="custom",
            persona="default_user",
            pasted_spec=SPEC,
            use_rag=False,
            feature_query="",
            model_pairing=ModelPairingConfig(),
            llm_factory=fake.factory,
        )
    ]


def _completed(events: list[dict[str, Any]]) -> dict[str, Any]:
    done = [ev for ev in events if ev["event"] == "swarm.completed"]
    assert len(done) == 1
    assert events[-1]["event"] == "swarm.completed"
    return done[0]["data"]


async def test_swarm_fans_out_three_writers_and_completes() -> None:
    fake = FakeSwarmLLM()
    events = await _run(fake)
    data = _completed(events)

    assert Counter(fake.calls) == Counter(
        [(kind, d) for kind in ("writer", "reviewer") for d in ("happy_path", "edge_boundary", "negative_auth")]
    )
    assert [r["req_id"] for r in data["requirements"]] == ["REQ-CART-01", "REQ-CHECKOUT-01"]
    assert [c["test_id"] for c in data["test_cases"]] == ["TC-HP-01", "TC-EDGE-01", "TC-NEG-01"]
    assert all(c["approved"] and c["review_note"] == "" for c in data["test_cases"])
    assert all(v["passed"] for v in data["verdicts"].values())

    statuses = {(ev["data"]["agent"], ev["data"]["status"]) for ev in events if ev["event"] == "swarm.agent_status"}
    for agent in ("spec-analyst", "happy-path-writer", "edge-writer", "negative-auth-writer", "qa-reviewer"):
        assert (agent, "done") in statuses
    assert not any(status == "revising" for _, status in statuses)


async def test_reviewer_rejection_triggers_at_most_one_revision() -> None:
    fake = FakeSwarmLLM(reject_dims=frozenset({"edge_boundary"}))
    events = await _run(fake)
    data = _completed(events)

    calls = Counter(fake.calls)
    assert calls[("writer", "edge_boundary")] == 2
    assert calls[("reviewer", "edge_boundary")] == 2
    assert calls[("writer", "happy_path")] == 1
    assert "REVIEWER FEEDBACK TO FIX:\nAssertion is vague." in fake.writer_prompts[-1]

    revising = [ev for ev in events if ev["event"] == "swarm.agent_status" and ev["data"]["status"] == "revising"]
    assert [ev["data"]["agent"] for ev in revising] == ["edge-writer"]
    edge = next(c for c in data["test_cases"] if c["dimension"] == "edge_boundary")
    assert edge["review_note"] == "Reviewer note: Assertion is vague."
    assert data["verdicts"]["edge_boundary"]["attempt_evaluated"] == 2


async def test_sanity_failure_is_revised_without_llm_review() -> None:
    fake = FakeSwarmLLM(selector_first_attempt=frozenset({"happy_path"}))
    data = _completed(await _run(fake))

    calls = Counter(fake.calls)
    assert calls[("writer", "happy_path")] == 2
    assert calls[("reviewer", "happy_path")] == 1  # first attempt rejected by sanity checks alone
    assert "leaks CSS/XPath selector" in fake.writer_prompts[-1]
    happy = next(c for c in data["test_cases"] if c["dimension"] == "happy_path")
    assert happy["review_note"] == "" and "#" not in happy["navigation_goal"]


async def test_failed_writer_is_reported_and_not_retried() -> None:
    fake = FakeSwarmLLM(fail_dims=frozenset({"negative_auth"}))
    events = await _run(fake)
    data = _completed(events)

    assert Counter(fake.calls)[("writer", "negative_auth")] == 1
    failed = [ev["data"] for ev in events if ev["event"] == "swarm.agent_status" and ev["data"]["status"] == "failed"]
    assert [f["agent"] for f in failed] == ["negative-auth-writer"]
    assert "CLI exploded" in failed[0]["detail"]
    assert {c["dimension"] for c in data["test_cases"]} == {"happy_path", "edge_boundary"}
    assert data["verdicts"]["negative_auth"]["passed"] is False


def test_run_sanity_checks_flags_unsafe_cases() -> None:
    reqs = [RequirementSpec(req_id="REQ-1", title="t", source="pasted", excerpt="x")]
    bad = CaseDraft(
        test_id="TC-1",
        dimension="negative_auth",
        title="Login",
        navigation_goal="Type password: hunter22 then click //button[1]",
        expected_observable_assertion="ok",
        source_req_ids=["REQ-404"],
    )
    issues = run_sanity_checks(
        WriterOutput(dimension="negative_auth", agent_name="w", status="ok", test_cases=[bad]), reqs
    )
    text = " ".join(issues)
    for fragment in ("raw password", "CSS/XPath", "too vague", "unknown req_id"):
        assert fragment in text
    good = _case("happy_path").model_copy(update={"source_req_ids": ["REQ-1"]})
    ok_out = WriterOutput(dimension="happy_path", agent_name="w", status="ok", test_cases=[good])
    assert run_sanity_checks(ok_out, reqs) == []


class FakeRetriever:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def retrieve_requirements(self, query: str, top_k: int = 6) -> list[RequirementSpec]:
        self.queries.append(query)
        return [
            RequirementSpec(req_id="REQ-CART-01", title="dup", source="rag", excerpt="dup"),
            RequirementSpec(req_id="SL-PRD-007", title="Sorting", source="rag", excerpt="sort"),
        ]


async def test_spec_analyst_merges_rag_and_falls_back() -> None:
    retriever = FakeRetriever()
    out = await spec_analyst_node(
        {"pasted_spec": SPEC, "use_rag": True, "feature_query": "cart sorting"},
        retriever=retriever,  # type: ignore[arg-type]
    )
    assert retriever.queries == ["cart sorting"]
    assert [(r.req_id, r.source) for r in out["requirements"]] == [
        ("REQ-CART-01", "pasted"),
        ("REQ-CHECKOUT-01", "pasted"),
        ("SL-PRD-007", "rag"),
    ]

    empty = await spec_analyst_node({"title": "Smoke", "target_url": "https://x.test"})
    assert [(r.req_id, r.title) for r in empty["requirements"]] == [("SPEC-01", "Smoke")]
