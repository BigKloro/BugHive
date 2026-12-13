# Expected Deliverables & Quality Bar

- Clean, readable local-first codebase (no Docker, no paid API keys, no fabricated offline benchmark numbers).
- Unified local CLI LLM provider supporting both `claude_code` (`claude -p`) and `agy` (`agy -p`) with configurable per-role model pairing.
- Dual spec input: pasted/uploaded Markdown specs + embedded local Qdrant hybrid RAG search.
- Slim LangGraph `Send` swarm (`spec_analyst -> 3 parallel writers -> qa_reviewer -> max 1 targeted revision`) streaming live events to an Antigravity-Swarm-style visualizer.
- Generalized Playwright browser agent supporting any target URL + built-in SauceDemo preset, parallel execution (1–3 runners), annotated WebP screenshots, and enforced safety guardrails.
- Deterministic, evidence-backed SIT Sign-Off Summary (`GO / CONDITIONAL_GO / NO_GO`, RTM, Defect Log with screenshots, Markdown copy/export).
- All backend pytest tests, ruff lint, and Next.js strict TypeScript lint & production build passing cleanly.
- Clean pruned git history on `main` (single fresh commit).
