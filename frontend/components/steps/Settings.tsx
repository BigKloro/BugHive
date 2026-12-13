"use client";

import { useState, type ChangeEvent, type FormEvent } from "react";
import type { ModelPairing, ProviderCatalog, RetrievalMode, SearchResponse } from "@/types/api";
import { api } from "@/lib/api";
import ModelPairingPicker from "@/components/ModelPairingPicker";
import { BarNote, errorMessage, Icon, PageFrame, prefs, Segmented } from "@/components/ui";

type Theme = "system" | "light" | "dark";

const MODES: ReadonlyArray<readonly [RetrievalMode, string]> = [
  ["hybrid_rerank", "Hybrid + rerank"],
  ["hybrid_rrf", "Hybrid (RRF)"],
  ["dense_only", "Dense only"],
];

function readTheme(): Theme {
  const t = prefs.get("qa.theme");
  return t === "light" || t === "dark" ? t : "system";
}

interface Props {
  catalog: ProviderCatalog | null;
  qdrantPoints: number | null;
  onIndexed: () => void;
}

export default function Settings({ catalog, qdrantPoints, onIndexed }: Props) {
  const [theme, setThemeState] = useState<Theme>(readTheme);
  const [pairing, setPairingState] = useState<ModelPairing | null>(() => (catalog ? prefs.defaultPairing(catalog.default_pairing) : null));
  const effectivePairing = pairing ?? (catalog ? prefs.defaultPairing(catalog.default_pairing) : null);

  const [busy, setBusy] = useState<"ingest" | "upload" | "search" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [spec, setSpec] = useState({ doc_id: "", title: "", feature_area: "custom", version: "v1.0-active", content: "" });
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<RetrievalMode>("hybrid_rerank");
  const [results, setResults] = useState<SearchResponse | null>(null);

  const setTheme = (t: Theme) => {
    setThemeState(t);
    prefs.set("qa.theme", t === "system" ? null : t);
    if (t === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = t;
  };
  const setPairing = (p: ModelPairing) => {
    setPairingState(p);
    prefs.set("qa.defaultPairing", JSON.stringify(p));
  };

  const guard = async (kind: "ingest" | "upload" | "search", fn: () => Promise<void>) => {
    setBusy(kind);
    setError(null);
    setNotice(null);
    try {
      await fn();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  const ingestDemo = () =>
    guard("ingest", async () => {
      const r = await api.ingestDemo();
      setNotice(`Indexed ${r.docs_indexed} demo docs into ${r.chunks_indexed} chunks in ${(r.elapsed_ms / 1000).toFixed(1)}s.`);
      onIndexed();
    });

  const loadFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    const stem = file.name.replace(/\.[^.]+$/, "");
    setSpec((s) => ({ ...s, content: text, doc_id: stem.toLowerCase().replace(/[^a-z0-9_-]+/g, "-").slice(0, 64), title: stem }));
  };

  const upload = (e: FormEvent) => {
    e.preventDefault();
    void guard("upload", async () => {
      const r = await api.uploadSpec(spec);
      setNotice(`Indexed spec ${r.doc_id} as ${r.chunks_indexed} chunk(s).`);
      setSpec((s) => ({ ...s, doc_id: "", title: "", content: "" }));
      onIndexed();
    });
  };

  const search = (e: FormEvent) => {
    e.preventDefault();
    void guard("search", async () => setResults(await api.search({ query, mode, top_k: 6 })));
  };

  return (
    <PageFrame
      label="Settings"
      title="Settings"
      lede="Defaults for new runs. Each run can change its models on the Scope step."
      error={error}
      onDismissError={() => setError(null)}
      bar={<BarNote>Changes save automatically.</BarNote>}
    >
      <h2 className="h2 mt-0">Appearance</h2>
      <div className="rows">
        <div className="row">
          <span className="t">Theme</span>
          <Segmented label="Theme" options={[["system", "System"], ["light", "Light"], ["dark", "Dark"]] as const} value={theme} onChange={setTheme} />
        </div>
      </div>

      <h2 className="h2">Default models</h2>
      <p className="hint">Used for new runs in this browser.</p>
      {catalog && effectivePairing ? <ModelPairingPicker catalog={catalog} value={effectivePairing} onChange={setPairing} /> : <p className="hint">Loading providers…</p>}

      <h2 className="h2">Knowledge base</h2>
      <p className="hint">Local search index · {qdrantPoints === null ? "unavailable" : `${qdrantPoints} chunks`}</p>
      {notice && (
        <div className="banner ok" role="status">
          <Icon name="check" />
          <span>{notice}</span>
        </div>
      )}
      <div className="rows">
        <div className="row">
          <div>
            <span className="t">Demo specs</span>
            <span className="d">Synthetic SwagLabs requirement corpus, generated locally if missing.</span>
          </div>
          <button type="button" className="ghost" disabled={busy !== null} onClick={() => void ingestDemo()}>
            {busy === "ingest" ? "Indexing…" : "Index demo specs"}
          </button>
        </div>
        <form className="row stack" onSubmit={upload}>
          <div className="grid gap-3">
            <div>
              <label className="t" htmlFor="kb-file">
                Upload a spec
              </label>
              <span className="d">Markdown or text. Adds it to search.</span>
            </div>
            <input id="kb-file" type="file" accept=".md,.markdown,.txt,text/markdown,text/plain" onChange={(e) => void loadFile(e)} className="text-[13.5px] text-mute" />
            {spec.content && (
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="grid gap-1 text-[13.5px] text-mute">
                  Doc ID
                  <input className="field" required minLength={2} maxLength={64} value={spec.doc_id} onChange={(e) => setSpec({ ...spec, doc_id: e.target.value })} />
                </label>
                <label className="grid gap-1 text-[13.5px] text-mute">
                  Title
                  <input className="field" required minLength={2} maxLength={200} value={spec.title} onChange={(e) => setSpec({ ...spec, title: e.target.value })} />
                </label>
                <div className="sm:col-span-2">
                  <button type="submit" className="ghost" disabled={busy !== null}>
                    {busy === "upload" ? "Indexing…" : "Index this spec"}
                  </button>
                </div>
              </div>
            )}
          </div>
        </form>
        <form className="row stack" onSubmit={search}>
          <div className="grid gap-2">
            <label className="t" htmlFor="kb-q">
              Search specs
            </label>
            <div className="flex flex-wrap items-center gap-2">
              <input
                id="kb-q"
                className="field min-w-48 flex-1"
                type="search"
                required
                minLength={2}
                placeholder="e.g. checkout postal code validation"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <select className="pick" aria-label="Retrieval mode" value={mode} onChange={(e) => setMode(e.target.value as RetrievalMode)}>
                {MODES.map(([id, label]) => (
                  <option key={id} value={id}>
                    {label}
                  </option>
                ))}
              </select>
              <button type="submit" className="ghost" disabled={busy !== null}>
                {busy === "search" ? "Searching…" : "Search"}
              </button>
            </div>
          </div>
        </form>
      </div>
      {results && (
        <div className="mt-2">
          <p className="hint">
            {results.chunks.length} result(s) ·{" "}
            {Object.entries(results.latency_ms)
              .map(([k, v]) => `${k} ${v.toFixed(0)} ms`)
              .join(" · ")}
          </p>
          <div className="rows">
            {results.chunks.map((ch) => (
              <div key={ch.chunk_id} className="row stack">
                <div>
                  <div className="flex flex-wrap justify-between gap-2">
                    <span className="mono text-ink">{ch.doc_id}</span>
                    <span className="mono">
                      #{ch.rrf_rank} · {ch.score.toFixed(3)}
                      {ch.rerank_score !== null && ` · rerank ${ch.rerank_score.toFixed(3)}`}
                    </span>
                  </div>
                  <span className="d">
                    {ch.title} › {ch.heading} · {ch.version}
                  </span>
                  <p className="m-0 mt-1 line-clamp-4 whitespace-pre-wrap text-[13.5px]">{ch.text}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </PageFrame>
  );
}
