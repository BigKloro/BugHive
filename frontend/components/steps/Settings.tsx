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
import { BarNote, errorMessage, Icon, LanguageSwitcher, PageFrame, Pill, prefs, Segmented } from "@/components/ui";
import { useI18n, type MessageKey } from "@/lib/i18n";

type Theme = "system" | "light" | "dark";

const MODES: ReadonlyArray<readonly [RetrievalMode, MessageKey]> = [
  ["hybrid_rerank", "settings.mode.rerank"],
  ["hybrid_rrf", "settings.mode.rrf"],
  ["dense_only", "settings.mode.dense"],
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
  const { t, tr } = useI18n();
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

  const setTheme = (th: Theme) => {
    setThemeState(th);
    prefs.set("qa.theme", th === "system" ? null : th);
    if (th === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = th;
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
      setNotice(t("settings.indexedDemo", { docs: r.docs_indexed, chunks: r.chunks_indexed, secs: (r.elapsed_ms / 1000).toFixed(1) }));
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
        setNotice(t("settings.extracted", { n: res.page_count, file: res.filename }));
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
      setNotice(t("settings.indexedSpec", { id: r.doc_id, n: r.chunks_indexed }));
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
      setNotice(t("settings.disconnected"));
      onIndexed();
    });

  const clearMemory = (origin?: string) =>
    guard("memory", async () => {
      const r = await api.clearSiteMemory(origin);
      const refreshed = await api.siteMemory();
      setSiteMemory(refreshed.origins);
      setNotice(origin ? t("settings.memoryClearedOrigin", { n: r.deleted, origin }) : t("settings.memoryCleared", { n: r.deleted }));
    });

  const gsConfigured = Boolean(googleSheets?.configured);
  const gsConnected = Boolean(googleSheets?.connected);
  const gsMode = googleSheets?.mode ?? null;
  const gsNeedsImportScope = gsConnected && gsMode === "oauth" && googleSheets?.can_import === false;

  return (
    <PageFrame
      label={t("settings.title")}
      title={t("settings.title")}
      lede={t("settings.lede")}
      error={error}
      onDismissError={() => setError(null)}
      bar={<BarNote>{t("settings.autosave")}</BarNote>}
    >
      <h2 className="h2 mt-0">{t("settings.appearance")}</h2>
      <div className="rows">
        <div className="row">
          <span className="t">{t("settings.theme")}</span>
          <Segmented
            label={t("settings.theme")}
            options={[["system", t("settings.theme.system")], ["light", t("settings.theme.light")], ["dark", t("settings.theme.dark")]] as const}
            value={theme}
            onChange={setTheme}
          />
        </div>
        <div className="row">
          <span className="t">{t("common.language")}</span>
          <LanguageSwitcher />
        </div>
      </div>

      <h2 className="h2">{t("settings.models")}</h2>
      <p className="hint">{t("settings.modelsHint")}</p>
      {catalog && effectivePairing ? <ModelPairingPicker catalog={catalog} value={effectivePairing} onChange={setPairing} /> : <p className="hint">{t("settings.loadingProviders")}</p>}

      <h2 className="h2">{t("settings.google")}</h2>
      <p className="hint">{t("settings.googleHint")}</p>
      {googleJustConnected && !notice && (
        <div className="banner ok" role="status">
          <Icon name="check" />
          <span>{t("settings.googleConnected")}</span>
        </div>
      )}
      {gsNeedsImportScope && (
        <div className="banner warn" role="status">
          <Icon name="warn" />
          <span>
            <b>{t("settings.driveScopeTitle")}</b> {t("settings.driveScopeBody")}
          </span>
        </div>
      )}
      <div className="rows">
        <div className="row">
          <div>
            <span className="t">{t("settings.driveStatus")}</span>
            <span className="d">
              {tr("settings.driveEnvSet", { a: <code>GOOGLE_OAUTH_CLIENT_SECRETS</code>, b: <code>GOOGLE_SERVICE_ACCOUNT_FILE</code>, env: <code>.env</code> })}
              <br />
              {tr("settings.driveEnvFolder", { c: <code>GOOGLE_DRIVE_FOLDER_ID</code> })}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {gsConnected ? (
              <Pill tone="ok" icon="check">
                {t("settings.connected", { mode: gsMode === "service_account" ? t("settings.serviceAccount") : "OAuth" })}
              </Pill>
            ) : gsConfigured ? (
              <Pill tone="warn" icon="warn">
                {t("settings.notConnected")}
              </Pill>
            ) : (
              <Pill icon="minus">{t("common.notConfigured")}</Pill>
            )}
            {gsConfigured && !gsConnected && gsMode !== "service_account" && (
              <button type="button" className="ghost sm" disabled={busy !== null} onClick={() => void connectGoogle()}>
                <Icon name="external" size={14} />
                {t(busy === "google" ? "settings.connecting" : "settings.connect")}
              </button>
            )}
            {gsNeedsImportScope && (
              <button type="button" className="ghost sm" disabled={busy !== null} onClick={() => void connectGoogle()}>
                <Icon name="external" size={14} />
                {t(busy === "google" ? "settings.reconnecting" : "settings.reconnect")}
              </button>
            )}
            {gsConnected && gsMode === "oauth" && (
              <button type="button" className="ghost sm danger" disabled={busy !== null} onClick={() => void disconnectGoogle()}>
                {t(busy === "google" ? "settings.disconnecting" : "settings.disconnect")}
              </button>
            )}
          </div>
        </div>
      </div>

      <h2 className="h2">{t("settings.db")}</h2>
      <p className="hint">{tr("settings.dbHint", { env: <code>.env</code> })}</p>
      <div className="rows">
        {dbProfiles.length === 0 ? (
          <div className="row">
            <div>
              <span className="t">{t("settings.dbNone")}</span>
              <span className="d">
                {tr("settings.dbNoneHint", { a: <code>DB_PROFILES_JSON</code>, b: <code>DB_PROFILE_&lt;NAME&gt;_URL</code>, env: <code>.env</code> })}
              </span>
            </div>
            <Pill icon="minus">{t("common.notConfigured")}</Pill>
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

      <h2 className="h2">{t("settings.memory")}</h2>
      <p className="hint">{t("settings.memoryHint")}</p>
      <div className="rows">
        {siteMemory.length === 0 ? (
          <div className="row">
            <div>
              <span className="t">{t("settings.memoryNone")}</span>
              <span className="d">{t("settings.memoryNoneHint")}</span>
            </div>
            <Pill icon="minus">{t("settings.memoryEmpty")}</Pill>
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
                  {t("common.clear")}
                </button>
              </div>
            ))}
            <div className="row">
              <span className="d">{t("settings.memoryOrigins", { n: siteMemory.length })}</span>
              <button type="button" className="ghost sm danger" disabled={busy !== null} onClick={() => void clearMemory()}>
                {t("common.clearAll")}
              </button>
            </div>
          </>
        )}
      </div>

      <h2 className="h2">{t("settings.kb")}</h2>
      <p className="hint">{t("settings.kbIndex", { state: qdrantPoints === null ? t("settings.kbUnavailable") : t("settings.kbChunks", { n: qdrantPoints }) })}</p>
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
            <span className="t">{t("settings.demo")}</span>
            <span className="d">{t("settings.demoHint")}</span>
          </div>
          <button type="button" className="ghost" disabled={busy !== null} onClick={() => void ingestDemo()}>
            {t(busy === "ingest" ? "settings.indexing" : "settings.indexDemo")}
          </button>
        </div>
        <form className="row stack" onSubmit={upload}>
          <div className="grid gap-3">
            <div>
              <label className="t" htmlFor="kb-file">
                {t("settings.uploadSpec")}
              </label>
              <span className="d">{t("settings.uploadHint")}</span>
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
            {busy === "pdf" && <p className="hint">{t("settings.extracting")}</p>}
            {spec.content && (
              <div className="grid gap-3 sm:grid-cols-2">
                <label className="grid gap-1 text-[13.5px] text-mute">
                  {t("settings.docId")}
                  <input className="field" required minLength={2} maxLength={64} value={spec.doc_id} onChange={(e) => setSpec({ ...spec, doc_id: e.target.value })} />
                </label>
                <label className="grid gap-1 text-[13.5px] text-mute">
                  {t("settings.docTitle")}
                  <input className="field" required minLength={2} maxLength={200} value={spec.title} onChange={(e) => setSpec({ ...spec, title: e.target.value })} />
                </label>
                <div className="sm:col-span-2">
                  <button type="submit" className="ghost" disabled={busy !== null}>
                    {t(busy === "upload" ? "settings.indexing" : "settings.indexSpec")}
                  </button>
                </div>
              </div>
            )}
          </div>
        </form>
        <form className="row stack" onSubmit={search}>
          <div className="grid gap-2">
            <label className="t" htmlFor="kb-q">
              {t("settings.searchSpecs")}
            </label>
            <div className="flex flex-wrap items-center gap-2">
              <input
                id="kb-q"
                className="field min-w-48 flex-1"
                type="search"
                required
                minLength={2}
                placeholder={t("settings.searchPlaceholder")}
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <select className="pick" aria-label={t("settings.retrievalMode")} value={mode} onChange={(e) => setMode(e.target.value as RetrievalMode)}>
                {MODES.map(([id, label]) => (
                  <option key={id} value={id}>
                    {t(label)}
                  </option>
                ))}
              </select>
              <button type="submit" className="ghost" disabled={busy !== null}>
                {t(busy === "search" ? "common.searching" : "common.search")}
              </button>
            </div>
          </div>
        </form>
      </div>
      {results && (
        <div className="mt-2">
          <p className="hint">
            {t("settings.results", { n: results.chunks.length })} ·{" "}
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
