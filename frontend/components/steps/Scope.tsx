"use client";

import { useEffect, useRef, useState } from "react";
import type { CreateRunRequest, ModelPairing, Preset, ProviderCatalog, Run } from "@/types/api";
import ModelPairingPicker from "@/components/ModelPairingPicker";
import { BarNote, Icon, PageFrame, Segmented, Switch } from "@/components/ui";

const SAMPLE_SPEC = `# REQ-LOGIN-01 Login
A registered user can sign in with a valid username and password and lands on the product list.
Invalid credentials show an inline error message and keep the user on the login page.

# REQ-CART-01 Cart
Adding a product increments the cart badge. Removing it decrements the badge.

# REQ-CHECKOUT-01 Checkout information
Checkout requires first name, last name and postal code; a missing field shows a validation error.`;

const PERSONAS = ["standard_user", "locked_out_user", "problem_user", "error_user", "performance_glitch_user"];

// Mirrors backend/app/rag/schemas.py parse_pasted_spec: one requirement per non-empty section.
const REQ_ID = /\b((?:REQ|PRD|US|SPEC|VAL|POL|BUG|FR|NFR)-[A-Z0-9]+(?:-[A-Z0-9]+)?)\b/i;
export function detectRequirements(spec: string): string[] {
  const text = spec.trim();
  if (!text) return [];
  const sections: [string, string][] = [];
  let heading = "";
  let lines: string[] = [];
  for (const line of text.split(/\r?\n/)) {
    if (line.trim().startsWith("#")) {
      if (lines.length) sections.push([heading, lines.join("\n").trim()]);
      heading = line.trim().replace(/^#+/, "").trim();
      lines = [];
    } else lines.push(line);
  }
  if (lines.length) sections.push([heading, lines.join("\n").trim()]);
  const bodies = sections.filter(([, b]) => b);
  const list = bodies.length ? bodies : [[heading, text] as [string, string]];
  const seen = new Set<string>();
  let seq = 1;
  return list.map(([h, b]) => {
    let id = REQ_ID.exec(`${h} ${b.slice(0, 120)}`)?.[1].toUpperCase() ?? "";
    if (!id || seen.has(id)) {
      while (seen.has((id = `SPEC-${String(seq).padStart(2, "0")}`))) seq += 1;
    }
    seen.add(id);
    seq += 1;
    return id;
  });
}

interface Draft {
  title: string;
  preset: Preset;
  target_url: string;
  hosts: string;
  persona: string;
  pasted_spec: string;
  use_rag: boolean;
  feature_query: string;
  model_pairing: ModelPairing;
}

const fromRun = (r: Run): Draft => ({
  title: r.title,
  preset: r.preset,
  target_url: r.preset === "custom" ? r.target_url : "",
  hosts: r.extra_allowed_hosts.join(", "),
  persona: r.persona,
  pasted_spec: r.pasted_spec,
  use_rag: r.use_rag,
  feature_query: r.feature_query,
  model_pairing: r.model_pairing,
});

function toUpdate(p: Partial<Draft>): Partial<CreateRunRequest> {
  const out: Partial<CreateRunRequest> = {};
  if (p.title !== undefined && p.title.trim()) out.title = p.title.trim();
  if (p.preset !== undefined) out.preset = p.preset;
  if (p.target_url !== undefined && /^https?:\/\/\S+/.test(p.target_url.trim())) out.target_url = p.target_url.trim();
  if (p.hosts !== undefined) out.extra_allowed_hosts = p.hosts.split(/[\s,]+/).filter(Boolean);
  if (p.persona !== undefined && p.persona.trim()) out.persona = p.persona.trim();
  if (p.pasted_spec !== undefined) out.pasted_spec = p.pasted_spec;
  if (p.use_rag !== undefined) out.use_rag = p.use_rag;
  if (p.feature_query !== undefined) out.feature_query = p.feature_query;
  if (p.model_pairing !== undefined) out.model_pairing = p.model_pairing;
  return out;
}

interface Props {
  run: Run;
  catalog: ProviderCatalog | null;
  locked: boolean;
  error: string | null;
  onDismissError: () => void;
  onPatch: (fields: Partial<CreateRunRequest>) => Promise<boolean>;
  onGenerate: () => void;
  onDelete: () => void;
}

export default function Scope({ run, catalog, locked, error, onDismissError, onPatch, onGenerate, onDelete }: Props) {
  const [d, setDraft] = useState<Draft>(() => fromRun(run));
  const [edited, setEdited] = useState(false);
  const [save, setSave] = useState<"saved" | "saving" | "error">("saved");
  const pending = useRef<Partial<CreateRunRequest>>({});
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const flush = async (): Promise<boolean> => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
    const p = pending.current;
    pending.current = {};
    if (Object.keys(p).length === 0) return true;
    setSave("saving");
    const ok = await onPatch(p);
    setSave(ok ? "saved" : "error");
    return ok;
  };
  const flushRef = useRef(flush);
  useEffect(() => {
    flushRef.current = flush;
  });
  // Save anything pending when leaving the page.
  useEffect(() => () => void flushRef.current(), []);

  const change = (patch: Partial<Draft>) => {
    setDraft((cur) => ({ ...cur, ...patch }));
    setEdited(true);
    pending.current = { ...pending.current, ...toUpdate(patch) };
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => void flushRef.current(), 700);
  };

  const reqs = detectRequirements(d.pasted_spec);
  const hasCases = run.test_cases.length > 0;

  const generate = async () => {
    if (await flush()) onGenerate();
  };

  return (
    <PageFrame
      label="Step 1 of 5"
      title="Scope"
      lede="What are we testing, and against which requirements?"
      error={error}
      onDismissError={onDismissError}
      bar={
        <>
          <BarNote>
            {save === "saving" ? (
              "Saving…"
            ) : save === "error" ? (
              "Not saved. Check the message above."
            ) : (
              <span className="inline-flex items-center gap-1.5">
                <Icon name="clock" /> About 1–3 min · roughly 6–12 model calls
              </span>
            )}
          </BarNote>
          <button type="button" className="primary" disabled={locked} onClick={() => void generate()}>
            {hasCases ? "Generate again" : "Generate test cases"}
          </button>
        </>
      }
    >
      {edited && hasCases && (
        <div className="banner warn" role="status">
          <Icon name="warn" />
          <span>
            <b>Scope changed.</b> The {run.test_cases.length} existing test cases{run.executions.length ? " and their results" : ""} are now out of date.
            Generating again replaces them.
          </span>
        </div>
      )}
      <fieldset disabled={locked} className="contents">
        <h2 className="h2 mt-0">Target</h2>
        <div className="rows">
          <div className="row">
            <div>
              <label className="t" htmlFor="sc-title">
                Name
              </label>
            </div>
            <input id="sc-title" className="field sm:w-80" value={d.title} maxLength={200} onChange={(e) => change({ title: e.target.value })} />
          </div>
          <div className="row">
            <div>
              <span className="t">Site</span>
              <span className="d">Browser runners stay on this site&apos;s origin.</span>
            </div>
            <Segmented
              label="Site"
              options={[["saucedemo", "SauceDemo demo"], ["custom", "Custom URL"]] as const}
              value={d.preset}
              onChange={(v) => change({ preset: v, ...(v === "custom" ? { target_url: d.target_url } : {}) })}
              disabled={locked ? ["saucedemo", "custom"] : []}
            />
          </div>
          {d.preset === "custom" && (
            <>
              <div className="row">
                <div>
                  <label className="t" htmlFor="sc-url">
                    Target URL
                  </label>
                  <span className="d">The start page for every test.</span>
                </div>
                <input
                  id="sc-url"
                  className="field sm:w-80"
                  type="url"
                  placeholder="https://staging.example.com"
                  value={d.target_url}
                  onChange={(e) => change({ target_url: e.target.value })}
                />
              </div>
              <div className="row">
                <div>
                  <label className="t" htmlFor="sc-hosts">
                    Extra allowed hosts
                  </label>
                  <span className="d">Comma-separated, e.g. a login provider or CDN. Everything else is blocked.</span>
                </div>
                <input
                  id="sc-hosts"
                  className="field sm:w-80"
                  placeholder="auth.example.com, cdn.example.com"
                  value={d.hosts}
                  onChange={(e) => change({ hosts: e.target.value })}
                />
              </div>
            </>
          )}
          <div className="row">
            <div>
              <label className="t" htmlFor="sc-persona">
                Persona
              </label>
              <span className="d">Default user the writers assume.</span>
            </div>
            {d.preset === "saucedemo" ? (
              <select id="sc-persona" className="pick" value={d.persona} onChange={(e) => change({ persona: e.target.value })}>
                {!PERSONAS.includes(d.persona) && <option>{d.persona}</option>}
                {PERSONAS.map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </select>
            ) : (
              <input id="sc-persona" className="field sm:w-80" value={d.persona} onChange={(e) => change({ persona: e.target.value })} />
            )}
          </div>
        </div>

        <div className="flex items-end justify-between gap-3">
          <h2 className="h2">
            <label htmlFor="sc-spec">Requirements</label>
          </h2>
          {!d.pasted_spec.trim() && (
            <button type="button" className="ghost sm mb-1.5" onClick={() => change({ pasted_spec: SAMPLE_SPEC })}>
              Insert sample spec
            </button>
          )}
        </div>
        <p className="hint" id="sc-spec-hint">
          Paste Markdown. Each heading with an ID like <code>REQ-LOGIN-01</code> becomes a traceable requirement.
        </p>
        <div className="rows">
          <div className="row stack">
            <div>
              <textarea
                id="sc-spec"
                className="field"
                aria-describedby="sc-spec-hint sc-reqs"
                placeholder={"# REQ-001 Feature title\nDescribe the expected behaviour…"}
                value={d.pasted_spec}
                onChange={(e) => change({ pasted_spec: e.target.value })}
              />
              <p id="sc-reqs" className="mt-2 flex flex-wrap items-baseline gap-1.5 text-[13.5px] text-mute" aria-live="polite">
                {reqs.length ? (
                  <>
                    <span className="self-center text-ok">
                      <Icon name="check" />
                    </span>
                    {reqs.length} requirement{reqs.length > 1 ? "s" : ""} detected: <span className="mono text-ink">{reqs.join(", ")}</span>
                  </>
                ) : (
                  <>No requirements yet. Without any, the swarm plans a generic smoke test of the target.</>
                )}
              </p>
            </div>
          </div>
          <div className="row">
            <div>
              <span className="t">Also search the knowledge base</span>
              <span className="d">Adds matching chunks from indexed specs (Settings → Knowledge base).</span>
            </div>
            <Switch label="Also search the knowledge base" checked={d.use_rag} onChange={(v) => change({ use_rag: v })} disabled={locked} />
          </div>
          {d.use_rag && (
            <div className="row">
              <div>
                <label className="t" htmlFor="sc-fq">
                  Feature query
                </label>
                <span className="d">What to search for.</span>
              </div>
              <input
                id="sc-fq"
                className="field sm:w-80"
                placeholder="e.g. checkout form validation"
                value={d.feature_query}
                onChange={(e) => change({ feature_query: e.target.value })}
              />
            </div>
          )}
        </div>

        <h2 className="h2">Models</h2>
        <details>
          <summary className="flex min-h-9 cursor-pointer items-center font-medium text-acc">
            {catalog?.providers.find((p) => p.id === d.model_pairing.provider)?.label ?? d.model_pairing.provider}: change models for this run
          </summary>
          {catalog ? (
            <ModelPairingPicker catalog={catalog} value={d.model_pairing} onChange={(p) => change({ model_pairing: p })} disabled={locked} />
          ) : (
            <p className="hint">Loading providers…</p>
          )}
        </details>

        <h2 className="h2">Run</h2>
        <div className="rows">
          <div className="row">
            <div>
              <span className="t">Delete this run</span>
              <span className="d">Removes its test cases, results and screenshots.</span>
            </div>
            <button
              type="button"
              className="ghost danger"
              onClick={() => {
                pending.current = {};
                onDelete();
              }}
            >
              <Icon name="trash" /> Delete run
            </button>
          </div>
        </div>
      </fieldset>
    </PageFrame>
  );
}
