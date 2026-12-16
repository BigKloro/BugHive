"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type {
  ApiCheckSpec,
  ApiJsonOperator,
  ApiMethodFilter,
  DbAssertionType,
  DbCheckSpec,
  DbCompareOperator,
  ExecutionMode,
  Requirement,
  Severity,
  SpecNote,
  SpecNoteKind,
  TestCase,
  TestCaseInput,
} from "@/types/api";
import { useHistory } from "@/lib/useHistory";
import { BarNote, Icon, PageFrame, Segmented, SeverityBadge } from "@/components/ui";
import { plural, useI18n, type MessageKey, type Translate } from "@/lib/i18n";

const SEVERITIES: Severity[] = ["critical", "high", "medium", "low"];
const SEV_LABELS: Record<Severity, MessageKey> = {
  critical: "common.sev.critical",
  high: "common.sev.high",
  medium: "common.sev.medium",
  low: "common.sev.low",
};
const EXEC_MODES: ReadonlyArray<readonly [ExecutionMode, MessageKey]> = [
  ["ui", "review.mode.ui"],
  ["ui_db", "review.mode.uiDb"],
  ["db_only", "review.mode.dbOnly"],
  ["api_only", "review.mode.apiOnly"],
];
const DB_ASSERTION_TYPES: ReadonlyArray<readonly [DbAssertionType, MessageKey]> = [
  ["row_count", "review.db.type.rowCount"],
  ["field_equals", "review.db.type.fieldEquals"],
  ["field_contains", "review.db.type.fieldContains"],
  ["not_null", "review.db.type.notNull"],
  ["no_rows", "review.db.type.noRows"],
];
const DB_OPERATORS: DbCompareOperator[] = [">=", "==", "<=", ">", "<", "!="];
const API_METHODS: ApiMethodFilter[] = ["ANY", "GET", "POST", "PUT", "PATCH", "DELETE"];
const API_OPERATORS: ReadonlyArray<readonly [ApiJsonOperator, MessageKey]> = [
  ["equals", "review.api.op.equals"],
  ["contains", "review.api.op.contains"],
  ["exists", "review.api.op.exists"],
  ["not_exists", "review.api.op.notExists"],
  ["not_null", "review.api.op.notNull"],
];
const NOTE_KINDS: ReadonlyArray<readonly [SpecNoteKind, MessageKey]> = [
  ["assumption", "review.note.assumption"],
  ["ambiguity", "review.note.ambiguity"],
  ["correction", "review.note.correction"],
  ["source", "review.note.source"],
];
const DIM_LABELS: Record<string, MessageKey> = {
  happy_path: "review.dim.happyPath",
  edge_boundary: "review.dim.edgeBoundary",
  negative_auth: "review.dim.negativeAuth",
  manual: "review.dim.manual",
  imported: "review.dim.imported",
};

type Draft = TestCaseInput & { key: string };

const needsColumn = (t: DbAssertionType): boolean => t === "field_equals" || t === "field_contains" || t === "not_null";
const needsExpected = (t: DbAssertionType): boolean => t === "row_count" || t === "field_equals" || t === "field_contains";
const needsOperator = (t: DbAssertionType): boolean => t === "row_count";
const apiOpNeedsExpected = (op: ApiJsonOperator): boolean => op === "equals" || op === "contains";
const usesDb = (m: ExecutionMode): boolean => m === "ui_db" || m === "db_only";
const usesBrowser = (m: ExecutionMode): boolean => m === "ui" || m === "ui_db";

// api_only request fields are edited as raw text and parsed on save, so half-typed input survives.
type ApiDraft = ApiCheckSpec & { headers_text?: string; query_text?: string; body_text?: string };
const kvToText = (o?: Record<string, string>): string =>
  Object.entries(o ?? {})
    .map(([k, v]) => `${k}: ${v}`)
    .join("\n");
const textToKv = (t: string): Record<string, string> =>
  Object.fromEntries(
    t
      .split("\n")
      .map((ln) => {
        const i = ln.indexOf(":");
        return i < 0 ? ["", ""] : [ln.slice(0, i).trim(), ln.slice(i + 1).trim()];
      })
      .filter(([k]) => k),
  );
const bodyText = (c: ApiDraft): string =>
  c.body_text ?? (c.json_body === undefined || c.json_body === null ? "" : JSON.stringify(c.json_body, null, 2));
const parseBody = (c: ApiDraft): { ok: boolean; value: unknown } => {
  const t = bodyText(c).trim();
  if (!t) return { ok: true, value: null };
  try {
    return { ok: true, value: JSON.parse(t) };
  } catch {
    return { ok: false, value: null };
  }
};

function blankDbCheck(index: number): DbCheckSpec {
  return {
    label: `DB check ${index + 1}`,
    query: "",
    params_template: {},
    assertion_type: "row_count",
    column: null,
    operator: ">=",
    expected: "1",
  };
}

function blankApiCheck(index: number): ApiCheckSpec {
  return {
    label: `API check ${index + 1}`,
    method: "ANY",
    path_pattern: "",
    expected_status: null,
    json_path: null,
    operator: "equals",
    expected_value: null,
  };
}

