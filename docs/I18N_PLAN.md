# BugHive — Bahasa Indonesia Language Switcher Plan (`EN / ID`)

> **Status:** `COMPLETED` (PRs #18–#20, 2026-12-16)

## Goal Description

Add a fast, strictly typed **English (`en`) / Bahasa Indonesia (`id`) language switcher** to the BugHive frontend UI so Indonesian QA and engineering teams can operate the entire SIT workspace comfortably in natural Bahasa Indonesia, with zero runtime dependencies, zero backend contract changes, and instant switching without page reload.

### Agreed Design Decisions (from `/grill-me`)

| # | Decision Area | Agreed Choice |
|---|---|---|
| 1 | **Scope** | **Frontend UI only** — all menus, headings, descriptions, buttons, modals, tooltips, empty states, and status badges support `EN` / `ID`. Backend APIs, LLM-generated outputs (test cases, AI Flow, Sign-Off narrative), demo `sampleSpec` text, and exported deliverables (`.xlsx`, `.docx`, `.pdf`, `.md`) remain untouched. |
| 2 | **Switcher Placement** | **Topbar (next to the `Hive` button)** as a compact `EN \| ID` control, **synced** with a **Language** row (`English \| Bahasa Indonesia`) under **Settings → Appearance** (right below `Theme`). |
| 3 | **Default & Persistence** | Default **`en`**, persisted in `localStorage` under `qa.lang` (extending `prefs` in `frontend/components/ui.tsx`), synced across tabs via the `storage` event, and reflected on `<html lang="en\|id">`. |
| 4 | **Translation Style** | **Natural Bahasa Indonesia + standard English QA/tech terms** (no stiff literal translations). |
| 5 | **Workflow Steps & Status Badges** | **5 Sidebar step names stay English** (`Scope`, `Generate`, `Review`, `Execute`, `Sign-Off`); **Verdicts stay baku** (`GO`, `CONDITIONAL GO`, `NO-GO`). All page content, buttons, hints, modals, and status/severity badges translate to natural Indonesian (`Berjalan / Lulus / Gagal / Terblokir / Belum dijalankan`, `Kritis / Tinggi / Sedang / Rendah`). |
| 6 | **Frontend i18n Architecture** | **Custom lightweight typed i18n (zero dependency)** under `frontend/lib/i18n/` using `useSyncExternalStore` + compile-time TypeScript key-parity checking (`Record<MessageKey, string>`). |
| 7 | **Plan Deliverable** | Saved in repo at `docs/I18N_PLAN.md` (alongside `docs/ENTERPRISE_SIT_PLAN.md`) and presented as a reviewable plan artifact. |
| 8 | **API Error Messages** | **Backend API `detail` errors stay in English** — error details returned by FastAPI pass through as-is; frontend-originated error banners, `window.confirm` prompts, and CLI/Qdrant offline hints translate to Bahasa Indonesia. |

---

## User Review Required

> [!NOTE]
> **Implemented as proposed:**
> - **LLM regeneration instructions & demo specs stay English:** In [page.tsx](file:///d:/PROJECTS/BugHive/frontend/app/page.tsx), the 4 quick-preset buttons in the Regenerate modal get translated button labels (e.g., `"Perketat assertion"`), while the underlying `instruction` prompt sent to the LLM stays English. Similarly, `PRESETS[*].hint` translates in the UI, while `PRESETS[*].sampleSpec` stays English because the demo target sites (`SauceDemo`, `Toolshop`, `UI Playground`) are in English.

---

## Architecture & Data Flow

```mermaid
flowchart LR
    LS["localStorage ('qa.lang')"] <--> Store["lib/i18n/store.ts\n(useSyncExternalStore\n+ cross-tab storage event)"]
    PrePaint["layout.tsx inline script\n(sets html lang before paint)"] -.-> LS
    Store --> Hook["useI18n() hook\nlocale, setLocale, t, intlLocale"]
    Dict["lib/i18n/messages/*\n(split EN & ID dictionaries\ncompile-time key parity)"] --> Hook
    Hook --> Topbar["Topbar LanguageSwitcher\n(EN | ID next to Hive)"]
    Hook --> Settings["Settings > Appearance\n(English | Bahasa Indonesia)"]
    Hook --> Pages["Sidebar, Steps 1-5,\nImportModal, Hive, ui.tsx"]
    Store --> HtmlLang["document.documentElement.lang"]
```

### Why `useSyncExternalStore` + Zero-Dependency Dictionaries
- Matches BugHive's zero-third-party-UI-dependency frontend ([package.json](file:///d:/PROJECTS/BugHive/frontend/package.json) only has `next`, `react`, `react-dom`).
- Complies with React Compiler ESLint rules (no `setState` directly inside `useEffect`, matching the verified pattern in `AGENTS.md` used for `hashchange` and `matchMedia`).
- **Zero SSR hydration mismatch:** `getServerSnapshot` always returns `"en"` (matching SSR `<html lang="en">`), then switches cleanly on client hydration when `qa.lang === "id"`.
- **Compile-time parity safety:** `type MessageKey = keyof typeof EN_MESSAGES` and `const ID_MESSAGES: Record<MessageKey, string>` ensure `tsc --noEmit` fails immediately if any key is missing or misspelled in either locale.

---

## Bahasa Indonesia Glossary & Style Guide

All translations must follow this glossary consistently across every component:

### Terms Kept in English (Standard QA / Tech Vocabulary)
- Brand & shell landmarks: `BugHive`, `Hive`, `Scope`, `Generate`, `Review`, `Execute`, `Sign-Off`
- Verdicts: `GO`, `CONDITIONAL GO`, `NO-GO`
- QA & engineering nouns: `Test Case`, `Run`, `RTM`, `SIT`, `Precondition`, `Assertion`, `Persona`, `Story`, `AI Flow`, `Endpoint`, `Payload`, `Header`, `Query`, `Screenshot`, `Token`, `Prompt`, `Provider`, `Model`, `Effort`, `DSN`, `API`, `DB`, `SQL`, `CSV`, `Excel`, `Google Sheets`, `Google Drive`, `Jira`, `PDF`, `URL`, `CLI`, `PATH`, `OAuth`, `Fixture`, `Severity`, `Evidence`, `Interrupted`, `Undo`, `Redo`, `Collapse`, `Expand`

### Standardized Translations

| English | Bahasa Indonesia |
|---|---|
| `New run` | `Run baru` |
| `Runs` | `Daftar run` |
| `Settings` | `Pengaturan` |
| `Appearance` / `Theme` / `Language` | `Tampilan` / `Tema` / `Bahasa` |
| `System` / `Light` / `Dark` | `Sistem` / `Terang` / `Gelap` |
| `Save` / `Cancel` / `Close` / `Delete` / `Clear` | `Simpan` / `Batal` / `Tutup` / `Hapus` / `Bersihkan` |
| `Running` / `Passed` / `Failed` / `Blocked` / `Not run` | `Berjalan` / `Lulus` / `Gagal` / `Terblokir` / `Belum dijalankan` |
| `Critical` / `High` / `Medium` / `Low` | `Kritis` / `Tinggi` / `Sedang` / `Rendah` |
| `Draft` / `Review` / `Tested` / `Signed off` | `Draf` / `Tinjau` / `Sudah diuji` / `Sudah Sign-Off` |
| `Waiting` / `Working` / `Revising` / `Done` / `Stopped` | `Menunggu` / `Bekerja` / `Revisi` / `Selesai` / `Dihentikan` |
| `Approve` / `Approved` / `Unapproved` | `Setujui` / `Disetujui` / `Belum disetujui` |
| `Import` / `Export` / `Download` / `Upload` | `Impor` / `Ekspor` / `Unduh` / `Unggah` |
| `Sequential` / `Parallel` | `Berurutan` / `Paralel` |
| `Read-only mode` | `Mode baca-saja (Read-only)` |
| `Live` (badge) | `Aktif` |

> [!TIP]
> **Indonesian pluralization rule:** Bahasa Indonesia does not append `-s` for plurals (e.g., `1 test case`, `5 test case`; `1 hasil`, `6 hasil`). Never render awkward `test case(s)` or `dokumen(s)` in Indonesian—use clean `{count} test case` templates, and only apply singular/plural branching in English where needed.

---

## Proposed Changes

Implementation is structured into 4 incremental milestones (dependencies first).

---

### Milestone 1 — Core i18n Engine, Switcher UI, Shell & Settings (`COMPLETED`)

> **Shipped:** engine lives in one file, `frontend/lib/i18n/index.ts` (store + `useI18n()` + `formatMessage`; `types.ts`/`store.ts` were folded in). `useI18n()` also returns `tr(key, nodes)` for messages with inline `<code>`/`<b>` parts. Instead of a `focusKey` prop, `PageFrame` now scrolls/focuses on mount only (every page remounts per route), so renaming the title on a language switch never moves focus. Domain dictionaries so far: `common.ts`, `shell.ts`, `settings.ts`. Verified: `tsc --noEmit`, `npm run lint`, `npm run build` clean; headless Playwright on `#/settings` and `#/new` in en/id × light/dark × 390/1440/1920 with 0 console errors and 0 horizontal overflow; topbar `ID` ↔ Settings `Bahasa Indonesia` stay synced, focus stays on the switch, choice survives reload.

#### [NEW] `frontend/lib/i18n/types.ts`
- Define `Locale = "en" | "id"`, `MessageParams = Record<string, string | number>`, and `isLocale(v: unknown): v is Locale`.

#### [NEW] `frontend/lib/i18n/store.ts`
- Implement external store compatible with React 19 `useSyncExternalStore`:
  - `getLocaleSnapshot(): Locale` — reads `prefs.get("qa.lang")`, returns `"id"` if `"id"`, else `"en"`.
  - `getLocaleServerSnapshot(): Locale` — always returns `"en"`.
  - `subscribeLocale(listener: () => void)` — listens to both a module-local listener `Set` and `window.addEventListener("storage", ...)` (filtered to `e.key === "qa.lang"`).
  - `setLocale(next: Locale)` — writes `prefs.set("qa.lang", next)`, updates `document.documentElement.lang = next`, notifies all subscribers.

#### [NEW] `frontend/lib/i18n/messages/` (split per-domain dictionaries)
Keep every dictionary module small (~80–220 lines) and strictly typed:
- `common.ts` — shared actions, status/severity/RTM/verdict labels, `PageFrame` & `Screenshot` strings, confirm dialogs.
- `shell.ts` — `Sidebar.tsx` labels/health hints, `page.tsx` topbar, lock reasons, Regenerate modal.
- `settings.ts` — `Settings.tsx` & `ModelPairingPicker.tsx`.
- `scopeGenerate.ts` — `NewRun.tsx`, `Scope.tsx`, `Generate.tsx`, `presets.ts` hints.
- `review.ts` — `Review.tsx`.
- `execute.ts` — `Execute.tsx`.
- `signoff.ts` — `Signoff.tsx`.
- `importModal.ts` — `ImportTestCasesModal.tsx`.
- `hive.ts` — `Hive.tsx` & `HiveDrawer.tsx`.

Each domain file exports `en` (with `as const`) and `id: Record<keyof typeof en, string>`, catching missing keys right inside each domain module.

#### [NEW] `frontend/lib/i18n/index.ts`
- Merge all domain dictionaries into `EN_MESSAGES` and `ID_MESSAGES: Record<MessageKey, string>`.
- Export `formatMessage(locale, key, params?)` replacing `{param}` tokens cleanly.
- Export `useI18n()` returning `{ locale, setLocale, t, intlLocale }` where `intlLocale = locale === "id" ? "id-ID" : "en-US"`.

#### [MODIFY] [layout.tsx](file:///d:/PROJECTS/BugHive/frontend/app/layout.tsx)
- Extend the pre-paint inline script (`THEME_SCRIPT` → `INIT_SCRIPT`) to apply saved `qa.lang` to `document.documentElement.lang` before first paint:
  ```ts
  const INIT_SCRIPT = `try{var t=localStorage.getItem("qa.theme");if(t==="light"||t==="dark")document.documentElement.dataset.theme=t;var l=localStorage.getItem("qa.lang");if(l==="en"||l==="id")document.documentElement.lang=l}catch(e){}`;
  ```

#### [MODIFY] [globals.css](file:///d:/PROJECTS/BugHive/frontend/app/globals.css)
- Inside `@layer components` (required by Tailwind 4 specificity rules), add compact topbar switcher styles so `EN | ID` fits cleanly next to `Hive` on both desktop and `390px` mobile:
  ```css
  .seg.sm { padding: 2px; border-radius: 8px; flex-wrap: nowrap; }
  .seg.sm button { min-height: 28px; padding: 3px 8px; font-size: 12.5px; line-height: 1.2; }
  ```

#### [MODIFY] [ui.tsx](file:///d:/PROJECTS/BugHive/frontend/components/ui.tsx)
- Extend `PrefKey` to `"qa.theme" | "qa.lang" | "qa.defaultPairing" | "qa.exportMeta"`.
- **Fix `PageFrame` scroll/focus trap:** Add optional `focusKey?: string` prop (defaulting to `title`) and change the `useEffect` dependency from `[title]` to `[focusKey ?? title]` so toggling language on a page whose `<h1>` changes (`Settings` → `Pengaturan`) does not jump scroll to top or steal focus from the switcher.
- Localize `SeverityBadge`, `OutcomeBadge`, `RtmBadge`, `VERDICT` (keeping `GO / CONDITIONAL GO / NO-GO`), `Screenshot` empty label, and `PageFrame` dismiss-error `aria-label`.
- Export reusable `<LanguageSwitcher compact?: boolean />` built on `<Segmented>` (reusing ARIA `radiogroup` roving tabindex & arrow-key navigation):
  - `compact={true}` (Topbar): `[["en", "EN"], ["id", "ID"]]` with `.seg.sm`.
  - `compact={false}` (Settings): `[["en", "English"], ["id", "Bahasa Indonesia"]]`.

#### [MODIFY] [page.tsx](file:///d:/PROJECTS/BugHive/frontend/app/page.tsx)
- Place `<LanguageSwitcher compact />` in `.top .wrap` right before the `Hive` button inside `<div className="ml-auto flex shrink-0 items-center gap-2">` (removing `ml-auto` from `Hive` and adding `min-w-0` on the breadcrumb container so it truncates cleanly at `390px`).
- Localize `LOCK_WHY`, `REGEN_PRESETS` button labels (keeping LLM `instruction` English), breadcrumbs (`Settings` / `New run`; step names stay `Scope / Generate / Review / Execute / Sign-Off`), `window.confirm` prompts, Regenerate modal UI, and ARIA labels/announcements.

#### [MODIFY] [Sidebar.tsx](file:///d:/PROJECTS/BugHive/frontend/components/Sidebar.tsx)
- Localize `New run`, `Runs`, `No runs yet.`, run status labels (`Generating…`, `Running…`, `Signed off`, `Tested`, `Review`, `Draft`), `Settings`, `Checking services…`, CLI/Qdrant health hint messages & `aria-label`, and `, done` screen-reader suffix.
- Keep the 5 workflow step titles (`Scope`, `Generate`, `Review`, `Execute`, `Sign-Off`) in English.

#### [MODIFY] [Settings.tsx](file:///d:/PROJECTS/BugHive/frontend/components/steps/Settings.tsx) & [ModelPairingPicker.tsx](file:///d:/PROJECTS/BugHive/frontend/components/ModelPairingPicker.tsx)
- Add **Language** row under **Appearance** right below **Theme** using `<LanguageSwitcher />` (synced automatically with Topbar via the store).
- Localize all Settings sections (Appearance, Default models, Google Drive & Sheets, Database verification profiles, Site memory, Knowledge base) and `ModelPairingPicker` (`Provider`, `Effort`, roles, agy warning).
- Pass `focusKey="settings"` to `PageFrame`.

---

### Milestone 2 — Workflow Steps 1–3 & Import Modal (`COMPLETED`)

> **Shipped:** dictionaries `scopeGenerate.ts`, `review.ts`, `importModal.ts`; presets carry a `hintKey` (spec/title/url/personas unchanged). Data saved to the backend (default titles like "New test case", "(copy)", "Imported PRD") stays English. `npm run i18n:check` audits every dictionary (non-empty, same `{placeholders}`, no "(s)" in Indonesian). Verified: tsc, lint, build, `i18n:check` clean; headless Playwright en/id × light/dark × 390/1440/1920 on steps 1–3 and the Import modal, 0 console errors, no horizontal overflow.

#### [MODIFY] [presets.ts](file:///d:/PROJECTS/BugHive/frontend/lib/presets.ts)
- Add `hintKey` (or localized hint helper) so preset descriptions translate in `NewRun.tsx` and `Scope.tsx` while `sampleSpec`, `defaultTitle`, `url`, and `personas` remain unchanged.

#### [MODIFY] [NewRun.tsx](file:///d:/PROJECTS/BugHive/frontend/components/steps/NewRun.tsx)
- Localize title, lede, form labels/hints/placeholders, buttons, loading note; pass `focusKey="new"`.

#### [MODIFY] [Scope.tsx](file:///d:/PROJECTS/BugHive/frontend/components/steps/Scope.tsx)
- Localize step label (`Langkah 1 dari 5`), lede, spec/PDF/Jira/RAG panels, model resync banner (`Use Settings defaults`), delete run button, autosave status (`Menyimpan…` / `Tersimpan`), and bottom bar actions; pass `focusKey="step-1"`.

#### [MODIFY] [Generate.tsx](file:///d:/PROJECTS/BugHive/frontend/components/steps/Generate.tsx)
- Localize step label (`Langkah 2 dari 5`), lede, direct-import info banner, empty state, elapsed/agent progress counters, `Watch in the Hive`, agent status pills (`Selesai`, `Gagal`, `Revisi`, `Bekerja`, `Dihentikan`, `Menunggu`), and bottom bar; pass `focusKey="step-2"`.

#### [MODIFY] [Review.tsx](file:///d:/PROJECTS/BugHive/frontend/components/steps/Review.tsx)
- Localize step label (`Langkah 3 dari 5`), lede, toolbar actions (Approve all, Add case, Import, Export Excel/CSV, Undo/Redo, filter/search), coverage summary, QA reviewer `SpecNote` callouts, inline test case editor fields, and bottom bar; pass `focusKey="step-3"`.

#### [MODIFY] [ImportTestCasesModal.tsx](file:///d:/PROJECTS/BugHive/frontend/components/ImportTestCasesModal.tsx)
- Localize modal header, source tabs (Upload file / Google Drive), dropzone copy, Drive search & locale-formatted dates (`toLocaleDateString(intlLocale, ...)`), worksheet selector, column mapping UI, preview table headers, **"Uncheck test cases already marked Passed"** toggle, DB/API validation notices, and commit actions.

---

### Milestone 3 — Workflow Steps 4–5 & Swarm Hive Visualizer (`COMPLETED`)

> **Shipped:** dictionaries `execute.ts`, `signoff.ts`, `hive.ts`. Category groups in Execute are keyed by raw dimension ids (labels translate at render), so selections survive a language switch. Backend/LLM text (flow disclaimer from the API, report narrative, defects, agent roles and stream messages) is shown as received; verdict labels stay English. Times and dates use the active locale. Verified: tsc, lint, build, `i18n:check` (805 keys) clean; headless Playwright en/id × light/dark × 390/1440/1920 on steps 4–5 and the Hive drawer, 0 console errors, no horizontal overflow.

#### [MODIFY] [Execute.tsx](file:///d:/PROJECTS/BugHive/frontend/components/steps/Execute.tsx)
- Localize step label (`Langkah 4 dari 5`), lede, 4-mode selective execution picker (`Semua` / `Per Story` / `Per Kategori` / `AI Flow`), category facet pills, quick status filters, AI Flow token disclaimer banner & automability triage badges (`Siap UI`, `Perlu DB`, `Multi-Role`, `Tinjau Manual`), execution settings (order, stop-on-failure, read-only guard, step budget, parallel runners, PII blur, full-page screenshots, ignore HTTPS errors), multi-role login table, fixtures upload, DB verification section, live progress bar & token estimates, and execution evidence viewer; pass `focusKey="step-4"`.

#### [MODIFY] [Signoff.tsx](file:///d:/PROJECTS/BugHive/frontend/components/steps/Signoff.tsx)
- Localize step label (`Langkah 5 dari 5`), lede, verdict card subtitle (keeping `GO / CONDITIONAL GO / NO-GO`), summary metric tiles, Executive Summary & Release Risk headings, RTM table headers, Defect Report cards, Coverage Gaps section, Model Usage card (phases + top 5 costliest tests), Deliverables export section and export metadata form; pass `focusKey="step-5"`.

#### [MODIFY] [Hive.tsx](file:///d:/PROJECTS/BugHive/frontend/components/Hive.tsx) & [HiveDrawer.tsx](file:///d:/PROJECTS/BugHive/frontend/components/HiveDrawer.tsx)
- Localize SVG hive labels (`Menunggu`, `Bekerja`, `Selesai`, `Gagal`), replay bar ARIA labels & `Live` button, SVG `aria-label`, drawer header (`Swarm Hive`), `Aktivitas`, empty states, and `toLocaleTimeString(intlLocale)`.

---

### Milestone 4 — Docs & Project Context Update (`COMPLETED`)

#### [MODIFY] [I18N_PLAN.md](file:///d:/PROJECTS/BugHive/docs/I18N_PLAN.md)
- Update milestone statuses to `COMPLETED` with real verification outputs.

#### [MODIFY] `context/DECISIONS.md` & `context/STATE.md` (local only, gitignored)
- Log the zero-dependency typed frontend i18n architecture decision and update project state (never `git add context/`).

---

## Pitfalls & Risks Addressed Upfront

1. **`PageFrame` scroll/focus jump on language switch:** Fixed via `focusKey` prop on `PageFrame` so changing `title` from `"Settings"` to `"Pengaturan"` never hijacks keyboard focus or resets scroll position.
2. **React Compiler ESLint & SSR Hydration:** Reading `localStorage` via `useSyncExternalStore` with `getServerSnapshot = () => "en"` avoids both hydration warnings and disallowed `setState`-in-`useEffect` calls.
3. **Tailwind 4 specificity:** All custom CSS (`.seg.sm`) stays inside `@layer components` in `frontend/app/globals.css`.
4. **Indonesian text expansion (~15–25% longer than English):** Checked explicitly in tight grids (`.top`, `.row`, `.tc`, `.stats`, `.tbl`, `.sel-card-head`) at `390px`, `1440px`, and `1920px`.
5. **Backend contract preservation:** Internal enums (`happy_path`, `ui_ready`, `test_passed`, `GO`, `NO_GO`), LLM prompts, and exported report schemas are never translated—only their frontend display labels.

---

## Verification Plan

### Automated Checks
1. **TypeScript strict check & compile-time key parity:**
   ```powershell
   cd d:\PROJECTS\BugHive\frontend
   npx tsc --noEmit
   ```
   Must pass with 0 errors (guarantees every `en` key exists in `id`).
2. **ESLint & Production Build:**
   ```powershell
   cd d:\PROJECTS\BugHive\frontend
   npm run lint
   npm run build
   ```
   Must pass with 0 warnings/errors.
3. **Dictionary placeholder & completeness audit:**
   Run a quick Node/TypeScript verification check ensuring every key in `EN_MESSAGES` and `ID_MESSAGES` is non-empty and has identical `{placeholder}` parameter names.
4. **Headless Playwright UI Verification (`.venv\Scripts\python.exe`):**
   - Start `./start.ps1` (FastAPI `:8000` + Next.js `:3000`).
   - Verify across **both locales** (`en`, `id`) × **both themes** (`light`, `dark`) × **3 viewports** (`390×844`, `1440×900`, `1920×1080`) on `#/new`, `#/settings`, `#/run/<id>/1`..`5`, `HiveDrawer`, and `ImportTestCasesModal`:
     - Clicking topbar `ID` updates headings/buttons/badges immediately without scroll jump or focus loss, sets `<html lang="id">`, and saves `localStorage["qa.lang"] === "id"`.
     - Settings → Appearance (`Tampilan → Bahasa`) stays synced with Topbar in both directions.
     - Reloading retains `qa.lang === "id"` with zero hydration warnings.
     - Zero console errors, zero uncaught page errors, and zero horizontal overflow (`document.documentElement.scrollWidth <= window.innerWidth`).

### Manual Verification
- Open `http://localhost:3000`, toggle `EN | ID` in the topbar across `New run`, `Settings`, `Scope`, `Generate`, `Review`, `Execute`, `Sign-Off`, `Hive` drawer, and `Import` modal.
- Confirm natural Indonesian phrasing, 5 sidebar steps still labeled `Scope / Generate / Review / Execute / Sign-Off`, verdicts still `GO / CONDITIONAL GO / NO-GO`, and exported Excel/Word/PDF files remain unaffected.