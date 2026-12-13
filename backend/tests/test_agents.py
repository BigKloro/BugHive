"""Offline end-to-end tests for the slim LangGraph test-gen swarm using a scripted fake LLM."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

import pytest
from langchain_core.messages import BaseMessage

from app.agents.graph import stream_test_generation
from app.agents.nodes import (
    _BARE_ASSERTION_RE,
    regenerate_single_test_case,
    run_sanity_checks,
    spec_analyst_node,
    tidy_test_case,
)
from app.agents.schemas import ReviewLLMOutput, SpecNote, WriterBatch, WriterOutput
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
        review_notes: dict[str, list[SpecNote]] | None = None,
    ) -> None:
        self.reject_dims = reject_dims
        self.fail_dims = fail_dims
        self.selector_first_attempt = selector_first_attempt
        self.review_notes = review_notes or {}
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
        notes = list(owner.review_notes.get(dim, []))
        if dim in owner.reject_dims:
            return ReviewLLMOutput(passed=False, feedback="Assertion is vague.", spec_notes=notes)
        return ReviewLLMOutput(passed=True, spec_notes=notes)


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


def test_tidy_test_case_normalizes_whitespace_period_and_reqs() -> None:
    draft = CaseDraft(
        test_id="  TC-HP-01  ",
        dimension="happy_path",
        title="  Add product to cart.  ",
        persona="  standard_user ",
        preconditions="  Logged in  ",
        navigation_goal="  Open catalog and click Add to cart.  ",
        expected_observable_assertion="  Cart badge displays 1.  ",
        source_req_ids=[" REQ-1 ", "REQ-2", "REQ-1", ""],
    )
    tidy_test_case(draft)
    assert draft.test_id == "TC-HP-01"
    assert draft.title == "Add product to cart"
    assert draft.persona == "standard_user"
    assert draft.preconditions == "Logged in"
    assert draft.navigation_goal == "Open catalog and click Add to cart."
    assert draft.expected_observable_assertion == "Cart badge displays 1."
    assert draft.source_req_ids == ["REQ-1", "REQ-2"]


@pytest.mark.parametrize(
    "bare",
    [
        "works",
        "succeeds",
        "passes",
        "ok",
        "login succeeds",
        "checkout works properly",
        "error occurs",
        "An error occurs.",
        "The checkout flow works as expected",
    ],
)
def test_bare_assertion_regex_rejects_tautologies(bare: str) -> None:
    assert _BARE_ASSERTION_RE.match(bare) is not None
    reqs = [RequirementSpec(req_id="REQ-1", title="t", source="pasted", excerpt="x")]
    tc = _case("happy_path").model_copy(
        update={"expected_observable_assertion": bare, "source_req_ids": ["REQ-1"]}
    )
    issues = run_sanity_checks(WriterOutput(dimension="happy_path", agent_name="w", status="ok", test_cases=[tc]), reqs)
    assert any("too vague" in issue for issue in issues)


@pytest.mark.parametrize(
    "concrete",
    [
        "Login succeeds and redirects to /inventory showing 'Products'.",
        "Cart badge shows 1 item and subtotal updates to $29.99.",
        "Error banner displaying 'Invalid credentials' appears above the form.",
    ],
)
def test_bare_assertion_regex_allows_concrete_assertions(concrete: str) -> None:
    assert _BARE_ASSERTION_RE.match(concrete) is None


def test_run_sanity_checks_rejects_duplicate_normalized_titles() -> None:
    reqs = [RequirementSpec(req_id="REQ-1", title="t", source="pasted", excerpt="x")]
    tc1 = _case("happy_path").model_copy(
        update={"test_id": "TC-HP-01", "title": "Add product to cart", "source_req_ids": ["REQ-1"]}
    )
    tc2 = _case("happy_path").model_copy(
        update={"test_id": "TC-HP-02", "title": "  add   product to  cart. ", "source_req_ids": ["REQ-1"]}
    )
    issues = run_sanity_checks(
        WriterOutput(dimension="happy_path", agent_name="w", status="ok", test_cases=[tc1, tc2]),
        reqs,
    )
    assert any("duplicate normalized title" in issue for issue in issues)


async def test_spec_notes_flow_and_deduplication() -> None:
    fake = FakeSwarmLLM(
        review_notes={
            "happy_path": [
                SpecNote(kind="assumption", label="Cart badge label", detail="Assumed badge shows numeric item count."),
                SpecNote(kind="ambiguity", label="Tax rate", detail="Spec does not state exact tax percentage."),
            ],
            "edge_boundary": [
                SpecNote(kind="assumption", label="cart badge label", detail="assumed badge shows numeric item count."),
            ],
        }
    )
    data = _completed(await _run(fake))
    assert data["spec_notes"] == [
        {"kind": "assumption", "label": "Cart badge label", "detail": "Assumed badge shows numeric item count."},
        {"kind": "ambiguity", "label": "Tax rate", "detail": "Spec does not state exact tax percentage."},
    ]
    assert len(data["verdicts"]["happy_path"]["spec_notes"]) == 2


class _FakeRegenLLM:
    def __init__(self, responses: list[CaseDraft]) -> None:
        self.responses = list(responses)
        self.prompts: list[str] = []
        self.roles: list[tuple[str, str]] = []

    def factory(self, role: str = "worker", pairing: ModelPairingConfig | None = None) -> Any:
        self.roles.append((role, pairing.worker_model if pairing else ""))
        return self

    def with_structured_output(self, schema: type) -> _FakeRegenLLM:
        assert schema is CaseDraft
        return self

    async def ainvoke(self, messages: list[BaseMessage]) -> CaseDraft:
        self.prompts.append("\n".join(str(m.content) for m in messages))
        return self.responses.pop(0)


async def test_regenerate_single_test_case_retries_once_and_preserves_identity() -> None:
    run = {
        "target_url": "https://shop.example.test",
        "persona": "standard_user",
        "model_pairing": {"provider": "claude_code", "worker_model": "claude-sonnet-5-5:medium"},
        "requirements": [{"req_id": "REQ-CART-01", "title": "Add to cart", "source": "pasted", "excerpt": "Badge shows 1."}],
        "test_cases": [
            {
                "id": "tc_target",
                "test_id": "TC-HP-01",
                "dimension": "happy_path",
                "title": "Old cart title",
                "severity": "high",
                "persona": "standard_user",
                "preconditions": "",
                "navigation_goal": "Click add",
                "expected_observable_assertion": "works",
                "source_req_ids": ["REQ-CART-01"],
                "approved": False,
                "review_note": "Reviewer note: Assertion is vague.",
            },
            {
                "id": "tc_sib",
                "test_id": "TC-EDGE-01",
                "dimension": "edge_boundary",
                "title": "Max cart items",
                "severity": "medium",
                "persona": "standard_user",
                "preconditions": "",
                "navigation_goal": "Add 10 items to cart.",
                "expected_observable_assertion": "Cart badge shows 10.",
                "source_req_ids": ["REQ-CART-01"],
                "approved": True,
                "review_note": "",
            },
        ],
    }
    bad_first = CaseDraft(
        test_id="TC-HP-01",
        dimension="happy_path",
        title="Cart check.",
        severity="high",
        navigation_goal="Open products and click Add to cart.",
        expected_observable_assertion="checkout works properly",
        source_req_ids=["REQ-CART-01"],
    )
    good_second = CaseDraft(
        test_id="TC-IGNORED-99",
        dimension="happy_path",
        title="  Add single item updates cart badge.  ",
        severity="high",
        persona="standard_user",
        preconditions="  On catalog page  ",
        navigation_goal="  Open catalog and click Add to cart on the first item.  ",
        expected_observable_assertion="  Cart badge updates to '1' in the top-right header.  ",
        source_req_ids=["REQ-CART-01", "REQ-CART-01"],
    )
    fake = _FakeRegenLLM([bad_first, good_second])

    updated = await regenerate_single_test_case(
        run=run,
        target_case=run["test_cases"][0],
        instruction="Check badge text explicitly.",
        llm_factory=fake.factory,
    )

    assert fake.roles == [("worker", "claude-sonnet-5-5:medium")]
    assert len(fake.prompts) == 2
    assert "- TC-EDGE-01 [edge_boundary] Max cart items" in fake.prompts[0]
    assert "TC-HP-01 [happy_path] Old cart title" not in fake.prompts[0].split("SIBLING TEST CASES")[1]
    assert "Check badge text explicitly." in fake.prompts[0]
    assert "FIX THESE VALIDATION VIOLATIONS:" in fake.prompts[1]
    assert updated == {
        "id": "tc_target",
        "test_id": "TC-HP-01",
        "dimension": "happy_path",
        "title": "Add single item updates cart badge",
        "severity": "high",
        "persona": "standard_user",
        "preconditions": "On catalog page",
        "navigation_goal": "Open catalog and click Add to cart on the first item.",
        "expected_observable_assertion": "Cart badge updates to '1' in the top-right header.",
        "source_req_ids": ["REQ-CART-01"],
        "approved": False,
        "review_note": "",
    }


async def test_regenerate_single_test_case_raises_after_failed_retry() -> None:
    run = {
        "target_url": "https://shop.example.test",
        "model_pairing": {"provider": "claude_code"},
        "requirements": [{"req_id": "REQ-1", "title": "Login", "source": "pasted", "excerpt": "Login"}],
        "test_cases": [],
    }
    target = {
        "id": "tc_1",
        "test_id": "TC-HP-01",
        "dimension": "happy_path",
        "title": "Login check",
        "navigation_goal": "Log in on the main form.",
        "expected_observable_assertion": "Dashboard appears.",
        "source_req_ids": ["REQ-1"],
        "approved": True,
    }
    still_bad = CaseDraft(
        test_id="TC-HP-01",
        dimension="happy_path",
        title="Login check",
        navigation_goal="Submit login form.",
        expected_observable_assertion="login succeeds",
        source_req_ids=["REQ-1"],
    )
    fake = _FakeRegenLLM([still_bad, still_bad])

    with pytest.raises(ValueError, match="failed sanity checks"):
        await regenerate_single_test_case(run=run, target_case=target, llm_factory=fake.factory)
    assert len(fake.prompts) == 2
