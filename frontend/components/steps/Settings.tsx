"use client";

import { useEffect, useRef, useState, type ChangeEvent, type FormEvent } from "react";
import type {
  DbProfilePublic,
  GoogleSheetsStatus,
  ModelPairing,
  ProviderCatalog,
  RetrievalMode,
  SearchResponse,
  SiteMemoryOrigin,
} from "@/types/api";
import { api } from "@/lib/api";
import ModelPairingPicker from "@/components/ModelPairingPicker";
import { BarNote, errorMessage, Icon, PageFrame, Pill, prefs, Segmented } from "@/components/ui";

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
  googleSheets: GoogleSheetsStatus | null;
  dbProfiles: DbProfilePublic[];
  googleJustConnected?: boolean;
  onIndexed: () => void;
}

export default function Settings({ catalog, qdrantPoints, googleSheets, dbProfiles, googleJustConnected, onIndexed }: Props) {
  const [theme, setThemeState] = useState<Theme>(readTheme);
  const [pairing, setPairingState] = useState<ModelPairing | null>(() => (catalog ? prefs.defaultPairing(catalog.default_pairing) : null));
  const effectivePairing = pairing ?? (catalog ? prefs.defaultPairing(catalog.default_pairing) : null);

  const [busy, setBusy] = useState<"ingest" | "upload" | "search" | "pdf" | "google" | "memory" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [siteMemory, setSiteMemory] = useState<SiteMemoryOrigin[]>([]);
  const [spec, setSpec] = useState({ doc_id: "", title: "", feature_area: "custom", version: "v1.0-active", content: "" });
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<RetrievalMode>("hybrid_rerank");
  const [results, setResults] = useState<SearchResponse | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let active = true;
    api
      .siteMemory()
      .then((res) => {
        if (active) setSiteMemory(res.origins);
      })
      .catch(() => {
        // non-blocking settings fetch
      });
    return () => {
      active = false;
    };
  }, []);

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

  const guard = async (kind: NonNullable<typeof busy>, fn: () => Promise<void>) => {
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
    setError(null);
    setNotice(null);
    setWarnings([]);
    const stem = file.name.replace(/\.[^.]+$/, "");
    const safeId = stem
      .toLowerCase()
      .replace(/[^a-z0-9_-]+/g, "-")
      .replace(/^-+|-+$/g, "")
      .slice(0, 64);

    if (file.name.toLowerCase().endsWith(".pdf") || file.type === "application/pdf") {
      setBusy("pdf");
      try {
        const res = await api.importPdf(file);
        setSpec((s) => ({
          ...s,
          content: res.markdown,
          doc_id: safeId || "prd-spec",
          title: res.title || stem,
        }));
        setWarnings(res.warnings);
        setNotice(`Extracted ${res.page_count} page(s) from ${res.filename}. Review metadata below and click Index this spec.`);
      } catch (err) {
        setError(errorMessage(err));
      } finally {
        setBusy(null);
        if (fileRef.current) fileRef.current.value = "";
      }
      return;
    }

    try {
      const text = await file.text();
      setSpec((s) => ({ ...s, content: text, doc_id: safeId || "spec", title: stem }));
    } finally {
      if (fileRef.current) fileRef.current.value = "";
    }
  };

  const upload = (e: FormEvent) => {
    e.preventDefault();
    void guard("upload", async () => {
      const r = await api.uploadSpec(spec);
      setNotice(`Indexed spec ${r.doc_id} as ${r.chunks_indexed} chunk(s).`);
      setWarnings([]);
      setSpec((s) => ({ ...s, doc_id: "", title: "", content: "" }));
      onIndexed();
    });
  };

  const search = (e: FormEvent) => {
    e.preventDefault();
    void guard("search", async () => setResults(await api.search({ query, mode, top_k: 6 })));
  };

  const connectGoogle = () =>
    guard("google", async () => {
      const { url } = await api.googleAuthUrl();
      window.location.assign(url);
    });

  const disconnectGoogle = () =>
    guard("google", async () => {
      await api.googleDisconnect();
      setNotice("Disconnected Google Drive.");
      onIndexed();
    });

  const clearMemory = (origin?: string) =>
    guard("memory", async () => {
      const r = await api.clearSiteMemory(origin);
      const refreshed = await api.siteMemory();
      setSiteMemory(refreshed.origins);
      setNotice(origin ? `Cleared ${r.deleted} site memory note(s) for ${origin}.` : `Cleared ${r.deleted} site memory note(s).`);
    });

  const gsConfigured = Boolean(googleSheets?.configured);
  const gsConnected = Boolean(googleSheets?.connected);
  const gsMode = googleSheets?.mode ?? null;
  const gsNeedsImportScope = gsConnected && gsMode === "oauth" && googleSheets?.can_import === false;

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

      <h2 className="h2">Google Drive &amp; Sheets integration</h2>
      <p className="hint">Export SIT scripts to Google Sheets and import test cases from Google Drive.</p>
      {googleJustConnected && !notice && (
        <div className="banner ok" role="status">
          <Icon name="check" />
          <span>Google Drive connected.</span>
        </div>
      )}
      {gsNeedsImportScope && (
        <div className="banner warn" role="status">
          <Icon name="warn" />
          <span>
            <b>Drive read permission missing.</b> Your existing Google OAuth token can export sheets, but needs read access to browse and import private Drive files (public links still work).
          </span>
        </div>
      )}
      <div className="rows">
        <div className="row">
          <div>
            <span className="t">Google Drive status</span>
            <span className="d">
              Set <code>GOOGLE_OAUTH_CLIENT_SECRETS</code> or <code>GOOGLE_SERVICE_ACCOUNT_FILE</code> in backend <code>.env</code>.
              <br />
              Optionally set <code>GOOGLE_DRIVE_FOLDER_ID</code> to place exported spreadsheets in a specific Drive folder.
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {gsConnected ? (
              <Pill tone="ok" icon="check">
                Connected ({gsMode === "service_account" ? "Service account" : "OAuth"})
              </Pill>
            ) : gsConfigured ? (
              <Pill tone="warn" icon="warn">
                Not connected
              </Pill>
            ) : (
              <Pill icon="minus">Not configured</Pill>
            )}
            {gsConfigured && !gsConnected && gsMode !== "service_account" && (
              <button type="button" className="ghost sm" disabled={busy !== null} onClick={() => void connectGoogle()}>
                <Icon name="external" size={14} />
                {busy === "google" ? "Connecting…" : "Connect Google Drive"}
              </button>
            )}
            {gsNeedsImportScope && (
              <button type="button" className="ghost sm" disabled={busy !== null} onClick={() => void connectGoogle()}>
                <Icon name="external" size={14} />
                {busy === "google" ? "Reconnecting…" : "Reconnect for Drive import"}
              </button>
            )}
            {gsConnected && gsMode === "oauth" && (
              <button type="button" className="ghost sm danger" disabled={busy !== null} onClick={() => void disconnectGoogle()}>
                {busy === "google" ? "Disconnecting…" : "Disconnect"}
              </button>
            )}
          </div>
        </div>
      </div>

      <h2 className="h2">Database verification profiles</h2>
      <p className="hint">
        Read-only PostgreSQL and SQLite targets configured in backend <code>.env</code>. Credentials stay on the server and are never exposed.
      </p>
      <div className="rows">
        {dbProfiles.length === 0 ? (
          <div className="row">
            <div>
              <span className="t">No database profiles configured</span>
              <span className="d">
                Set <code>DB_PROFILES_JSON</code> or <code>DB_PROFILE_&lt;NAME&gt;_URL</code> in backend <code>.env</code>, or enter a transient read-only DSN on the Execute step.
              </span>
            </div>
            <Pill icon="minus">Not configured</Pill>
          </div>
        ) : (
          dbProfiles.map((p) => (
            <div key={p.name} className="row">
              <div className="min-w-0">
                <span className="t">{p.name}</span>
                <span className="d mono break-all">{p.masked_target}</span>
              </div>
              <Pill tone="acc">{p.engine}</Pill>
            </div>
          ))
        )}
      </div>

      <h2 className="h2">Site memory</h2>
      <p className="hint">Learned UI adaptation notes per origin, shared across runs and refreshed automatically.</p>
      <div className="rows">
        {siteMemory.length === 0 ? (
          <div className="row">
            <div>
              <span className="t">No learned site memory yet</span>
              <span className="d">When the browser agent adapts to renamed labels or UI drift, notes are saved here per origin.</span>
            </div>
            <Pill icon="minus">Empty</Pill>
          </div>
        ) : (
          <>
            {siteMemory.map((group) => (
              <div key={group.origin} className="row">
                <div className="min-w-0">
                  <span className="t mono text-[13px]">{group.origin}</span>
                  <ul className="m-0 mt-1 list-disc pl-4 text-[13px] text-muted">
                    {group.notes.map((n, idx) => (
                      <li key={idx}>
                        {n.note} <span className="mono text-[11px]">(×{n.hits})</span>
                      </li>
                    ))}
                  </ul>
                </div>
                <button type="button" className="ghost sm danger" disabled={busy !== null} onClick={() => void clearMemory(group.origin)}>
                  Clear
                </button>
              </div>
            ))}
            <div className="row">
              <span className="d">{siteMemory.length} origin(s) stored</span>
              <button type="button" className="ghost sm danger" disabled={busy !== null} onClick={() => void clearMemory()}>
                Clear all
              </button>
            </div>
          </>
        )}
      </div>

      <h2 className="h2">Knowledge base</h2>
      <p className="hint">Local search index · {qdrantPoints === null ? "unavailable" : `${qdrantPoints} chunks`}</p>
      {notice && (
        <div className="banner ok" role="status">
          <Icon name="check" />
          <span>{notice}</span>
        </div>
      )}
      {warnings.length > 0 && (
        <div className="banner warn" role="status">
          <Icon name="warn" />
          <div className="grid gap-1">
            {warnings.map((w, i) => (
              <span key={i}>{w}</span>
            ))}
          </div>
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
              <span className="d">PDF, Markdown, or text. Adds it to search.</span>
            </div>
            <input
              ref={fileRef}
              id="kb-file"
              type="file"
              accept=".pdf,.md,.markdown,.txt,application/pdf,text/markdown,text/plain"
              disabled={busy !== null}
              onChange={(e) => void loadFile(e)}
              className="text-[13.5px] text-mute"
            />
            {busy === "pdf" && <p className="hint">Extracting Markdown from PDF…</p>}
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
