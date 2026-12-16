"use client";

import { useEffect, useRef, useState, type ChangeEvent } from "react";
import type { CreateRunRequest, ModelPairing, Preset, ProviderCatalog, Run, RunUpdate, SpecNote } from "@/types/api";
import { api } from "@/lib/api";
import { PRESET_OPTIONS, PRESETS } from "@/lib/presets";
import ModelPairingPicker from "@/components/ModelPairingPicker";
import { BarNote, errorMessage, Icon, PageFrame, prefs, Segmented, Switch } from "@/components/ui";
import { plural, useI18n } from "@/lib/i18n";

// Mirrors backend/app/rag/schemas.py parse_pasted_spec: one requirement per non-empty section.
const REQ_ID = /\b((?:REQ|PRD|US|SPEC|VAL|POL|BUG|FR|NFR)-[A-Z0-9]+(?:-[A-Z0-9]+)?)\b/i;
const JIRA_HEADING_ID = /^([A-Z][A-Z0-9]{1,9}-\d+)\b/;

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
    let id =
      REQ_ID.exec(h)?.[1].toUpperCase() ??
      JIRA_HEADING_ID.exec(h.trim())?.[1].toUpperCase() ??
      REQ_ID.exec(b.slice(0, 120))?.[1].toUpperCase() ??
      "";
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
  jiraEnabled: boolean;
  locked: boolean;
  error: string | null;
  onDismissError: () => void;
  onPatch: (fields: RunUpdate) => Promise<boolean>;
  onIndexed?: () => void;
  onOpenImport: () => void;
  onGenerate: () => void;
  onDelete: () => void;
}

