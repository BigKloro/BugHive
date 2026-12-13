"use client";

import { useState, type ChangeEvent, type FormEvent } from "react";
import type { RetrievalMode, SearchResponse } from "@/types/api";
import { api } from "@/lib/api";
import { ErrorBox, errorMessage } from "@/components/ui";

const MODES: { id: RetrievalMode; label: string }[] = [
  { id: "hybrid_rerank", label: "Hybrid + rerank" },
  { id: "hybrid_rrf", label: "Hybrid (RRF)" },
  { id: "dense_only", label: "Dense only" },
];

interface Props {
  qdrantPoints: number | null;
  onClose: () => void;
  onIndexed: () => void;
}

export default function KnowledgeBasePanel({ qdrantPoints, onClose, onIndexed }: Props) {
  const [busy, setBusy] = useState<"ingest" | "upload" | "search" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [spec, setSpec] = useState({ doc_id: "", title: "", feature_area: "custom", version: "v1.0-active", content: "" });
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<RetrievalMode>("hybrid_rerank");
  const [topK, setTopK] = useState(6);
  const [results, setResults] = useState<SearchResponse | null>(null);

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
      setNotice(
        `Indexed ${r.docs_indexed} demo docs into ${r.chunks_indexed} chunks in ${(r.elapsed_ms / 1000).toFixed(1)}s` +
          (r.corpus_generated ? " (synthetic corpus generated first)." : "."),
      );
      onIndexed();
    });

  const upload = (e: FormEvent) => {
    e.preventDefault();
    void guard("upload", async () => {
      const r = await api.uploadSpec(spec);
      setNotice(`Indexed spec ${r.doc_id} as ${r.chunks_indexed} chunk(s).`);
      onIndexed();
    });
  };

  const loadFile = async (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    const stem = file.name.replace(/\.[^.]+$/, "");
    setSpec((s) => ({
      ...s,
      content: text,
      doc_id: s.doc_id || stem.toLowerCase().replace(/[^a-z0-9_-]+/g, "-").slice(0, 64),
      title: s.title || stem,
    }));
  };

  const search = (e: FormEvent) => {
    e.preventDefault();
    void guard("search", async () => {
      setResults(await api.search({ query, mode, top_k: topK }));
    });
  };

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-black/60" onClick={onClose}>
      <aside
        className="h-full w-full max-w-2xl space-y-6 overflow-y-auto border-l border-zinc-800 bg-zinc-950 p-6"
        onClick={(e) => e.stopPropagation()}
        aria-label="Knowledge base"
      >
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-lg font-semibold">Knowledge Base</h2>
            <p className="text-xs text-zinc-500">
              Local embedded Qdrant · {qdrantPoints === null ? "store unavailable" : `${qdrantPoints} indexed chunk(s)`}
            </p>
          </div>
          <button type="button" className="btn-ghost" onClick={onClose}>
            Close
          </button>
        </div>

        <ErrorBox message={error} onDismiss={() => setError(null)} />
        {notice && <div className="rounded-md border border-emerald-900 bg-emerald-950/50 p-3 text-sm text-emerald-200">{notice}</div>}

        <section className="card space-y-2">
          <h3 className="text-sm font-semibold">SwagLabs demo specs</h3>
          <p className="text-xs text-zinc-500">Index the synthetic SwagLabs requirement corpus in data/corpus/ (generated locally if missing).</p>
          <button type="button" className="btn" onClick={() => void ingestDemo()} disabled={busy !== null}>
            {busy === "ingest" ? "Indexing…" : "Index demo specs"}
          </button>
        </section>

        <form className="card space-y-3" onSubmit={upload}>
          <h3 className="text-sm font-semibold">Upload a custom Markdown spec</h3>
          <input type="file" accept=".md,.markdown,.txt,text/markdown,text/plain" onChange={(e) => void loadFile(e)} className="text-xs text-zinc-400" />
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block">
              <span className="label">Doc ID</span>
              <input className="input" required minLength={2} maxLength={64} value={spec.doc_id} onChange={(e) => setSpec({ ...spec, doc_id: e.target.value })} />
            </label>
            <label className="block">
              <span className="label">Title</span>
              <input className="input" required minLength={2} maxLength={200} value={spec.title} onChange={(e) => setSpec({ ...spec, title: e.target.value })} />
            </label>
            <label className="block">
              <span className="label">Feature area</span>
              <input className="input" value={spec.feature_area} onChange={(e) => setSpec({ ...spec, feature_area: e.target.value })} />
            </label>
            <label className="block">
              <span className="label">Version</span>
              <input className="input" value={spec.version} onChange={(e) => setSpec({ ...spec, version: e.target.value })} />
            </label>
          </div>
          <label className="block">
            <span className="label">Markdown content</span>
            <textarea className="input h-40 font-mono text-xs" required minLength={10} value={spec.content} onChange={(e) => setSpec({ ...spec, content: e.target.value })} />
          </label>
          <button type="submit" className="btn" disabled={busy !== null}>
            {busy === "upload" ? "Indexing…" : "Index spec"}
          </button>
        </form>

        <form className="card space-y-3" onSubmit={search}>
          <h3 className="text-sm font-semibold">Test hybrid search</h3>
          <div className="flex flex-wrap gap-2">
            <input className="input min-w-48 flex-1" required minLength={2} placeholder="e.g. checkout postal code validation" value={query} onChange={(e) => setQuery(e.target.value)} />
            <select className="input w-auto" value={mode} onChange={(e) => setMode(e.target.value as RetrievalMode)}>
              {MODES.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}
                </option>
              ))}
            </select>
            <input className="input w-20" type="number" min={1} max={20} value={topK} onChange={(e) => setTopK(Number(e.target.value) || 6)} aria-label="Top K" />
            <button type="submit" className="btn" disabled={busy !== null}>
              {busy === "search" ? "Searching…" : "Search"}
            </button>
          </div>
          {results && (
            <div className="space-y-2">
              <p className="text-[11px] text-zinc-500">
                {results.chunks.length} result(s) ·{" "}
                {Object.entries(results.latency_ms)
                  .map(([k, v]) => `${k} ${v.toFixed(0)} ms`)
                  .join(" · ")}
              </p>
              {results.chunks.map((ch) => (
                <div key={ch.chunk_id} className="rounded-md border border-zinc-800 p-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono text-zinc-200">{ch.doc_id}</span>
                    <span className="tabular-nums text-zinc-500">
                      #{ch.rrf_rank} · score {ch.score.toFixed(3)}
                      {ch.rerank_score !== null && ` · rerank ${ch.rerank_score.toFixed(3)}`}
                    </span>
                  </div>
                  <div className="mt-1 text-zinc-400">
                    {ch.title} › {ch.heading} · {ch.version} ({ch.status})
                  </div>
                  <p className="mt-2 line-clamp-4 whitespace-pre-wrap text-zinc-300">{ch.text}</p>
                </div>
              ))}
            </div>
          )}
        </form>
      </aside>
    </div>
  );
}