const toDraft = (tc: TestCase): Draft => ({
  ...tc,
  category: tc.category ?? "",
  execution_mode: tc.execution_mode ?? "ui",
  db_checks: (tc.db_checks ?? []).map((c) => ({
    ...c,
    params_template: { ...(c.params_template ?? {}) },
  })),
  api_checks: (tc.api_checks ?? []).map((c) => ({ ...c })),
  key: tc.id,
});

function blankCase(key: string, reqId?: string): Draft {
  return {
    key,
    dimension: "manual",
    category: "",
    title: "New test case",
    severity: "medium",
    persona: "standard_user",
    preconditions: "",
    navigation_goal: "",
    expected_observable_assertion: "",
    source_req_ids: reqId ? [reqId] : [],
    approved: true,
    review_note: "",
    execution_mode: "ui",
    db_checks: [],
    api_checks: [],
  };
}

function problemOf(c: Draft, t: Translate): string | null {
  const mode: ExecutionMode = c.execution_mode ?? "ui";
  if (!c.title.trim()) return t("review.err.title");
  if (mode !== "db_only") {
    if (usesBrowser(mode) && c.navigation_goal.trim().length < 5) return t("review.err.goal");
    if (usesBrowser(mode) && c.expected_observable_assertion.trim().length < 5)
      return t("review.err.expected");
    const apiChecks = c.api_checks ?? [];
    if (mode === "api_only" && apiChecks.length === 0) return t("review.err.apiNeedOne");
    for (let i = 0; i < apiChecks.length; i += 1) {
      const chk = apiChecks[i];
      if (!chk.label.trim()) return t("review.err.apiLabel", { n: i + 1 });
      if (!chk.path_pattern.trim()) return t("review.err.apiPath", { n: i + 1 });
      if (mode === "api_only" && (chk.method === "ANY" || chk.path_pattern.includes("*")))
        return t("review.err.apiConcrete", { n: i + 1 });
      if (mode === "api_only" && !parseBody(chk).ok) return t("review.err.apiBody", { n: i + 1 });
      if (chk.expected_status !== null && chk.expected_status !== undefined) {
        if (!Number.isInteger(chk.expected_status) || chk.expected_status < 100 || chk.expected_status > 599) {
          return t("review.err.apiStatus", { n: i + 1 });
        }
      }
      if ((chk.json_path ?? "").trim() && apiOpNeedsExpected(chk.operator) && !(chk.expected_value ?? "").trim()) {
        return t("review.err.apiExpected", { n: i + 1 });
      }
    }
  }
  if (usesDb(mode)) {
    const checks = c.db_checks ?? [];
    if (checks.length === 0) return t("review.err.dbNeedOne");
    for (let i = 0; i < checks.length; i += 1) {
      const chk = checks[i];
      if (!chk.label.trim()) return t("review.err.dbLabel", { n: i + 1 });
      if (chk.query.trim().length < 6) return t("review.err.dbSql", { n: i + 1 });
      if (needsColumn(chk.assertion_type) && !(chk.column ?? "").trim()) {
        return t("review.err.dbColumn", { n: i + 1 });
      }
    }
  }
  return null;
}

