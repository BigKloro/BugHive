"use client";

import { useEffect, useRef, useState } from "react";
import type { Severity, TestCase, TestCaseInput } from "@/types/api";
import { BarNote, Icon, PageFrame, SeverityBadge } from "@/components/ui";

const SEVERITIES: Severity[] = ["critical", "high", "medium", "low"];

type Draft = TestCaseInput & { key: string };

let manualSeq = 0;
const toDraft = (tc: TestCase): Draft => ({ ...tc, key: tc.id });

function blankCase(reqId?: string): Draft {
  manualSeq += 1;
  return {
    key: `new-${manualSeq}`,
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
    const tc: TestCaseInput & { key?: string } = { ...d, source_req_ids: d.source_req_ids.map((s) => s.trim()).filter(Boolean) };
    delete tc.key;
    return tc;
  });

interface Props {
  testCases: TestCase[];
  requirementIds: string[];
  locked: boolean;
  error: string | null;
  onDismissError: () => void;
  onSave: (cases: TestCaseInput[]) => Promise<TestCase[] | null>;
  onContinue: () => void;
}

export default function Review({ testCases, requirementIds, locked, error, onDismissError, onSave, onContinue }: Props) {
  const [drafts, setDrafts] = useState<Draft[]>(() => testCases.map(toDraft));
  const [open, setOpen] = useState<string | null>(null);
  const [sev, setSev] = useState<Severity | "all">("all");
  const [req, setReq] = useState<string>("all");
  const [undo, setUndo] = useState<{ draft: Draft; index: number } | null>(null);
  const [save, setSave] = useState<"saved" | "pending" | "saving" | "invalid" | "error">("saved");
  const version = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const latest = useRef(drafts);
  useEffect(() => {
    latest.current = drafts;
  }, [drafts]);

  /** Replace-all PUT; safe to resend because rows without ids are replaced, not duplicated. */
  const flush = async (): Promise<boolean> => {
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
      // Keep editor keys stable so an open editor stays open after new rows get ids.
      setDrafts(saved.map((tc, i) => ({ ...tc, key: current[i].key })));
      setSave("saved");
    }
    return true;
  };
  const flushRef = useRef(flush);
  useEffect(() => {
    flushRef.current = flush;
  });
  useEffect(() => () => {
    if (timer.current) void flushRef.current();
  }, []);

  const commit = (next: Draft[]) => {
    setDrafts(next);
    latest.current = next;
    version.current += 1;
    setSave("pending");
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => void flushRef.current(), 800);
  };
  const update = (key: string, patch: Partial<Draft>) => commit(drafts.map((d) => (d.key === key ? { ...d, ...patch } : d)));

  const remove = (key: string) => {
    const index = drafts.findIndex((d) => d.key === key);
    setUndo({ draft: drafts[index], index });
    if (open === key) setOpen(null);
    commit(drafts.filter((d) => d.key !== key));
  };
  const restore = () => {
    if (!undo) return;
    const next = [...drafts];
    next.splice(undo.index, 0, undo.draft);
    setUndo(null);
    commit(next);
  };
  const add = () => {
    const c = blankCase(req !== "all" ? req : requirementIds[0]);
    setSev("all");
    setReq("all");
    setOpen(c.key);
    commit([...drafts, c]);
  };

  const allReqs = [...new Set([...requirementIds, ...drafts.flatMap((d) => d.source_req_ids)])].filter(Boolean);
  const visible = drafts.filter((d) => (sev === "all" || d.severity === sev) && (req === "all" || d.source_req_ids.includes(req)));
  const approved = drafts.filter((d) => d.approved).length;
  const invalid = drafts.find(problemOf);

  const continueNext = async () => {
    if (approved === 0) return;
    if (await flush()) onContinue();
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
      <div className="mb-2.5 flex flex-wrap items-center gap-2">
        <span className="mr-auto font-medium" aria-live="polite">
          {approved} of {drafts.length} approved
        </span>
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
        <button type="button" className="ghost sm" disabled={locked} onClick={() => commit(drafts.map((d) => ({ ...d, approved: true })))}>
          Approve all
        </button>
        <button type="button" className="ghost sm" disabled={locked} onClick={() => commit(drafts.map((d) => ({ ...d, approved: false })))}>
          Clear all
        </button>
        <button type="button" className="ghost sm" disabled={locked} onClick={add}>
          <Icon name="plus" size={14} /> Add case
        </button>
      </div>

      {undo && (
        <div className="banner info" role="status">
          <span className="flex-1">
            Deleted <span className="mono">{undo.draft.test_id ?? undo.draft.title}</span>.
          </span>
          <button type="button" className="ghost sm" onClick={restore}>
            Undo
          </button>
        </div>
      )}

      <div className="rows">
        {visible.length === 0 && <div className="empty">{drafts.length ? "No cases match these filters." : "No test cases. Add one or generate again."}</div>}
        {visible.map((d) => {
          const isOpen = open === d.key;
          const id = d.test_id ?? "New";
          return (
            <div key={d.key} className="tc">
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
                    <input className="field" value={d.title} onChange={(e) => update(d.key, { title: e.target.value })} />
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
                      onChange={(e) => update(d.key, { source_req_ids: e.target.value.split(",").map((s) => s.trimStart()) })}
                    />
                  </label>
                  <label>
                    Persona
                    <input className="field" value={d.persona} onChange={(e) => update(d.key, { persona: e.target.value })} />
                  </label>
                  <label>
                    Preconditions
                    <input className="field" value={d.preconditions} onChange={(e) => update(d.key, { preconditions: e.target.value })} />
                  </label>
                  <label className="full">
                    Goal (what the browser agent does)
                    <textarea className="field" value={d.navigation_goal} onChange={(e) => update(d.key, { navigation_goal: e.target.value })} />
                  </label>
                  <label className="full">
                    Expected result (what it must see)
                    <textarea
                      className="field"
                      value={d.expected_observable_assertion}
                      onChange={(e) => update(d.key, { expected_observable_assertion: e.target.value })}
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
    </PageFrame>
  );
}
