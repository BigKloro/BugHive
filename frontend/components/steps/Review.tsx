"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Requirement, Severity, SpecNote, SpecNoteKind, TestCase, TestCaseInput } from "@/types/api";
import { useHistory } from "@/lib/useHistory";
import { BarNote, Icon, PageFrame, SeverityBadge } from "@/components/ui";

const SEVERITIES: Severity[] = ["critical", "high", "medium", "low"];
const NOTE_KINDS: ReadonlyArray<readonly [SpecNoteKind, string]> = [
  ["assumption", "Assumption"],
  ["ambiguity", "Ambiguity"],
  ["correction", "Correction"],
  ["source", "Source"],
];
const DIM_LABELS: Record<string, string> = {
  happy_path: "Happy path",
  edge_boundary: "Edge / boundary",
  negative_auth: "Negative / auth",
  manual: "Manual",
  imported: "Imported",
};

type Draft = TestCaseInput & { key: string };

const toDraft = (tc: TestCase): Draft => ({ ...tc, key: tc.id });

function blankCase(key: string, reqId?: string): Draft {
  return {
    key,
    dimension: "manual",
    title: "New test case",
    severity: "medium",
    persona: "standard_user",
    preconditions: "",
    navigation_goal: "",
    expected_observable_assertion: "",
    source_req_ids: reqId ? [reqId] : [],
    approved: true,
    review_note: "",
  };
}

function problemOf(c: Draft): string | null {
  if (!c.title.trim()) return "Title is required.";
  if (c.navigation_goal.trim().length < 5) return "Goal needs at least 5 characters.";
  if (c.expected_observable_assertion.trim().length < 5) return "Expected result needs at least 5 characters.";
  return null;
}

const toPayload = (drafts: Draft[]): TestCaseInput[] =>
  drafts.map((d) => {
    const tc: TestCaseInput & { key?: string } = {
      ...d,
      source_req_ids: d.source_req_ids.map((s) => s.trim()).filter(Boolean),
    };
    delete tc.key;
    return tc;
  });

interface Props {
  testCases: TestCase[];
  requirements: Requirement[];
  specNotes: SpecNote[];
  locked: boolean;
  regeneratingId: string | null;
  exportingFormat: "xlsx" | "csv" | null;
  error: string | null;
  onDismissError: () => void;
  onSave: (cases: TestCaseInput[]) => Promise<TestCase[] | null>;
  onPatchNotes: (notes: SpecNote[]) => Promise<boolean>;
  onRequestRegenerate: (tc: TestCase) => void;
  onExportSheet: (format: "xlsx" | "csv") => Promise<void> | void;
  onOpenImport: () => void;
  onContinue: () => void;
}

