# Agent instructions
Before any work, read context/STATE.md (lines 1-60; local only, gitignored; skip the context/ steps if absent). Read context/PROJECT.md and context/OUTPUT.md only when the task needs scope, commands or output format.
Before changing a design choice, read only the relevant section or last 40 lines of context/DECISIONS.md (do not load the whole file).

## Rules
- Keep `context/` out of git (it is in `.gitignore`); never `git add` it.
- Commits and PRs carry only the user's git identity: no `Co-Authored-By: Claude` trailer and no "Generated with Claude Code" line.
- Use only synthetic or public requirement documents in the repository; never ingest, copy, or reference proprietary company materials.
- Build the Playwright Browser Agent loop (`Observe -> Decide -> Act -> Verify`) from scratch; do not wrap high-level browser agent libraries such as `browser-use`.
- Route all LLM calls through local subscription CLIs (`claude_code` via `claude -p` or `agy` via `agy -p`) with configurable per-role model pairing; do not require paid API keys or Docker.
- Keep the LangGraph test-generation pipeline slim and readable, and surface live agent execution in a Swarm-style visualizer.
- Allow parallel Playwright browser test execution against either the built-in SauceDemo demo preset or any user-supplied target URL.
- Enforce Browser Agent safety limits on every run: max step budget (default `15`, per-run override up to a hard ceiling of `40`), state-action loop detection, per-run dynamic host allowlist locked to the target URL origin (plus explicit user-allowed hosts), no real payment interactions, `<untrusted_page_data>` prompt-injection delimiters, and `[REDACTED]` password masking.
- Compute SIT Sign-Off verdicts (`GO`, `CONDITIONAL_GO`, `NO_GO`) and the Requirement Traceability Matrix deterministically from real execution artifacts; never let an LLM fabricate test results.

## Gotchas (verified)
- Python is `.venv/Scripts/python.exe` (not on PATH). `./start.ps1` runs the backend without reload: restart it after backend edits.
- Claude model ids are pinned to 5.5 (`claude-sonnet-5-5`, `claude-opus-5-5`, `claude-haiku-5-5`); effort is a `:level` suffix turned into `--effort`. agy encodes effort in the name (`gemini-4-neon-high`). Recommended mixes = `default_models` in `backend/app/core/config.py`.
- Frontend CSS: put custom classes in `@layer components` in `app/globals.css`; unlayered CSS beats Tailwind 4 utilities.
- Keep overlays (drawers, backdrops, `aria-live` regions) outside the `.app` grid; extra grid children add rows that shrink the app height.
- Return focus to a control inside an `inert` region in an effect after the overlay closes, not in the close handler.
- React Compiler lint forbids setState directly in effects: read URL hash / `matchMedia` with `useSyncExternalStore`.
- UI text goes through `useI18n()` (`frontend/lib/i18n`): add each key to `messages/<domain>.ts` in both `en` and `id`, then run `npm run i18n:check`. Backend-bound data and LLM prompts stay English.
- Verify UI changes with headless Playwright from the venv (light/dark at 390/1440/1920, no console errors, no horizontal scroll) before reporting done.

## Keep context current
After each finished task, update context/STATE.md before starting the next one. Keep it under 60 lines and 4 KB.
When the user states a lasting rule, add it under Rules right away.
Log design choices in context/DECISIONS.md.
Never write passwords, API keys, tokens or personal data into these files.
