# Agent instructions
Before any work, read context/STATE.md. Read context/PROJECT.md and context/OUTPUT.md only when the task needs scope, commands or output format.
Read context/DECISIONS.md before changing a design choice.

## Rules
- Keep `context/` out of git (it is in `.gitignore`); never `git add` it.
- Use only synthetic or public requirement documents in the repository; never ingest, copy, or reference real internship or proprietary company materials.
- Build the Playwright Browser Agent loop (`Observe -> Decide -> Act -> Verify`) from scratch; do not wrap high-level browser agent libraries such as `browser-use`.
- Route all LLM calls through local subscription CLIs (`claude_code` via `claude -p` or `agy` via `agy -p`) with configurable per-role model pairing; do not require paid API keys or Docker.
- Keep the LangGraph test-generation pipeline slim and readable, and surface live agent execution in a Swarm-style visualizer.
- Allow parallel Playwright browser test execution against either the built-in SauceDemo demo preset or any user-supplied target URL.
- Enforce Browser Agent safety limits on every run: max step cap (`15`), state-action loop detection, per-run dynamic host allowlist locked to the target URL origin (plus explicit user-allowed hosts), no real payment interactions, `<untrusted_page_data>` prompt-injection delimiters, and `[REDACTED]` password masking.
- Compute SIT Sign-Off verdicts (`GO`, `CONDITIONAL_GO`, `NO_GO`) and the Requirement Traceability Matrix deterministically from real execution artifacts; never let an LLM fabricate test results.

## Keep context current
After each finished step, update context/STATE.md before starting the next one.
When the user states a lasting rule, add it under Rules right away.
Log design choices in context/DECISIONS.md.
Never write passwords, API keys, tokens or personal data into these files.