export default function Scope({
  run,
  catalog,
  jiraEnabled,
  locked,
  error,
  onDismissError,
  onPatch,
  onIndexed,
  onOpenImport,
  onGenerate,
  onDelete,
}: Props) {
  const { t, tr, locale, intlLocale } = useI18n();
  const [d, setDraft] = useState<Draft>(() => fromRun(run));
  const [edited, setEdited] = useState(false);
  const [save, setSave] = useState<"saved" | "saving" | "error">("saved");
  const [importBusy, setImportBusy] = useState<"prd" | "jira" | "index" | null>(null);
  const [importError, setImportError] = useState<string | null>(null);
  const [importWarnings, setImportWarnings] = useState<string[]>([]);
  const [importNotice, setImportNotice] = useState<string | null>(null);
  const [importedMeta, setImportedMeta] = useState<{ title: string; charCount: number } | null>(null);
  const [jiraKey, setJiraKey] = useState("");
  const fileInputRef = useRef<HTMLInputElement>(null);
  const pending = useRef<RunUpdate>({});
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

  const handlePrdFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setImportError(null);
    setImportWarnings([]);
    setImportNotice(null);
    setImportBusy("prd");
    try {
      if (file.name.toLowerCase().endsWith(".pdf") || file.type === "application/pdf") {
        const res = await api.importPdf(file);
        change({ pasted_spec: res.markdown });
        setImportedMeta({ title: res.title || file.name.replace(/\.pdf$/i, ""), charCount: res.char_count });
        setImportWarnings(res.warnings);
        setImportNotice(
          t(plural(locale, res.page_count, "scopeGenerate.scope.importedPdfOne", "scopeGenerate.scope.importedPdfMany"), {
            file: res.filename,
            pages: res.page_count,
            chars: res.char_count.toLocaleString(intlLocale),
          }),
        );
      } else {
        const text = await file.text();
        change({ pasted_spec: text });
        const stem = file.name.replace(/\.[^.]+$/, "");
        setImportedMeta({ title: stem, charCount: text.length });
        setImportNotice(t("scopeGenerate.scope.loadedFile", { file: file.name, chars: text.length.toLocaleString(intlLocale) }));
      }
    } catch (err) {
      setImportError(errorMessage(err));
    } finally {
      setImportBusy(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleIndexLargePrd = async () => {
    if (!d.pasted_spec.trim()) return;
    setImportError(null);
    setImportNotice(null);
    setImportBusy("index");
    try {
      const baseTitle = importedMeta?.title || d.title || "Imported PRD";
      const docId =
        baseTitle
          .toLowerCase()
          .replace(/[^a-z0-9_-]+/g, "-")
          .replace(/^-+|-+$/g, "")
          .slice(0, 64) || `prd-${run.id}`;
      const res = await api.uploadSpec({
        doc_id: docId,
        title: baseTitle,
        feature_area: "prd",
        version: "v1.0-active",
        content: d.pasted_spec,
      });
      change({
        use_rag: true,
        feature_query: d.feature_query.trim() || baseTitle,
      });
      onIndexed?.();
      setImportNotice(t("scopeGenerate.scope.indexed", { title: baseTitle, chunks: res.chunks_indexed }));
    } catch (err) {
      setImportError(errorMessage(err));
    } finally {
      setImportBusy(null);
    }
  };

  const handleJiraImport = async () => {
    const key = jiraKey.trim();
    if (!key) return;
    setImportError(null);
    setImportWarnings([]);
    setImportNotice(null);
    setImportBusy("jira");
    try {
      const res = await api.fetchJira(key);
      change({ pasted_spec: res.markdown_spec });
      setImportedMeta({ title: res.story_title || res.story_key, charCount: res.markdown_spec.length });
      const sourceNote: SpecNote = {
        kind: "source",
        label: res.story_key,
        detail: res.story_url ? `${res.story_title} (${res.story_url})` : res.story_title,
      };
      const existing = run.spec_notes ?? [];
      const nextNotes = [
        ...existing.filter((n) => !(n.kind === "source" && n.label === sourceNote.label)),
        sourceNote,
      ];
      await onPatch({ spec_notes: nextNotes });
      setImportWarnings(res.warnings);
      setImportNotice(t("scopeGenerate.scope.importedJira", { key: res.story_key, title: res.story_title }));
    } catch (err) {
      setImportError(errorMessage(err));
    } finally {
      setImportBusy(null);
    }
  };

  const reqs = detectRequirements(d.pasted_spec);
  const hasCases = run.test_cases.length > 0;
  const showRagAction = (importedMeta?.charCount ?? d.pasted_spec.length) > 20_000;
  // Settings defaults only seed new runs; offer a one-click resync when this run drifted.
  const defaults = catalog ? prefs.defaultPairing(catalog.default_pairing) : null;
  const settingsPairing =
    defaults && (Object.keys(defaults) as (keyof ModelPairing)[]).some((k) => defaults[k] !== d.model_pairing[k]) ? defaults : null;
  const applySettingsPairing = () => {
    if (settingsPairing) change({ model_pairing: settingsPairing });
  };

  const presetOptions = PRESET_OPTIONS.map(([v, l]) => [v, v === "custom" ? t("scopeGenerate.preset.custom") : l] as const);

  const generate = async () => {
    if (await flush()) onGenerate();
  };

  const openImport = async () => {
    if (await flush()) onOpenImport();
  };

  return (
    <PageFrame
      label={t("common.stepOf", { n: 1 })}
      title="Scope"
      lede={t("scopeGenerate.scope.lede")}
      error={error || importError}
      onDismissError={() => {
        onDismissError();
        setImportError(null);
      }}
      bar={
        <>
          <BarNote>
            {save === "saving" ? (
              t("common.saving")
            ) : save === "error" ? (
              t("scopeGenerate.scope.notSaved")
            ) : (
              <span className="inline-flex items-center gap-1.5">
                <Icon name="clock" /> {t("scopeGenerate.scope.estimate")}
              </span>
            )}
          </BarNote>
          <button
            type="button"
            className="ghost"
            disabled={locked || importBusy !== null}
            onClick={() => void openImport()}
          >
            <Icon name="upload" size={14} />
            {t("scopeGenerate.scope.importCases")}
          </button>
          <button type="button" className="primary" disabled={locked || importBusy !== null} onClick={() => void generate()}>
            {hasCases ? t("scopeGenerate.scope.generateAgain") : t("scopeGenerate.scope.generateCases")}
          </button>
        </>
      }
    >
      {edited && hasCases && (
        <div className="banner warn" role="status">
          <Icon name="warn" />
          <span>
            {tr(run.executions.length ? "scopeGenerate.scope.changedBodyResults" : "scopeGenerate.scope.changedBody", {
              title: <b>{t("scopeGenerate.scope.changedTitle")}</b>,
              count: run.test_cases.length,
            })}
          </span>
        </div>
      )}
      <fieldset disabled={locked} className="contents">
        <h2 className="h2 mt-0">{t("scopeGenerate.target")}</h2>
        <div className="rows">
          <div className="row">
            <div>
              <label className="t" htmlFor="sc-title">
                {t("scopeGenerate.name")}
              </label>
            </div>
            <input id="sc-title" className="field sm:w-80" value={d.title} maxLength={200} onChange={(e) => change({ title: e.target.value })} />
          </div>
          <div className="row">
            <div>
              <span className="t">{t("scopeGenerate.scope.site")}</span>
              <span className="d">{t(PRESETS[d.preset].hintKey)}</span>
            </div>
            <Segmented
              label={t("scopeGenerate.scope.site")}
              options={presetOptions}
              value={d.preset}
              onChange={(v) => {
                const nextMeta = PRESETS[v];
                const prevDefaults = new Set(Object.values(PRESETS).map((p) => p.defaultPersona));
                const nextPersona =
                  nextMeta.personas.length > 0 && !nextMeta.personas.includes(d.persona)
                    ? nextMeta.defaultPersona
                    : prevDefaults.has(d.persona)
                      ? nextMeta.defaultPersona
                      : d.persona;
                change({
                  preset: v,
                  persona: nextPersona,
                  hosts: nextMeta.extraAllowedHosts.join(", "),
                  ...(v === "custom" ? { target_url: d.target_url } : {}),
                });
              }}
              disabled={locked ? PRESET_OPTIONS.map(([id]) => id) : []}
            />
          </div>
          {d.preset === "custom" && (
            <>
              <div className="row">
                <div>
                  <label className="t" htmlFor="sc-url">
                    {t("scopeGenerate.targetUrl")}
                  </label>
                  <span className="d">{t("scopeGenerate.scope.urlHint")}</span>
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
                    {t("scopeGenerate.scope.hosts")}
                  </label>
                  <span className="d">{t("scopeGenerate.scope.hostsHint")}</span>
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
                {t("scopeGenerate.scope.persona")}
              </label>
              <span className="d">{t("scopeGenerate.scope.personaHint")}</span>
            </div>
            {PRESETS[d.preset].personas.length > 1 ? (
              <select id="sc-persona" className="pick" value={d.persona} onChange={(e) => change({ persona: e.target.value })}>
                {!PRESETS[d.preset].personas.includes(d.persona) && <option>{d.persona}</option>}
                {PRESETS[d.preset].personas.map((p) => (
                  <option key={p}>{p}</option>
                ))}
              </select>
            ) : (
              <input id="sc-persona" className="field sm:w-80" value={d.persona} onChange={(e) => change({ persona: e.target.value })} />
            )}
          </div>
        </div>

        <div className="import-callout" role="region" aria-label={t("scopeGenerate.scope.importExisting")}>
          <div className="min-w-0 flex-1">
            <span className="t">{t("scopeGenerate.scope.importExisting")}</span>
            <span className="d">{t("scopeGenerate.scope.importExistingHint")}</span>
          </div>
          <button
            type="button"
            className="ghost sm"
            disabled={locked || importBusy !== null}
            onClick={() => void openImport()}
          >
            <Icon name="sheet" size={14} />
            {t("scopeGenerate.scope.importExcel")}
          </button>
        </div>

        <div className="flex flex-wrap items-end justify-between gap-2">
          <h2 className="h2">
            <label htmlFor="sc-spec">{t("scopeGenerate.scope.requirements")}</label>
          </h2>
          <div className="mb-1.5 flex flex-wrap items-center gap-2">
            <input
              ref={fileInputRef}
              type="file"
              className="sr"
              aria-label={t("scopeGenerate.scope.importPrd")}
              accept=".pdf,.md,.markdown,.txt,application/pdf,text/markdown,text/plain"
              onChange={(e) => void handlePrdFile(e)}
            />
            <button
              type="button"
              className="ghost sm"
              disabled={locked || importBusy !== null}
              onClick={() => fileInputRef.current?.click()}
            >
              <Icon name="upload" size={14} />
              {importBusy === "prd" ? t("scopeGenerate.scope.importingPrd") : t("scopeGenerate.scope.importPrd")}
            </button>
            {!d.pasted_spec.trim() && (
              <button type="button" className="ghost sm" onClick={() => change({ pasted_spec: PRESETS[d.preset].sampleSpec })}>
                {t("scopeGenerate.scope.insertSample")}
              </button>
            )}
          </div>
        </div>
        <p className="hint" id="sc-spec-hint">
          {tr("scopeGenerate.scope.specHint", { a: <code>REQ-LOGIN-01</code>, b: <code>PROJ-123</code> })}
        </p>

        {importNotice && (
          <div className="banner ok" role="status">
            <Icon name="check" />
            <span className="flex-1">{importNotice}</span>
          </div>
        )}

        {importWarnings.length > 0 && (
          <div className="banner warn" role="status">
            <Icon name="warn" />
            <div className="grid flex-1 gap-1">
              {importWarnings.map((w, i) => (
                <span key={i}>{w}</span>
              ))}
            </div>
          </div>
        )}

        {showRagAction && (
          <div className="banner info" role="status">
            <Icon name="sparkle" />
            <div className="flex flex-1 flex-wrap items-center justify-between gap-2">
              <span>{t("scopeGenerate.scope.largePrd")}</span>
              <button
                type="button"
                className="ghost sm"
                disabled={locked || importBusy !== null}
                onClick={() => void handleIndexLargePrd()}
              >
                {importBusy === "index" ? t("scopeGenerate.scope.indexing") : t("scopeGenerate.scope.indexAction")}
              </button>
            </div>
          </div>
        )}

        <div className="rows">
          {jiraEnabled && (
            <div className="row">
              <div>
                <label className="t" htmlFor="sc-jira">
                  {t("scopeGenerate.scope.jira")}
                </label>
                <span className="d">{t("scopeGenerate.scope.jiraHint")}</span>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <input
                  id="sc-jira"
                  className="field sm:w-64"
                  placeholder={t("scopeGenerate.scope.jiraPlaceholder")}
                  value={jiraKey}
                  onChange={(e) => setJiraKey(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      void handleJiraImport();
                    }
                  }}
                />
                <button
                  type="button"
                  className="ghost sm"
                  disabled={locked || importBusy !== null || !jiraKey.trim()}
                  onClick={() => void handleJiraImport()}
                >
                  {importBusy === "jira" ? t("scopeGenerate.scope.fetching") : t("common.import")}
                </button>
              </div>
            </div>
          )}
          <div className="row stack">
            <div>
              <textarea
                id="sc-spec"
                className="field"
                aria-describedby="sc-spec-hint sc-reqs"
                placeholder={t("scopeGenerate.scope.specPlaceholder")}
                value={d.pasted_spec}
                onChange={(e) => change({ pasted_spec: e.target.value })}
              />
              <p id="sc-reqs" className="mt-2 flex flex-wrap items-baseline gap-1.5 text-[13.5px] text-mute" aria-live="polite">
                {reqs.length ? (
                  <>
                    <span className="self-center text-ok">
                      <Icon name="check" />
                    </span>
                    {t(plural(locale, reqs.length, "scopeGenerate.scope.reqsOne", "scopeGenerate.scope.reqsMany"), { n: reqs.length })}{" "}
                    <span className="mono text-ink">{reqs.join(", ")}</span>
                  </>
                ) : (
                  <>{t("scopeGenerate.scope.noReqs")}</>
                )}
              </p>
            </div>
          </div>
          <div className="row">
            <div>
              <span className="t">{t("scopeGenerate.scope.rag")}</span>
              <span className="d">{t("scopeGenerate.scope.ragHint")}</span>
            </div>
            <Switch label={t("scopeGenerate.scope.rag")} checked={d.use_rag} onChange={(v) => change({ use_rag: v })} disabled={locked} />
          </div>
          {d.use_rag && (
            <div className="row">
              <div>
                <label className="t" htmlFor="sc-fq">
                  {t("scopeGenerate.scope.featureQuery")}
                </label>
                <span className="d">{t("scopeGenerate.scope.featureQueryHint")}</span>
              </div>
              <input
                id="sc-fq"
                className="field sm:w-80"
                placeholder={t("scopeGenerate.scope.featureQueryPlaceholder")}
                value={d.feature_query}
                onChange={(e) => change({ feature_query: e.target.value })}
              />
            </div>
          )}
        </div>

        <h2 className="h2">{t("scopeGenerate.scope.models")}</h2>
        {settingsPairing && !locked && (
          <div className="flex flex-wrap items-center justify-between gap-2 py-2">
            <span className="hint">{t("scopeGenerate.scope.modelsDiffer")}</span>
            <button type="button" className="ghost sm" onClick={applySettingsPairing}>
              {t("scopeGenerate.scope.useDefaults")}
            </button>
          </div>
        )}
        <details>
          <summary className="flex min-h-9 cursor-pointer items-center font-medium text-acc">
            {t("scopeGenerate.scope.changeModels", {
              provider: catalog?.providers.find((p) => p.id === d.model_pairing.provider)?.label ?? d.model_pairing.provider,
            })}
          </summary>
          {catalog ? (
            <ModelPairingPicker catalog={catalog} value={d.model_pairing} onChange={(p) => change({ model_pairing: p })} disabled={locked} />
          ) : (
            <p className="hint">{t("scopeGenerate.scope.loadingProviders")}</p>
          )}
        </details>

        <h2 className="h2">{t("scopeGenerate.scope.run")}</h2>
        <div className="rows">
          <div className="row">
            <div>
              <span className="t">{t("scopeGenerate.scope.deleteTitle")}</span>
              <span className="d">{t("scopeGenerate.scope.deleteHint")}</span>
            </div>
            <button
              type="button"
              className="ghost danger"
              onClick={() => {
                pending.current = {};
                onDelete();
              }}
            >
              <Icon name="trash" /> {t("scopeGenerate.scope.deleteRun")}
            </button>
          </div>
        </div>
      </fieldset>
    </PageFrame>
  );
}