const toPayload = (drafts: Draft[]): TestCaseInput[] =>
  drafts.map((d) => {
    const mode: ExecutionMode = d.execution_mode ?? "ui";
    const dbChecks: DbCheckSpec[] = !usesDb(mode)
        ? []
        : (d.db_checks ?? []).map((c) => ({
            id: c.id || undefined,
            label: c.label.trim(),
            query: c.query.trim(),
            params_template: c.params_template ?? {},
            assertion_type: c.assertion_type,
            column: needsColumn(c.assertion_type) ? c.column?.trim() || null : null,
            operator: c.operator ?? ">=",
            expected: needsExpected(c.assertion_type) ? (c.expected ?? "") : null,
          }));
    const apiChecks: ApiCheckSpec[] =
      mode === "db_only"
        ? []
        : (d.api_checks ?? []).map((c) => {
            const jsonPath = c.json_path?.trim() || null;
            const op: ApiJsonOperator = c.operator ?? "equals";
            const expectedStatus =
              c.expected_status !== null && c.expected_status !== undefined && !Number.isNaN(c.expected_status)
                ? c.expected_status
                : null;
            return {
              id: c.id || undefined,
              label: c.label.trim(),
              method: c.method ?? "ANY",
              path_pattern: c.path_pattern.trim(),
              expected_status: expectedStatus,
              json_path: jsonPath,
              operator: op,
              expected_value: jsonPath && apiOpNeedsExpected(op) ? (c.expected_value ?? "").trim() : null,
              ...(mode === "api_only"
                ? {
                    headers: textToKv((c as ApiDraft).headers_text ?? kvToText(c.headers)),
                    query_params: textToKv((c as ApiDraft).query_text ?? kvToText(c.query_params)),
                    json_body: parseBody(c).value,
                  }
                : {}),
            };
          });
    const tc: TestCaseInput & { key?: string } = {
      ...d,
      category: (d.category ?? "").trim(),
      execution_mode: mode,
      db_checks: dbChecks,
      api_checks: apiChecks,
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
  const { t, tr, locale } = useI18n();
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
    if (current.some((c) => problemOf(c, t))) {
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
      const merged = saved.map((tc, i) => ({ ...toDraft(tc), key: current[i].key }));
      latest.current = merged;
      history.reset(merged, true);
      setSave("saved");
    }
    return true;
  }, [history, onSave, t]);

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

  const setExecutionMode = (key: string, nextMode: ExecutionMode) =>
    commit(
      drafts.map((d) => {
        if (d.key !== key) return d;
        const checks = d.db_checks ?? [];
        return {
          ...d,
          execution_mode: nextMode,
          db_checks: usesDb(nextMode) && checks.length === 0 ? [blankDbCheck(0)] : checks,
          api_checks:
            nextMode === "api_only" && (d.api_checks ?? []).length === 0
              ? [{ ...blankApiCheck(0), method: "GET" as ApiMethodFilter }]
              : d.api_checks,
        };
      }),
    );

  const addDbCheck = (key: string) =>
    commit(
      drafts.map((d) => {
        if (d.key !== key) return d;
        const checks = d.db_checks ?? [];
        return { ...d, db_checks: [...checks, blankDbCheck(checks.length)] };
      }),
    );

  const updateDbCheck = (key: string, checkIdx: number, patch: Partial<DbCheckSpec>, fieldKey?: string) =>
    commit(
      drafts.map((d) => {
        if (d.key !== key) return d;
        const checks = (d.db_checks ?? []).map((chk, i) => (i === checkIdx ? { ...chk, ...patch } : chk));
        return { ...d, db_checks: checks };
      }),
      fieldKey ? `${key}:db:${checkIdx}:${fieldKey}` : undefined,
    );

  const removeDbCheck = (key: string, checkIdx: number) =>
    commit(
      drafts.map((d) => {
        if (d.key !== key) return d;
        return { ...d, db_checks: (d.db_checks ?? []).filter((_, i) => i !== checkIdx) };
      }),
    );

  const addApiCheck = (key: string) =>
    commit(
      drafts.map((d) => {
        if (d.key !== key) return d;
        const checks = d.api_checks ?? [];
        return { ...d, api_checks: [...checks, blankApiCheck(checks.length)] };
      }),
    );

  const updateApiCheck = (key: string, checkIdx: number, patch: Partial<ApiCheckSpec>, fieldKey?: string) =>
    commit(
      drafts.map((d) => {
        if (d.key !== key) return d;
        const checks = (d.api_checks ?? []).map((chk, i) => (i === checkIdx ? { ...chk, ...patch } : chk));
        return { ...d, api_checks: checks };
      }),
      fieldKey ? `${key}:api:${checkIdx}:${fieldKey}` : undefined,
    );

  const removeApiCheck = (key: string, checkIdx: number) =>
    commit(
      drafts.map((d) => {
        if (d.key !== key) return d;
        return { ...d, api_checks: (d.api_checks ?? []).filter((_, i) => i !== checkIdx) };
      }),
    );

  const remove = (key: string) => {
    const target = drafts.find((d) => d.key === key);
    if (!target) return;
    if (open === key) setOpen(null);
    const next = drafts.filter((d) => d.key !== key);
    history.set(next);
    setDeletedBanner(target.test_id ?? (target.title || t("review.deletedFallback")));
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
      db_checks: (src.db_checks ?? []).map((c) => ({
        ...c,
        id: undefined,
        params_template: { ...(c.params_template ?? {}) },
      })),
      api_checks: (src.api_checks ?? []).map((c) => ({
        ...c,
        id: undefined,
      })),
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
      const dbText = (d.db_checks ?? []).map((c) => `${c.label} ${c.query}`).join(" ");
      const apiText = (d.api_checks ?? []).map((c) => `${c.label} ${c.method} ${c.path_pattern} ${c.json_path ?? ""}`).join(" ");
      const hay = `${d.test_id ?? ""} ${d.title} ${d.navigation_goal} ${d.expected_observable_assertion} ${d.persona} ${d.source_req_ids.join(" ")} ${d.execution_mode ?? ""} ${dbText} ${apiText}`.toLowerCase();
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
  const invalid = drafts.find((c) => problemOf(c, t));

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
      label={t("common.stepOf", { n: 3 })}
      title={t("review.title")}
      lede={t("review.lede")}
      error={error}
      onDismissError={onDismissError}
      bar={
        <>
          <BarNote id="rev-note">
            {approved === 0 ? (
              t("review.approveOneToContinue")
            ) : save === "invalid" && invalid ? (
              <span className="text-warn">
                {invalid.test_id ?? t("review.newCase")}: {problemOf(invalid, t)}
              </span>
            ) : save === "saving" || save === "pending" ? (
              t("common.saving")
            ) : save === "error" ? (
              t("review.notSaved")
            ) : (
              <span className="saved">
                <Icon name="check" /> {t("review.allSaved")}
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
            {t(plural(locale, approved, "review.saveContinueOne", "review.saveContinueMany"), { n: approved })}
          </button>
        </>
      }
    >
      <div className="toolbar">
        <span className="mr-auto font-medium" aria-live="polite">
          {t("review.approvedCount", { n: approved, total: drafts.length })}
        </span>
        <div className="flex items-center gap-0.5">
          <button
            type="button"
            className="icon-btn"
            aria-label={t("review.undo")}
            title={t("review.undoTitle")}
            disabled={locked || !history.canUndo}
            onClick={handleUndo}
          >
            <Icon name="undo" />
          </button>
          <button
            type="button"
            className="icon-btn"
            aria-label={t("review.redo")}
            title={t("review.redoTitle")}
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
          {t("common.import")}
        </button>
        <button
          type="button"
          className="ghost sm"
          disabled={exportingFormat !== null || drafts.length === 0}
          onClick={() => void onExportSheet("xlsx")}
        >
          <Icon name="sheet" size={14} />
          {exportingFormat === "xlsx" ? t("review.exporting") : t("review.exportXlsx")}
        </button>
        <button
          type="button"
          className="ghost sm"
          disabled={exportingFormat !== null || drafts.length === 0}
          onClick={() => void onExportSheet("csv")}
        >
          <Icon name="download" size={14} />
          {exportingFormat === "csv" ? t("review.exporting") : t("review.exportCsv")}
        </button>
        <span className="toolbar-sep" aria-hidden="true" />
        <button type="button" className="ghost sm" disabled={locked} onClick={() => commit(drafts.map((d) => ({ ...d, approved: true })))}>
          {t("review.approveAll")}
        </button>
        <button type="button" className="ghost sm" disabled={locked} onClick={() => commit(drafts.map((d) => ({ ...d, approved: false })))}>
          {t("common.clearAll")}
        </button>
        <button type="button" className="ghost sm" disabled={locked} onClick={() => add()}>
          <Icon name="plus" size={14} /> {t("review.addCase")}
        </button>
      </div>

      <div className="toolbar">
        <input
          type="search"
          className="search-field flex-1"
          aria-label={t("review.searchLabel")}
          placeholder={t("review.searchPlaceholder")}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <label className="inline-flex items-center gap-1 text-[13.5px] text-mute">
          {t("review.dimension")}
          <select className="pick" value={dim} onChange={(e) => setDim(e.target.value)}>
            <option value="all">{t("review.all")}</option>
            {allDims.map((dm) => (
              <option key={dm} value={dm}>
                {DIM_LABELS[dm] ? t(DIM_LABELS[dm]) : dm}
              </option>
            ))}
          </select>
        </label>
        <label className="inline-flex items-center gap-1 text-[13.5px] text-mute">
          {t("review.severity")}
          <select className="pick" value={sev} onChange={(e) => setSev(e.target.value as Severity | "all")}>
            <option value="all">{t("review.all")}</option>
            {SEVERITIES.map((s) => (
              <option key={s} value={s}>
                {t(SEV_LABELS[s])}
              </option>
            ))}
          </select>
        </label>
        <label className="inline-flex items-center gap-1 text-[13.5px] text-mute">
          {t("review.requirement")}
          <select className="pick" value={req} onChange={(e) => setReq(e.target.value)}>
            <option value="all">{t("review.all")}</option>
            {allReqs.map((r) => (
              <option key={r}>{r}</option>
            ))}
          </select>
        </label>
        {isFiltered && (
          <button type="button" className="ghost sm" onClick={clearFilters}>
            {t("review.clearFilters")}
          </button>
        )}
      </div>

      {coverageRows.length > 0 && (
        <details className="cov-box" open={uncoveredCount > 0}>
          <summary>
            <span>{t("review.coverageTitle")}</span>
            <span className="text-[13px] font-normal text-mute">
              {t("review.covered", { n: coverageRows.length - uncoveredCount, total: coverageRows.length })} ·{" "}
              {Object.entries(mixCounts)
                .map(([k, n]) => `${n} ${DIM_LABELS[k] ? t(DIM_LABELS[k]) : k}`)
                .join(" · ")}
            </span>
            {uncoveredCount > 0 && (
              <span className="pill warn ml-auto">
                <Icon name="warn" size={14} /> {t("review.uncovered", { n: uncoveredCount })}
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
                        {tc.test_id ?? t("review.new")}
                        {!tc.approved && <span className="text-faint">{t("review.off")}</span>}
                      </button>
                    ))
                  ) : (
                    <span className="pill warn">
                      <Icon name="warn" size={14} /> {t("review.noLinked")}
                    </span>
                  )}
                </div>
                <div>
                  {row.linked.length === 0 && (
                    <button type="button" className="ghost sm" disabled={locked} onClick={() => add(row.req_id)}>
                      <Icon name="plus" size={14} /> {t("review.addCase")}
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
            {tr("review.deleted", { name: <span className="mono">{deletedBanner}</span> })}
          </span>
          <button type="button" className="ghost sm" onClick={handleUndo}>
            {t("review.undo")}
          </button>
        </div>
      )}

      <div className="rows">
        {visible.length === 0 && <div className="empty">{drafts.length ? t("review.noMatch") : t("review.empty")}</div>}
        {visible.map((d) => {
          const idx = drafts.findIndex((item) => item.key === d.key);
          const isOpen = open === d.key;
          const id = d.test_id ?? t("review.new");
          const isRegen = Boolean(d.id && regeneratingId === d.id);
          const mode: ExecutionMode = d.execution_mode ?? "ui";
          const dbChecks = d.db_checks ?? [];
          const apiChecks = d.api_checks ?? [];
          return (
            <div key={d.key} id={`tc-${d.key}`} className={`tc ${flashKey === d.key ? "flash" : ""}`}>
              <label className="ck">
                <input type="checkbox" checked={d.approved} disabled={locked} onChange={(e) => update(d.key, { approved: e.target.checked })} />
                <span className="sr">{t("review.approveId", { id })}</span>
              </label>
              <span className="mono">{id}</span>
              <button type="button" className="ttl" aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : d.key)}>
                <span>{d.title || t("review.untitled")}</span>
                {d.category && <span className="tag">{d.category}</span>}
                {usesDb(mode) && (
                  <span className="pill acc">
                    {mode === "db_only" ? t("review.pill.dbOnly") : t("review.mode.uiDb")}
                    {dbChecks.length > 0 ? ` · ${dbChecks.length}` : ""}
                  </span>
                )}
                {mode !== "db_only" && apiChecks.length > 0 && (
                  <span className="pill acc">
                    {mode === "api_only" ? t("review.pill.apiOnly") : "API"} · {apiChecks.length}
                  </span>
                )}
                {d.source_req_ids.map((r) => (
                  <span key={r} className="tag">
                    {r}
                  </span>
                ))}
                {problemOf(d, t) && (
                  <span className="pill warn">
                    <Icon name="warn" size={14} /> {t("review.needsDetail")}
                  </span>
                )}
              </button>
              <SeverityBadge severity={d.severity} />
              <div className="acts">
                <button
                  type="button"
                  className="icon-btn"
                  aria-label={t("review.regenerateId", { id })}
                  title={d.id ? t("review.regenerateTitle") : t("review.regenerateSaveFirst")}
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
                  aria-label={t("review.duplicateId", { id })}
                  title={t("review.duplicateTitle")}
                  disabled={locked}
                  onClick={() => duplicate(idx)}
                >
                  <Icon name="copy" />
                </button>
                <button
                  type="button"
                  className="icon-btn"
                  aria-label={t("review.moveUpId", { id })}
                  title={isFiltered ? t("review.clearToReorder") : t("review.moveUp")}
                  disabled={locked || isFiltered || idx <= 0}
                  onClick={() => move(idx, -1)}
                >
                  <Icon name="up" />
                </button>
                <button
                  type="button"
                  className="icon-btn"
                  aria-label={t("review.moveDownId", { id })}
                  title={isFiltered ? t("review.clearToReorder") : t("review.moveDown")}
                  disabled={locked || isFiltered || idx >= drafts.length - 1}
                  onClick={() => move(idx, 1)}
                >
                  <Icon name="down" />
                </button>
                <button type="button" className="icon-btn" aria-label={t("review.editId", { id })} aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : d.key)}>
                  <Icon name="edit" />
                </button>
                <button type="button" className="icon-btn danger" aria-label={t("review.deleteId", { id })} disabled={locked} onClick={() => remove(d.key)}>
                  <Icon name="trash" />
                </button>
              </div>
              {isOpen && (
                <fieldset className="editor" disabled={locked}>
                  <label className="full">
                    {t("review.f.title")}
                    <input className="field" value={d.title} onChange={(e) => update(d.key, { title: e.target.value }, "title")} />
                  </label>
                  <div className="full grid gap-1.5">
                    <span className="text-[13.5px] text-mute">{t("review.f.execMode")}</span>
                    <Segmented
                      label={t("review.f.execMode")}
                      options={EXEC_MODES.map(([v, k]) => [v, t(k)] as const)}
                      value={mode}
                      onChange={(nextMode) => setExecutionMode(d.key, nextMode)}
                      disabled={locked ? ["ui", "ui_db", "db_only", "api_only"] : []}
                    />
                  </div>
                  <label>
                    {t("review.severity")}
                    <select className="field" value={d.severity} onChange={(e) => update(d.key, { severity: e.target.value as Severity })}>
                      {SEVERITIES.map((s) => (
                        <option key={s} value={s}>
                          {t(SEV_LABELS[s])}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    {t("review.f.requirements")}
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
                    {t("review.f.persona")}
                    <input className="field" value={d.persona} onChange={(e) => update(d.key, { persona: e.target.value }, "persona")} />
                  </label>
                  <label>
                    {t("review.f.category")}
                    <input
                      className="field"
                      placeholder={t("review.f.categoryPh")}
                      value={d.category ?? ""}
                      onChange={(e) => update(d.key, { category: e.target.value }, "category")}
                    />
                  </label>
                  <label className="full">
                    {t("review.f.preconditions")}
                    <input className="field" value={d.preconditions} onChange={(e) => update(d.key, { preconditions: e.target.value }, "preconditions")} />
                  </label>
                  {mode !== "db_only" ? (
                    <>
                      {usesBrowser(mode) && (
                        <>
                      <label className="full">
                        {t("review.f.goal")}
                        <textarea
                          className="field"
                          value={d.navigation_goal}
                          onChange={(e) => update(d.key, { navigation_goal: e.target.value }, "navigation_goal")}
                        />
                      </label>
                      <label className="full">
                        {t("review.f.expected")}
                        <textarea
                          className="field"
                          value={d.expected_observable_assertion}
                          onChange={(e) => update(d.key, { expected_observable_assertion: e.target.value }, "expected_observable_assertion")}
                        />
                      </label>
                        </>
                      )}
                      <details className="full api-checks-box" open={apiChecks.length > 0 || mode === "api_only"}>
                        <summary className="api-checks-summary">
                          <span>{t("review.api.title", { n: apiChecks.length })}</span>
                          <span className="api-checks-chevron" aria-hidden="true">
                            <Icon name="down" size={14} />
                          </span>
                        </summary>
                        <div className="api-checks-body">
                          <div className="api-checks-head">
                            <p className="hint m-0">
                              {mode === "api_only"
                                ? t("review.api.hintApiOnly")
                                : t("review.api.hintUi")}
                            </p>
                            <button type="button" className="ghost sm" disabled={locked} onClick={() => addApiCheck(d.key)}>
                              <Icon name="plus" size={14} /> {t("review.api.add")}
                            </button>
                          </div>
                          {apiChecks.map((chk, ai) => {
                            const hasJsonPath = Boolean((chk.json_path ?? "").trim());
                            return (
                              <div key={ai} className="api-check-card">
                                <div className="api-check-card-head">
                                  <span className="text-[13px] font-semibold text-ink">{t("review.api.n", { n: ai + 1 })}</span>
                                  <button
                                    type="button"
                                    className="ghost sm danger"
                                    aria-label={t("review.api.removeN", { n: ai + 1 })}
                                    disabled={locked}
                                    onClick={() => removeApiCheck(d.key, ai)}
                                  >
                                    <Icon name="trash" size={14} /> {t("review.remove")}
                                  </button>
                                </div>
                                <div className="api-check-grid">
                                  <label>
                                    {t("review.f.label")}
                                    <input
                                      className="field"
                                      placeholder={t("review.api.labelPh")}
                                      value={chk.label}
                                      onChange={(e) => updateApiCheck(d.key, ai, { label: e.target.value }, "label")}
                                    />
                                  </label>
                                  <label>
                                    {t("review.api.method")}
                                    <select
                                      className="field"
                                      value={chk.method}
                                      onChange={(e) =>
                                        updateApiCheck(d.key, ai, { method: e.target.value as ApiMethodFilter })
                                      }
                                    >
                                      {API_METHODS.filter((m) => mode !== "api_only" || m !== "ANY").map((m) => (
                                        <option key={m} value={m}>
                                          {m}
                                        </option>
                                      ))}
                                    </select>
                                  </label>
                                  <label>
                                    {t("review.api.path")}
                                    <input
                                      className="field font-mono text-[13px]"
                                      placeholder={mode === "api_only" ? "/api/orders" : t("review.api.pathPh")}
                                      value={chk.path_pattern}
                                      onChange={(e) =>
                                        updateApiCheck(d.key, ai, { path_pattern: e.target.value }, "path_pattern")
                                      }
                                    />
                                  </label>
                                  <label>
                                    {t("review.api.status")}
                                    <input
                                      className="field"
                                      type="number"
                                      min={100}
                                      max={599}
                                      step={1}
                                      placeholder={t("review.eg", { x: 201 })}
                                      value={
                                        chk.expected_status !== null &&
                                        chk.expected_status !== undefined &&
                                        !Number.isNaN(chk.expected_status)
                                          ? chk.expected_status
                                          : ""
                                      }
                                      onChange={(e) => {
                                        const raw = e.target.value.trim();
                                        updateApiCheck(
                                          d.key,
                                          ai,
                                          { expected_status: raw === "" ? null : Number(raw) },
                                          "expected_status",
                                        );
                                      }}
                                    />
                                  </label>
                                  <label className={hasJsonPath ? "" : "api-check-full"}>
                                    {t("review.api.jsonPath")}
                                    <input
                                      className="field font-mono text-[13px]"
                                      placeholder={t("review.api.jsonPathPh")}
                                      value={chk.json_path ?? ""}
                                      onChange={(e) => {
                                        const nextPath = e.target.value;
                                        const patch: Partial<ApiCheckSpec> = { json_path: nextPath || null };
                                        if (!nextPath.trim()) {
                                          patch.expected_value = null;
                                        }
                                        updateApiCheck(d.key, ai, patch, "json_path");
                                      }}
                                    />
                                  </label>
                                  {hasJsonPath && (
                                    <>
                                      <label>
                                        {t("review.f.operator")}
                                        <select
                                          className="field"
                                          value={chk.operator}
                                          onChange={(e) => {
                                            const nextOp = e.target.value as ApiJsonOperator;
                                            const patch: Partial<ApiCheckSpec> = { operator: nextOp };
                                            if (!apiOpNeedsExpected(nextOp)) {
                                              patch.expected_value = null;
                                            }
                                            updateApiCheck(d.key, ai, patch);
                                          }}
                                        >
                                          {API_OPERATORS.map(([val, lbl]) => (
                                            <option key={val} value={val}>
                                              {t(lbl)}
                                            </option>
                                          ))}
                                        </select>
                                      </label>
                                      {apiOpNeedsExpected(chk.operator) && (
                                        <label className="api-check-full">
                                          {t("review.api.expectedValue")}
                                          <input
                                            className="field"
                                            placeholder={t("review.eg", { x: "PAID" })}
                                            value={chk.expected_value ?? ""}
                                            onChange={(e) =>
                                              updateApiCheck(d.key, ai, { expected_value: e.target.value }, "expected_value")
                                            }
                                          />
                                        </label>
                                      )}
                                    </>
                                  )}
                                  {mode === "api_only" && (
                                    <>
                                      <label className="api-check-full">
                                        {t("review.api.headers")}
                                        <textarea
                                          className="field font-mono text-[13px]"
                                          rows={2}
                                          placeholder="Authorization: Bearer {{api_token}}"
                                          value={(chk as ApiDraft).headers_text ?? kvToText(chk.headers)}
                                          onChange={(e) =>
                                            updateApiCheck(d.key, ai, { headers_text: e.target.value } as Partial<ApiDraft>, "headers")
                                          }
                                        />
                                      </label>
                                      <label className="api-check-full">
                                        {t("review.api.query")}
                                        <textarea
                                          className="field font-mono text-[13px]"
                                          rows={2}
                                          placeholder="page: 1"
                                          value={(chk as ApiDraft).query_text ?? kvToText(chk.query_params)}
                                          onChange={(e) =>
                                            updateApiCheck(d.key, ai, { query_text: e.target.value } as Partial<ApiDraft>, "query")
                                          }
                                        />
                                      </label>
                                      <label className="api-check-full">
                                        {t("review.api.body")}
                                        <textarea
                                          className="field font-mono text-[13px]"
                                          rows={3}
                                          placeholder='{"amount": 100}'
                                          value={bodyText(chk)}
                                          onChange={(e) =>
                                            updateApiCheck(d.key, ai, { body_text: e.target.value } as Partial<ApiDraft>, "body")
                                          }
                                        />
                                      </label>
                                    </>
                                  )}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </details>
                    </>
                  ) : (
                    <p className="hint full m-0">
                      {t("review.dbOnlyHint")}
                    </p>
                  )}
                  {usesDb(mode) && (
                    <div className="db-checks-sec full">
                      <div className="db-checks-head">
                        <div>
                          <div className="text-[14px] font-semibold text-ink">{t("review.db.title")}</div>
                          <p className="hint m-0">
                            {tr("review.db.hint", {
                              a: <code>:login_username</code>,
                              b: <code>:persona</code>,
                              c: <code>:test_id</code>,
                            })}
                          </p>
                        </div>
                        <button type="button" className="ghost sm" disabled={locked} onClick={() => addDbCheck(d.key)}>
                          <Icon name="plus" size={14} /> {t("review.db.add")}
                        </button>
                      </div>
                      {dbChecks.length === 0 && (
                        <div className="hint m-0 text-warn">{t("review.db.needOne")}</div>
                      )}
                      {dbChecks.map((chk, ci) => (
                        <div key={ci} className="db-check-card">
                          <div className="db-check-card-head">
                            <span className="text-[13px] font-semibold text-ink">{t("review.db.n", { n: ci + 1 })}</span>
                            <button
                              type="button"
                              className="ghost sm danger"
                              aria-label={t("review.db.removeN", { n: ci + 1 })}
                              disabled={locked}
                              onClick={() => removeDbCheck(d.key, ci)}
                            >
                              <Icon name="trash" size={14} /> {t("review.remove")}
                            </button>
                          </div>
                          <div className="db-check-grid">
                            <label>
                              {t("review.f.label")}
                              <input
                                className="field"
                                placeholder={t("review.db.labelPh")}
                                value={chk.label}
                                onChange={(e) => updateDbCheck(d.key, ci, { label: e.target.value }, "label")}
                              />
                            </label>
                            <label>
                              {t("review.db.assertionType")}
                              <select
                                className="field"
                                value={chk.assertion_type}
                                onChange={(e) => {
                                  const nextType = e.target.value as DbAssertionType;
                                  const patch: Partial<DbCheckSpec> = { assertion_type: nextType };
                                  if (nextType === "row_count") {
                                    if (!chk.operator) patch.operator = ">=";
                                    if (chk.expected === null || chk.expected === undefined || chk.expected === "") {
                                      patch.expected = "1";
                                    }
                                  } else if (nextType === "no_rows") {
                                    patch.column = null;
                                    patch.expected = null;
                                  } else if (nextType === "not_null") {
                                    patch.expected = null;
                                  }
                                  updateDbCheck(d.key, ci, patch);
                                }}
                              >
                                {DB_ASSERTION_TYPES.map(([val, lbl]) => (
                                  <option key={val} value={val}>
                                    {t(lbl)}
                                  </option>
                                ))}
                              </select>
                            </label>
                            {needsOperator(chk.assertion_type) && (
                              <label>
                                {t("review.f.operator")}
                                <select
                                  className="field"
                                  value={chk.operator}
                                  onChange={(e) =>
                                    updateDbCheck(d.key, ci, { operator: e.target.value as DbCompareOperator })
                                  }
                                >
                                  {DB_OPERATORS.map((op) => (
                                    <option key={op} value={op}>
                                      {op}
                                    </option>
                                  ))}
                                </select>
                              </label>
                            )}
                            {needsColumn(chk.assertion_type) && (
                              <label>
                                {t("review.db.column")}
                                <input
                                  className="field"
                                  placeholder={t("review.eg", { x: "status" })}
                                  value={chk.column ?? ""}
                                  onChange={(e) => updateDbCheck(d.key, ci, { column: e.target.value }, "column")}
                                />
                              </label>
                            )}
                            {needsExpected(chk.assertion_type) && (
                              <label>
                                {t("review.db.expected")}
                                <input
                                  className="field"
                                  placeholder={t("review.eg", { x: chk.assertion_type === "row_count" ? 1 : "PAID" })}
                                  value={chk.expected ?? ""}
                                  onChange={(e) => updateDbCheck(d.key, ci, { expected: e.target.value }, "expected")}
                                />
                              </label>
                            )}
                          </div>
                          <label>
                            {t("review.db.sql")}
                            <textarea
                              className="field db-sql-field"
                              placeholder="SELECT status, total FROM orders WHERE email = :login_username ORDER BY id DESC LIMIT 1"
                              value={chk.query}
                              onChange={(e) => updateDbCheck(d.key, ci, { query: e.target.value }, "query")}
                            />
                          </label>
                        </div>
                      ))}
                    </div>
                  )}
                  {d.review_note && <p className="full m-0 text-[13.5px] text-mute">{t("review.reviewer", { note: d.review_note })}</p>}
                  <div className="ed-acts">
                    <button type="button" className="primary" onClick={() => setOpen(null)}>
                      {t("review.done")}
                    </button>
                    {problemOf(d, t) && <span className="text-[13.5px] text-warn">{problemOf(d, t)}</span>}
                  </div>
                </fieldset>
              )}
            </div>
          );
        })}
      </div>

      <details className="mt-8" open={notes.length > 0}>
        <summary className="flex min-h-9 cursor-pointer items-center gap-2 font-medium text-acc">
          <span>{t("review.notes.title", { n: notes.length })}</span>
          {notesSave === "saving" && <span className="text-[13px] font-normal text-mute">{t("common.saving")}</span>}
          {notesSave === "error" && <span className="text-[13px] font-normal text-bad">{t("review.notes.saveFailed")}</span>}
        </summary>
        <p className="hint mt-1">
          {t("review.notes.hint")}
        </p>
        <div className="rows">
          {notes.length === 0 && <div className="empty">{t("review.notes.empty")}</div>}
          {notes.map((n, i) => (
            <div key={i} className="row">
              <div className="grid flex-1 gap-2 sm:grid-cols-[140px_180px_minmax(0,1fr)]">
                <select
                  className="field"
                  aria-label={t("review.notes.typeN", { n: i + 1 })}
                  disabled={locked}
                  value={n.kind}
                  onChange={(e) => {
                    const next = notes.map((item, idx) => (idx === i ? { ...item, kind: e.target.value as SpecNoteKind } : item));
                    updateNotes(next, true);
                  }}
                >
                  {NOTE_KINDS.map(([k, l]) => (
                    <option key={k} value={k}>
                      {t(l)}
                    </option>
                  ))}
                </select>
                <input
                  className="field"
                  aria-label={t("review.notes.labelN", { n: i + 1 })}
                  placeholder={t("review.notes.labelPh")}
                  disabled={locked}
                  value={n.label}
                  onChange={(e) => {
                    const next = notes.map((item, idx) => (idx === i ? { ...item, label: e.target.value } : item));
                    updateNotes(next);
                  }}
                />
                <input
                  className="field"
                  aria-label={t("review.notes.detailN", { n: i + 1 })}
                  placeholder={t("review.notes.detailPh")}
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
                aria-label={t("review.notes.deleteN", { n: i + 1 })}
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
            <Icon name="plus" size={14} /> {t("review.notes.add")}
          </button>
        </div>
      </details>
    </PageFrame>
  );
}