export default function Review({
  testCases,
  requirements,
  specNotes,
  locked,
  regeneratingId,
  exportingFormat,
  error,
  onDismissError,
  onSave,
  onPatchNotes,
  onRequestRegenerate,
  onExportSheet,
  onOpenImport,
  onContinue,
}: Props) {
  const history = useHistory<Draft[]>(() => testCases.map(toDraft));
  const drafts = history.value;

  const [open, setOpen] = useState<string | null>(null);
  const [flashKey, setFlashKey] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [dim, setDim] = useState<string>("all");
  const [sev, setSev] = useState<Severity | "all">("all");
  const [req, setReq] = useState<string>("all");
  const [deletedBanner, setDeletedBanner] = useState<string | null>(null);
  const [save, setSave] = useState<"saved" | "pending" | "saving" | "invalid" | "error">("saved");

  // Spec notes local state + debounced autosave
  const [notes, setNotes] = useState<SpecNote[]>(() => specNotes);
  const [notesSave, setNotesSave] = useState<"saved" | "saving" | "error">("saved");
  const notesRef = useRef(notes);
  const notesTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const version = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latest = useRef(drafts);
  const seqRef = useRef(0);

  const flush = useCallback(async (): Promise<boolean> => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    const current = latest.current;
    if (current.some(problemOf)) {
      setSave("invalid");
      return false;
    }
    const v = version.current;
    setSave("saving");
    const saved = await onSave(toPayload(current));
    if (!saved) {
      setSave("error");
      return false;
    }
    if (version.current === v && saved.length === current.length) {
      const merged = saved.map((tc, i) => ({ ...tc, key: current[i].key }));
      latest.current = merged;
      history.reset(merged, true);
      setSave("saved");
    }
    return true;
  }, [history, onSave]);

  const flushRef = useRef(flush);
  const flushNotes = useCallback(async () => {
    if (notesTimer.current) clearTimeout(notesTimer.current);
    notesTimer.current = null;
    setNotesSave("saving");
    const ok = await onPatchNotes(notesRef.current.filter((n) => n.label.trim() || n.detail.trim()));
    setNotesSave(ok ? "saved" : "error");
  }, [onPatchNotes]);
  const flushNotesRef = useRef(flushNotes);

  useEffect(() => {
    flushRef.current = flush;
    flushNotesRef.current = flushNotes;
  });

  useEffect(
    () => () => {
      if (timer.current) void flushRef.current();
      if (notesTimer.current) void flushNotesRef.current();
    },
    [],
  );

  const scheduleSave = useCallback((next: Draft[]) => {
    latest.current = next;
    version.current += 1;
    setSave("pending");
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => void flushRef.current(), 800);
  }, []);

  const commit = useCallback(
    (next: Draft[], coalesceKey?: string) => {
      history.set(next, coalesceKey);
      setDeletedBanner(null);
      scheduleSave(next);
    },
    [history, scheduleSave],
  );

  const handleUndo = useCallback(() => {
    if (locked) return;
    const prev = history.undo();
    if (!prev) return;
    setDeletedBanner(null);
    scheduleSave(prev);
  }, [history, locked, scheduleSave]);

  const handleRedo = useCallback(() => {
    if (locked) return;
    const next = history.redo();
    if (!next) return;
    setDeletedBanner(null);
    scheduleSave(next);
  }, [history, locked, scheduleSave]);

  // Keyboard shortcuts: Ctrl+Z / Ctrl+Shift+Z (skipped inside text inputs/selects)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (locked) return;
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      const target = e.target as HTMLElement | null;
      const tag = target?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || target?.isContentEditable) return;
      const key = e.key.toLowerCase();
      if (key === "z" && !e.shiftKey) {
        if (!history.canUndo) return;
        e.preventDefault();
        handleUndo();
      } else if ((key === "z" && e.shiftKey) || key === "y") {
        if (!history.canRedo) return;
        e.preventDefault();
        handleRedo();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [handleRedo, handleUndo, history.canRedo, history.canUndo, locked]);

  const update = (key: string, patch: Partial<Draft>, fieldKey?: string) =>
    commit(
      drafts.map((d) => (d.key === key ? { ...d, ...patch } : d)),
      fieldKey ? `${key}:${fieldKey}` : undefined,
    );

  const remove = (key: string) => {
    const target = drafts.find((d) => d.key === key);
    if (!target) return;
    if (open === key) setOpen(null);
    const next = drafts.filter((d) => d.key !== key);
    history.set(next);
    setDeletedBanner(target.test_id ?? (target.title || "test case"));
    scheduleSave(next);
  };

  const duplicate = (idx: number) => {
    const src = drafts[idx];
    if (!src) return;
    seqRef.current += 1;
    const copy: Draft = {
      ...src,
      key: `new-${seqRef.current}`,
      id: undefined,
      test_id: undefined,
      title: `${src.title} (copy)`,
      review_note: "",
    };
    const next = [...drafts];
    next.splice(idx + 1, 0, copy);
    setOpen(copy.key);
    commit(next);
  };

  const move = (idx: number, delta: -1 | 1) => {
    const targetIdx = idx + delta;
    if (targetIdx < 0 || targetIdx >= drafts.length) return;
    const next = [...drafts];
    const [item] = next.splice(idx, 1);
    next.splice(targetIdx, 0, item);
    commit(next);
  };

  const add = (reqId?: string) => {
    seqRef.current += 1;
    const c = blankCase(`new-${seqRef.current}`, reqId ?? (req !== "all" ? req : requirements[0]?.req_id));
    setSearch("");
    setDim("all");
    setSev("all");
    setReq("all");
    setOpen(c.key);
    commit([...drafts, c]);
    requestAnimationFrame(() => document.getElementById(`tc-${c.key}`)?.scrollIntoView({ behavior: "smooth", block: "center" }));
  };

  const clearFilters = () => {
    setSearch("");
    setDim("all");
    setSev("all");
    setReq("all");
  };

  const jumpToCase = (key: string) => {
    clearFilters();
    setOpen(key);
    setFlashKey(key);
    setTimeout(() => setFlashKey((cur) => (cur === key ? null : cur)), 1500);
    requestAnimationFrame(() => document.getElementById(`tc-${key}`)?.scrollIntoView({ behavior: "smooth", block: "center" }));
  };

  const updateNotes = (next: SpecNote[], immediate = false) => {
    notesRef.current = next;
    setNotes(next);
    if (notesTimer.current) clearTimeout(notesTimer.current);
    if (immediate) {
      void flushNotesRef.current();
    } else {
      notesTimer.current = setTimeout(() => void flushNotesRef.current(), 600);
    }
  };

  const allReqs = useMemo(
    () => [...new Set([...requirements.map((r) => r.req_id), ...drafts.flatMap((d) => d.source_req_ids)])].filter(Boolean),
    [drafts, requirements],
  );
  const allDims = useMemo(
    () => [...new Set(["happy_path", "edge_boundary", "negative_auth", "manual", ...drafts.map((d) => d.dimension)])].filter(Boolean),
    [drafts],
  );

  const q = search.trim().toLowerCase();
  const isFiltered = Boolean(q) || dim !== "all" || sev !== "all" || req !== "all";
  const visible = drafts.filter((d) => {
    if (dim !== "all" && d.dimension !== dim) return false;
    if (sev !== "all" && d.severity !== sev) return false;
    if (req !== "all" && !d.source_req_ids.includes(req)) return false;
    if (q) {
      const hay = `${d.test_id ?? ""} ${d.title} ${d.navigation_goal} ${d.expected_observable_assertion} ${d.persona} ${d.source_req_ids.join(" ")}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  // Pre-execution requirement coverage calculation
  const coverageRows = useMemo(() => {
    const baseReqs =
      requirements.length > 0
        ? requirements.map((r) => ({ req_id: r.req_id, title: r.title }))
        : allReqs.map((req_id) => ({ req_id, title: req_id }));
    return baseReqs.map((r) => {
      const linked = drafts.filter((d) => d.source_req_ids.includes(r.req_id));
      return { ...r, linked };
    });
  }, [allReqs, drafts, requirements]);

  const uncoveredCount = coverageRows.filter((r) => r.linked.length === 0).length;
  const mixCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    for (const d of drafts) counts[d.dimension] = (counts[d.dimension] ?? 0) + 1;
    return counts;
  }, [drafts]);

  const approved = drafts.filter((d) => d.approved).length;
  const invalid = drafts.find(problemOf);

  const continueNext = async () => {
    if (approved === 0) return;
    if (notesTimer.current) await flushNotes();
    if (await flush()) onContinue();
  };

  const handleOpenImport = async () => {
    if (notesTimer.current) await flushNotes();
    if (timer.current) await flush();
    onOpenImport();
  };

  return (
    <PageFrame
      label="Step 3 of 5"
      title="Review test cases"
      lede="Tick the cases to run. Click a title to edit it. Changes save automatically."
      error={error}
      onDismissError={onDismissError}
      bar={
        <>
          <BarNote id="rev-note">
            {approved === 0 ? (
              "Approve at least one case to continue."
            ) : save === "invalid" && invalid ? (
              <span className="text-warn">
                {invalid.test_id ?? "New case"}: {problemOf(invalid)}
              </span>
            ) : save === "saving" || save === "pending" ? (
              "Saving…"
            ) : save === "error" ? (
              "Not saved. Check the message above."
            ) : (
              <span className="saved">
                <Icon name="check" /> All changes saved
              </span>
            )}
          </BarNote>
          <button
            type="button"
            className="primary"
            aria-disabled={approved === 0 || locked || undefined}
            aria-describedby="rev-note"
            onClick={() => !locked && void continueNext()}
          >
            Save {approved} approved case{approved === 1 ? "" : "s"} and continue
          </button>
        </>
      }
    >
      <div className="toolbar">
        <span className="mr-auto font-medium" aria-live="polite">
          {approved} of {drafts.length} approved
        </span>
        <div className="flex items-center gap-0.5">
          <button
            type="button"
            className="icon-btn"
            aria-label="Undo"
            title="Undo (Ctrl+Z)"
            disabled={locked || !history.canUndo}
            onClick={handleUndo}
          >
            <Icon name="undo" />
          </button>
          <button
            type="button"
            className="icon-btn"
            aria-label="Redo"
            title="Redo (Ctrl+Shift+Z)"
            disabled={locked || !history.canRedo}
            onClick={handleRedo}
          >
            <Icon name="redo" />
          </button>
        </div>
        <span className="toolbar-sep" aria-hidden="true" />
        <button
          type="button"
          className="ghost sm"
          disabled={locked}
          onClick={() => void handleOpenImport()}
        >
          <Icon name="upload" size={14} />
          Import
        </button>
        <button
          type="button"
          className="ghost sm"
          disabled={exportingFormat !== null || drafts.length === 0}
          onClick={() => void onExportSheet("xlsx")}
        >
          <Icon name="sheet" size={14} />
          {exportingFormat === "xlsx" ? "Exporting…" : "Export .xlsx"}
        </button>
        <button
          type="button"
          className="ghost sm"
          disabled={exportingFormat !== null || drafts.length === 0}
          onClick={() => void onExportSheet("csv")}
        >
          <Icon name="download" size={14} />
          {exportingFormat === "csv" ? "Exporting…" : "Export .csv"}
        </button>
        <span className="toolbar-sep" aria-hidden="true" />
        <button type="button" className="ghost sm" disabled={locked} onClick={() => commit(drafts.map((d) => ({ ...d, approved: true })))}>
          Approve all
        </button>
        <button type="button" className="ghost sm" disabled={locked} onClick={() => commit(drafts.map((d) => ({ ...d, approved: false })))}>
          Clear all
        </button>
        <button type="button" className="ghost sm" disabled={locked} onClick={() => add()}>
          <Icon name="plus" size={14} /> Add case
        </button>
      </div>

      <div className="toolbar">
        <input
          type="search"
          className="search-field flex-1"
          aria-label="Search test cases"
          placeholder="Search ID, title, goal, req…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <label className="inline-flex items-center gap-1 text-[13.5px] text-mute">
          Dimension
          <select className="pick" value={dim} onChange={(e) => setDim(e.target.value)}>
            <option value="all">All</option>
            {allDims.map((dm) => (
              <option key={dm} value={dm}>
                {DIM_LABELS[dm] ?? dm}
              </option>
            ))}
          </select>
        </label>
        <label className="inline-flex items-center gap-1 text-[13.5px] text-mute">
          Severity
          <select className="pick" value={sev} onChange={(e) => setSev(e.target.value as Severity | "all")}>
            <option value="all">All</option>
            {SEVERITIES.map((s) => (
              <option key={s} value={s}>
                {s[0].toUpperCase() + s.slice(1)}
              </option>
            ))}
          </select>
        </label>
        <label className="inline-flex items-center gap-1 text-[13.5px] text-mute">
          Requirement
          <select className="pick" value={req} onChange={(e) => setReq(e.target.value)}>
            <option value="all">All</option>
            {allReqs.map((r) => (
              <option key={r}>{r}</option>
            ))}
          </select>
        </label>
        {isFiltered && (
          <button type="button" className="ghost sm" onClick={clearFilters}>
            Clear filters
          </button>
        )}
      </div>

      {coverageRows.length > 0 && (
        <details className="cov-box" open={uncoveredCount > 0}>
          <summary>
            <span>Pre-execution requirement coverage</span>
            <span className="text-[13px] font-normal text-mute">
              {coverageRows.length - uncoveredCount}/{coverageRows.length} covered ·{" "}
              {Object.entries(mixCounts)
                .map(([k, n]) => `${n} ${DIM_LABELS[k] ?? k}`)
                .join(" · ")}
            </span>
            {uncoveredCount > 0 && (
              <span className="pill warn ml-auto">
                <Icon name="warn" size={14} /> {uncoveredCount} uncovered
              </span>
            )}
          </summary>
          <div className="mt-2">
            {coverageRows.map((row) => (
              <div key={row.req_id} className="cov-row">
                <div>
                  <span className="mono">{row.req_id}</span>
                  <div className="text-[13.5px] font-medium">{row.title}</div>
                </div>
                <div className="cov-chips">
                  {row.linked.length > 0 ? (
                    row.linked.map((tc) => (
                      <button
                        key={tc.key}
                        type="button"
                        className="chip-btn"
                        title={tc.title}
                        onClick={() => jumpToCase(tc.key)}
                      >
                        {tc.test_id ?? "New"}
                        {!tc.approved && <span className="text-faint">(off)</span>}
                      </button>
                    ))
                  ) : (
                    <span className="pill warn">
                      <Icon name="warn" size={14} /> No linked cases
                    </span>
                  )}
                </div>
                <div>
                  {row.linked.length === 0 && (
                    <button type="button" className="ghost sm" disabled={locked} onClick={() => add(row.req_id)}>
                      <Icon name="plus" size={14} /> Add case
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        </details>
      )}

      {deletedBanner && (
        <div className="banner info" role="status">
          <span className="flex-1">
            Deleted <span className="mono">{deletedBanner}</span>.
          </span>
          <button type="button" className="ghost sm" onClick={handleUndo}>
            Undo
          </button>
        </div>
      )}

      <div className="rows">
        {visible.length === 0 && <div className="empty">{drafts.length ? "No cases match these filters." : "No test cases. Add one or generate again."}</div>}
        {visible.map((d) => {
          const idx = drafts.findIndex((item) => item.key === d.key);
          const isOpen = open === d.key;
          const id = d.test_id ?? "New";
          const isRegen = Boolean(d.id && regeneratingId === d.id);
          return (
            <div key={d.key} id={`tc-${d.key}`} className={`tc ${flashKey === d.key ? "flash" : ""}`}>
              <label className="ck">
                <input type="checkbox" checked={d.approved} disabled={locked} onChange={(e) => update(d.key, { approved: e.target.checked })} />
                <span className="sr">Approve {id}</span>
              </label>
              <span className="mono">{id}</span>
              <button type="button" className="ttl" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : d.key)}>
                <span>{d.title || "Untitled"}</span>
                {d.source_req_ids.map((r) => (
                  <span key={r} className="tag">
                    {r}
                  </span>
                ))}
                {problemOf(d) && (
                  <span className="pill warn">
                    <Icon name="warn" size={14} /> Needs detail
                  </span>
                )}
              </button>
              <SeverityBadge severity={d.severity} />
              <div className="acts">
                <button
                  type="button"
                  className="icon-btn"
                  aria-label={`Regenerate ${id}`}
                  title={d.id ? "Regenerate with AI" : "Save case before regenerating"}
                  disabled={locked || !d.id || regeneratingId !== null}
                  onClick={() => {
                    if (d.id) onRequestRegenerate(d as TestCase);
                  }}
                >
                  <Icon name={isRegen ? "spin" : "sparkle"} />
                </button>
                <button
                  type="button"
                  className="icon-btn"
                  aria-label={`Duplicate ${id}`}
                  title="Duplicate case"
                  disabled={locked}
                  onClick={() => duplicate(idx)}
                >
                  <Icon name="copy" />
                </button>
                <button
                  type="button"
                  className="icon-btn"
                  aria-label={`Move ${id} up`}
                  title={isFiltered ? "Clear filters to reorder" : "Move up"}
                  disabled={locked || isFiltered || idx <= 0}
                  onClick={() => move(idx, -1)}
                >
                  <Icon name="up" />
                </button>
                <button
                  type="button"
                  className="icon-btn"
                  aria-label={`Move ${id} down`}
                  title={isFiltered ? "Clear filters to reorder" : "Move down"}
                  disabled={locked || isFiltered || idx >= drafts.length - 1}
                  onClick={() => move(idx, 1)}
                >
                  <Icon name="down" />
                </button>
                <button type="button" className="icon-btn" aria-label={`Edit ${id}`} aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : d.key)}>
                  <Icon name="edit" />
                </button>
                <button type="button" className="icon-btn danger" aria-label={`Delete ${id}`} disabled={locked} onClick={() => remove(d.key)}>
                  <Icon name="trash" />
                </button>
              </div>
              {isOpen && (
                <fieldset className="editor" disabled={locked}>
                  <label className="full">
                    Title
                    <input className="field" value={d.title} onChange={(e) => update(d.key, { title: e.target.value }, "title")} />
                  </label>
                  <label>
                    Severity
                    <select className="field" value={d.severity} onChange={(e) => update(d.key, { severity: e.target.value as Severity })}>
                      {SEVERITIES.map((s) => (
                        <option key={s} value={s}>
                          {s[0].toUpperCase() + s.slice(1)}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    Requirements (comma-separated)
                    <input
                      className="field"
                      value={d.source_req_ids.join(", ")}
                      onChange={(e) =>
                        update(
                          d.key,
                          { source_req_ids: e.target.value.split(",").map((s) => s.trimStart()) },
                          "source_req_ids",
                        )
                      }
                    />
                  </label>
                  <label>
                    Persona
                    <input className="field" value={d.persona} onChange={(e) => update(d.key, { persona: e.target.value }, "persona")} />
                  </label>
                  <label>
                    Preconditions
                    <input className="field" value={d.preconditions} onChange={(e) => update(d.key, { preconditions: e.target.value }, "preconditions")} />
                  </label>
                  <label className="full">
                    Goal (what the browser agent does)
                    <textarea
                      className="field"
                      value={d.navigation_goal}
                      onChange={(e) => update(d.key, { navigation_goal: e.target.value }, "navigation_goal")}
                    />
                  </label>
                  <label className="full">
                    Expected result (what it must see)
                    <textarea
                      className="field"
                      value={d.expected_observable_assertion}
                      onChange={(e) => update(d.key, { expected_observable_assertion: e.target.value }, "expected_observable_assertion")}
                    />
                  </label>
                  {d.review_note && <p className="full m-0 text-[13.5px] text-mute">Reviewer: {d.review_note}</p>}
                  <div className="ed-acts">
                    <button type="button" className="primary" onClick={() => setOpen(null)}>
                      Done
                    </button>
                    {problemOf(d) && <span className="text-[13.5px] text-warn">{problemOf(d)}</span>}
                  </div>
                </fieldset>
              )}
            </div>
          );
        })}
      </div>

      <details className="mt-8" open={notes.length > 0}>
        <summary className="flex min-h-9 cursor-pointer items-center gap-2 font-medium text-acc">
          <span>Assumptions &amp; questions for BA ({notes.length})</span>
          {notesSave === "saving" && <span className="text-[13px] font-normal text-mute">Saving…</span>}
          {notesSave === "error" && <span className="text-[13px] font-normal text-bad">Save failed</span>}
        </summary>
        <p className="hint mt-1">
          Recorded by the QA Reviewer or imported from Jira. Included in exported SIT test scripts and sign-off reports.
        </p>
        <div className="rows">
          {notes.length === 0 && <div className="empty">No assumptions or open questions logged yet.</div>}
          {notes.map((n, i) => (
            <div key={i} className="row">
              <div className="grid flex-1 gap-2 sm:grid-cols-[140px_180px_minmax(0,1fr)]">
                <select
                  className="field"
                  aria-label={`Note ${i + 1} type`}
                  disabled={locked}
                  value={n.kind}
                  onChange={(e) => {
                    const next = notes.map((item, idx) => (idx === i ? { ...item, kind: e.target.value as SpecNoteKind } : item));
                    updateNotes(next, true);
                  }}
                >
                  {NOTE_KINDS.map(([k, l]) => (
                    <option key={k} value={k}>
                      {l}
                    </option>
                  ))}
                </select>
                <input
                  className="field"
                  aria-label={`Note ${i + 1} label`}
                  placeholder="Topic / Req ID"
                  disabled={locked}
                  value={n.label}
                  onChange={(e) => {
                    const next = notes.map((item, idx) => (idx === i ? { ...item, label: e.target.value } : item));
                    updateNotes(next);
                  }}
                />
                <input
                  className="field"
                  aria-label={`Note ${i + 1} detail`}
                  placeholder="Clarification needed or assumption made"
                  disabled={locked}
                  value={n.detail}
                  onChange={(e) => {
                    const next = notes.map((item, idx) => (idx === i ? { ...item, detail: e.target.value } : item));
                    updateNotes(next);
                  }}
                />
              </div>
              <button
                type="button"
                className="icon-btn danger"
                aria-label={`Delete note ${i + 1}`}
                disabled={locked}
                onClick={() => updateNotes(notes.filter((_, idx) => idx !== i), true)}
              >
                <Icon name="trash" />
              </button>
            </div>
          ))}
        </div>
        <div className="mt-3">
          <button
            type="button"
            className="ghost sm"
            disabled={locked}
            onClick={() => updateNotes([...notes, { kind: "assumption", label: "", detail: "" }], true)}
          >
            <Icon name="plus" size={14} /> Add note
          </button>
        </div>
      </details>
    </PageFrame>
  );
}
